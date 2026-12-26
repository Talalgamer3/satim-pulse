"""End-to-end batch pipeline runner and official ``y_pred_anomalies.csv`` export (FR-P1, FR-P2).

Usage (from ``backend/``)::

    python -m satim.pipeline.run [--raw-dir ...] [--processed-dir ...] [--outputs-dir ...]
"""

from __future__ import annotations

import argparse
import json
import math
import time
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from satim.pipeline.baselines import compute_baselines
from satim.pipeline.calendar import add_calendar, load_holidays
from satim.pipeline.clean import clean_transactions
from satim.pipeline.detector import DetectionResult, fit_and_score_hybrid
from satim.pipeline.evaluate import extract_episodes
from satim.pipeline.explain import attach_explanations, load_playbooks
from satim.pipeline.features import (
    build_daily_features,
    build_grid,
    build_hourly,
    build_merchants,
)
from satim.pipeline.forecast import build_merchant_forecasts
from satim.pipeline.health import build_merchant_health, build_portfolio_summary
from satim.pipeline.ingest import RawData, load_raw
from satim.pipeline.privacy import contains_pan, tokenize_pan
from satim.pipeline.signals import compute_signals
from satim.pipeline.triage import build_triage_queue, summarize_triage_counts
from satim.wording import find_forbidden

REPO_ROOT = Path(__file__).resolve().parents[3]
YPRED_FILENAME = "y_pred_anomalies.csv"
YPRED_COLUMNS: tuple[str, ...] = ("merchant_id", "date", "is_anomaly", "anomaly_score")
JSON_FLOAT_DIGITS = 6


class PipelineGuardError(RuntimeError):
    """Raised when a written artifact fails the wording or PAN guard."""


# --------------------------------------------------------------------------- config helpers
def _load_yaml(config_dir: Path, name: str) -> dict[str, Any]:
    path = config_dir / f"{name}.yaml"
    if not path.is_file():
        raise FileNotFoundError(f"Config file not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _holidays_path(config_dir: Path) -> Path:
    preferred = config_dir / "holidays_dz_2026.csv"
    if preferred.is_file():
        return preferred
    candidates = sorted(config_dir.glob("holidays_*.csv"))
    if not candidates:
        raise FileNotFoundError(f"No holidays_*.csv calendar found in {config_dir}")
    return candidates[0]


def _resolve_pan_secret(pan_secret: str | None) -> str:
    if pan_secret:
        return pan_secret
    from satim.config import get_settings

    return get_settings().pan_secret


# --------------------------------------------------------------------------- JSON helpers
def _jsonable(obj: Any) -> Any:
    """Convert numpy/pandas scalars and round floats so JSON output is stable."""
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, bool | np.bool_):
        return bool(obj)
    if isinstance(obj, int | np.integer):
        return int(obj)
    if isinstance(obj, float | np.floating):
        val = float(obj)
        return round(val, JSON_FLOAT_DIGITS) if math.isfinite(val) else None
    if isinstance(obj, date):
        return obj.isoformat()
    return obj


def _dump_json(obj: Any) -> str:
    return json.dumps(_jsonable(obj), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


# --------------------------------------------------------------------------- pipeline stages
def _template_window(template: pd.DataFrame) -> tuple[date, date]:
    days = pd.to_datetime(template["date"].astype(str).str.strip()).dt.date
    if days.empty:
        raise ValueError("y_pred_template.csv contains no rows")
    return min(days), max(days)


def _build_feature_table(
    raw: RawData,
    rules: dict[str, Any],
    det_cfg: dict[str, Any],
    config_dir: Path,
    pan_secret: str,
) -> dict[str, Any]:
    clean_tr, issues_tr = clean_transactions(raw.x_train, "train", rules)
    clean_te, issues_te = clean_transactions(raw.x_test, "test", rules)
    tx = tokenize_pan(pd.concat([clean_tr, clean_te], ignore_index=True), pan_secret)

    test_start, test_end = _template_window(raw.template)
    merchants = build_merchants(tx, test_start)
    holidays = load_holidays(_holidays_path(config_dir))
    grid = build_grid(tx, merchants, raw.template, test_end, test_start)
    grid = add_calendar(grid, holidays)
    grid = grid.merge(merchants[["merchant_id", "category"]], on="merchant_id", how="left")

    hourly = build_hourly(tx)
    channels = sorted({str(v) for v in rules.get("channel_map", {}).values()})
    daily = build_daily_features(tx, grid, hourly, channels=channels or None)
    signaled = compute_signals(compute_baselines(daily, det_cfg), det_cfg)
    return {
        "merchants": merchants,
        "holidays": holidays,
        "hourly": hourly,
        "signaled": signaled,
        "issues": pd.concat([issues_tr, issues_te], ignore_index=True),
        "clean_counts": {"train": len(clean_tr), "test": len(clean_te)},
        "window": (test_start, test_end),
    }


def _detect_and_explain(
    signaled: pd.DataFrame,
    y_train: pd.DataFrame,
    det_cfg: dict[str, Any],
    playbooks: dict[str, Any],
) -> tuple[DetectionResult, pd.DataFrame, pd.DataFrame]:
    train_df = signaled[signaled["split"] == "train"].reset_index(drop=True)
    test_df = signaled[signaled["split"] == "test"].reset_index(drop=True)
    result = fit_and_score_hybrid(train_df, test_df, y_train, det_cfg)
    train_explained = attach_explanations(result.train_scored, playbooks)
    test_explained = attach_explanations(result.test_scored, playbooks)
    return result, train_explained, test_explained


def _build_ypred(template: pd.DataFrame, test_scored: pd.DataFrame) -> pd.DataFrame:
    keys = pd.DataFrame(
        {
            "merchant_id": template["merchant_id"].astype(str).str.strip(),
            "date": template["date"].astype(str).str.strip(),
        }
    )
    keys["day"] = pd.to_datetime(keys["date"]).dt.date
    scored = test_scored[["merchant_id", "day", "pred_anomaly", "anomaly_score"]].copy()
    scored["merchant_id"] = scored["merchant_id"].astype(str)
    scored["day"] = pd.to_datetime(scored["day"]).dt.date
    scored = scored.drop_duplicates(subset=["merchant_id", "day"], keep="first")

    merged = keys.merge(scored, on=["merchant_id", "day"], how="left", validate="one_to_one")
    missing = merged["anomaly_score"].isna()
    if missing.any():
        sample = merged.loc[missing, ["merchant_id", "date"]].head(5).to_dict("records")
        raise ValueError(f"{int(missing.sum())} template rows were not scored, e.g. {sample}")

    score = np.clip(merged["anomaly_score"].to_numpy(dtype=np.float64), 0.0, 1.0)
    return pd.DataFrame(
        {
            "merchant_id": merged["merchant_id"],
            "date": merged["date"],
            "is_anomaly": merged["pred_anomaly"].astype(np.int64),
            "anomaly_score": np.round(score, 6),
        }
    )[list(YPRED_COLUMNS)]


# --------------------------------------------------------------------------- guards
def _string_cells(frame: pd.DataFrame) -> list[str]:
    cells: list[str] = []
    for col in frame.columns:
        series = frame[col]
        if series.dtype == object or pd.api.types.is_string_dtype(series):
            cells.extend(str(v) for v in pd.unique(series.dropna()))
    return cells


def _scan_texts(texts: list[str]) -> tuple[bool, bool]:
    wording_ok = all(not find_forbidden(t) for t in texts)
    pan_ok = all("masked_pan" not in t and not contains_pan(t) for t in texts)
    return wording_ok, pan_ok


def _guard_artifacts(frames: dict[str, pd.DataFrame], texts: dict[str, str]) -> dict[str, bool]:
    wording_ok, pan_ok = True, True
    failures: list[str] = []
    for name, frame in frames.items():
        w_ok, p_ok = _scan_texts(_string_cells(frame))
        p_ok = p_ok and "masked_pan" not in frame.columns
        if not (w_ok and p_ok):
            failures.append(name)
        wording_ok, pan_ok = wording_ok and w_ok, pan_ok and p_ok
    for name, text in texts.items():
        w_ok, p_ok = _scan_texts(text.splitlines())
        if not (w_ok and p_ok):
            failures.append(name)
        wording_ok, pan_ok = wording_ok and w_ok, pan_ok and p_ok
    if failures:
        raise PipelineGuardError(f"Wording/PAN guard failed for artifact(s): {failures}")
    return {"wording_clean": wording_ok, "pan_clean": pan_ok}


# --------------------------------------------------------------------------- summary
def _episode_count(frame: pd.DataFrame, col: str) -> int:
    return len(extract_episodes(frame, col)) if col in frame.columns else 0


def _build_summary(
    raw: RawData,
    feats: dict[str, Any],
    result: DetectionResult,
    ypred: pd.DataFrame,
    triage_queue: pd.DataFrame,
    forecasts: pd.DataFrame,
    runtime_sec: float,
) -> dict[str, Any]:
    issues: pd.DataFrame = feats["issues"]
    issue_counts = (
        issues.groupby(["issue_type", "action"]).size().sort_index().to_dict()
        if not issues.empty
        else {}
    )
    tr, te = result.train_scored, result.test_scored
    test_start, test_end = feats["window"]
    return {
        "rows": {
            "raw_train_tx": len(raw.x_train),
            "raw_test_tx": len(raw.x_test),
            "clean_train_tx": feats["clean_counts"]["train"],
            "clean_test_tx": feats["clean_counts"]["test"],
            "dropped_train_tx": len(raw.x_train) - feats["clean_counts"]["train"],
            "dropped_test_tx": len(raw.x_test) - feats["clean_counts"]["test"],
            "data_quality_issues": {f"{k[0]}:{k[1]}": int(v) for k, v in issue_counts.items()},
            "merchants": len(feats["merchants"]),
            "train_merchant_days": len(tr),
            "test_merchant_days": len(te),
            "template_rows": len(raw.template),
        },
        "test_window": [test_start.isoformat(), test_end.isoformat()],
        "threshold": result.threshold,
        "train": {
            "true_anomaly_days": int(tr["is_anomaly"].sum()),
            "pred_anomaly_days": int(tr["pred_anomaly"].sum()),
            "true_episodes": _episode_count(tr, "is_anomaly"),
            "pred_episodes": _episode_count(tr, "pred_anomaly"),
            "metrics": result.metrics,
        },
        "test": {
            "pred_anomaly_days": int(te["pred_anomaly"].sum()),
            "pred_episodes": _episode_count(te, "pred_anomaly"),
            "anomaly_type_counts": te.loc[te["pred_anomaly"] == 1, "anomaly_type"]
            .value_counts()
            .sort_index()
            .to_dict(),
        },
        "triage_counts": summarize_triage_counts(triage_queue),
        "forecast_rows": len(forecasts),
        "forecast_window": (
            [str(forecasts["date"].min()), str(forecasts["date"].max())]
            if not forecasts.empty
            else []
        ),
        "ypred_rows": len(ypred),
        "input_sha256": dict(sorted(raw.input_hashes.items())),
        "runtime_sec": round(runtime_sec, 3),
    }


# --------------------------------------------------------------------------- writers
def _write_outputs(
    processed_dir: Path,
    outputs_dir: Path,
    frames: dict[str, pd.DataFrame],
    comparison: list[dict[str, Any]],
    portfolio_summary: dict[str, Any],
    ypred: pd.DataFrame,
) -> dict[str, str]:
    processed_dir.mkdir(parents=True, exist_ok=True)
    outputs_dir.mkdir(parents=True, exist_ok=True)
    for name, frame in frames.items():
        frame.to_parquet(processed_dir / name, index=False)

    comparison_text = _dump_json(comparison)
    (processed_dir / "model_comparison.json").write_text(comparison_text, encoding="utf-8")
    portfolio_text = _dump_json(portfolio_summary)
    (processed_dir / "portfolio_summary.json").write_text(portfolio_text, encoding="utf-8")
    ypred_text = ypred.to_csv(index=False, lineterminator="\n", float_format="%.6f")
    (outputs_dir / YPRED_FILENAME).write_bytes(ypred_text.encode("utf-8"))
    return {
        "model_comparison.json": comparison_text,
        "portfolio_summary.json": portfolio_text,
        YPRED_FILENAME: ypred_text,
    }


def run_pipeline(
    raw_dir: Path,
    processed_dir: Path,
    outputs_dir: Path,
    config_dir: Path,
    pan_secret: str | None = None,
) -> dict[str, Any]:
    """Run ingest -> features -> detection -> explanations and write all artifacts."""
    started = time.perf_counter()
    raw_dir, processed_dir = Path(raw_dir), Path(processed_dir)
    outputs_dir, config_dir = Path(outputs_dir), Path(config_dir)

    rules = _load_yaml(config_dir, "cleaning")
    det_cfg = _load_yaml(config_dir, "detection")
    playbooks = load_playbooks(config_dir / "playbooks.yaml")
    raw = load_raw(raw_dir)

    feats = _build_feature_table(raw, rules, det_cfg, config_dir, _resolve_pan_secret(pan_secret))
    result, train_explained, test_explained = _detect_and_explain(
        feats["signaled"], raw.y_train, det_cfg, playbooks
    )
    daily_all = pd.concat([train_explained, test_explained], ignore_index=True)
    triage_queue = build_triage_queue(daily_all, feats["merchants"], det_cfg)
    horizon_days = int(det_cfg.get("forecast", {}).get("horizon", 7))
    forecasts = build_merchant_forecasts(
        daily_all,
        feats["merchants"],
        horizon_days=horizon_days,
        calendar_cfg={"holidays": feats["holidays"]},
    )
    merchant_health = build_merchant_health(daily_all, feats["merchants"], triage_queue)
    portfolio_summary = build_portfolio_summary(daily_all, merchant_health, triage_queue)
    frames = {
        "merchants.parquet": feats["merchants"],
        "daily_features.parquet": daily_all,
        "hourly_features.parquet": feats["hourly"],
        "anomalies_train.parquet": train_explained[train_explained["pred_anomaly"] == 1],
        "anomalies_test.parquet": test_explained[test_explained["pred_anomaly"] == 1],
        "triage_queue.parquet": triage_queue,
        "forecasts.parquet": forecasts,
        "merchant_health.parquet": merchant_health,
    }
    ypred = _build_ypred(raw.template, result.test_scored)
    texts = _write_outputs(
        processed_dir, outputs_dir, frames, result.comparison, portfolio_summary, ypred
    )

    summary = _build_summary(
        raw, feats, result, ypred, triage_queue, forecasts, time.perf_counter() - started
    )
    summary.update(_guard_artifacts(frames, texts))
    summary_text = _dump_json(summary)
    _guard_artifacts({}, {"run_summary.json": summary_text})
    (processed_dir / "run_summary.json").write_text(summary_text, encoding="utf-8")
    return _jsonable(summary)


# --------------------------------------------------------------------------- CLI
def _repo_path(path: Path) -> Path:
    return path if path.is_absolute() else (REPO_ROOT / path)


def main(argv: list[str] | None = None) -> int:
    from satim.config import get_settings

    settings = get_settings()
    parser = argparse.ArgumentParser(description="Run the SATIM anomaly pipeline end to end.")
    parser.add_argument("--raw-dir", type=Path, default=_repo_path(settings.raw_dir))
    parser.add_argument(
        "--processed-dir", type=Path, default=_repo_path(settings.db_path.parent)
    )
    parser.add_argument("--outputs-dir", type=Path, default=_repo_path(settings.outputs_dir))
    parser.add_argument("--config-dir", type=Path, default=_repo_path(settings.config_dir))
    args = parser.parse_args(argv)

    summary = run_pipeline(
        raw_dir=args.raw_dir,
        processed_dir=args.processed_dir,
        outputs_dir=args.outputs_dir,
        config_dir=args.config_dir,
        pan_secret=settings.pan_secret,
    )
    print(_dump_json(summary), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
