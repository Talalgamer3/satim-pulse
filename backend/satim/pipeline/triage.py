"""Operator triage queue builder and deterministic priority scoring (E3 / FR-X1)."""

from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from satim.pipeline.privacy import contains_pan
from satim.wording import assert_clean

TRIAGE_COLUMNS: tuple[str, ...] = (
    "triage_id",
    "priority_score",
    "priority_band",
    "sla_hours",
    "status",
    "episode_id",
    "episode_length",
    "merchant_id",
    "date",
    "split",
    "category",
    "value_tier",
    "anomaly_type",
    "severity",
    "anomaly_score",
    "primary_signal",
    "playbook_title",
    "explanation_summary",
    "recommended_action",
    "top_drivers_json",
)

TEXT_GUARD_COLUMNS: tuple[str, ...] = (
    "triage_id",
    "episode_id",
    "merchant_id",
    "category",
    "anomaly_type",
    "severity",
    "primary_signal",
    "playbook_title",
    "explanation_summary",
    "recommended_action",
    "top_drivers_json",
)

DEFAULT_SEVERITY_WEIGHT: dict[str, float] = {
    "critical": 1.0,
    "high": 0.78,
    "medium": 0.52,
    "low": 0.25,
    "none": 0.0,
}

DEFAULT_VALUE_TIER_WEIGHT: dict[str, float] = {
    "high": 1.0,
    "medium": 0.7,
    "low": 0.4,
}

DEFAULT_TYPE_URGENCY: dict[str, float] = {
    "INTERRUPTION": 1.0,
    "SPIKE_DECLINED": 0.90,
    "SPIKE_AMOUNT": 0.75,
    "SPIKE_CANCELLED": 0.75,
    "DROP_VOLUME": 0.65,
    "ATYPICAL_SURGE": 0.65,
    "CHANNEL_SHIFT": 0.55,
    "MULTIVARIATE_SHIFT": 0.50,
    "COLD_START_DEVIATION": 0.45,
}

DEFAULT_SLA_BY_TYPE: dict[str, int] = {
    "INTERRUPTION": 2,
    "SPIKE_DECLINED": 2,
    "SPIKE_AMOUNT": 4,
    "SPIKE_CANCELLED": 4,
    "DROP_VOLUME": 8,
    "ATYPICAL_SURGE": 8,
    "CHANNEL_SHIFT": 8,
    "MULTIVARIATE_SHIFT": 24,
    "COLD_START_DEVIATION": 24,
}


def _empty_triage_frame() -> pd.DataFrame:
    dtypes: dict[str, Any] = {
        "triage_id": pd.Series(dtype=str),
        "priority_score": pd.Series(dtype=np.float64),
        "priority_band": pd.Series(dtype=str),
        "sla_hours": pd.Series(dtype=np.int64),
        "status": pd.Series(dtype=str),
        "episode_id": pd.Series(dtype=str),
        "episode_length": pd.Series(dtype=np.int64),
        "merchant_id": pd.Series(dtype=str),
        "date": pd.Series(dtype=str),
        "split": pd.Series(dtype=str),
        "category": pd.Series(dtype=str),
        "value_tier": pd.Series(dtype=str),
        "anomaly_type": pd.Series(dtype=str),
        "severity": pd.Series(dtype=str),
        "anomaly_score": pd.Series(dtype=np.float64),
        "primary_signal": pd.Series(dtype=str),
        "playbook_title": pd.Series(dtype=str),
        "explanation_summary": pd.Series(dtype=str),
        "recommended_action": pd.Series(dtype=str),
        "top_drivers_json": pd.Series(dtype=str),
    }
    return pd.DataFrame(dtypes, columns=list(TRIAGE_COLUMNS))


def _resolve_date_series(df: pd.DataFrame) -> pd.Series:
    col = "day" if "day" in df.columns else "date"
    if col not in df.columns:
        raise ValueError("scored_df must contain a 'day' or 'date' column")
    return pd.to_datetime(df[col]).dt.date


def _assign_episodes(flagged: pd.DataFrame) -> tuple[list[str], list[int]]:
    ep_map: dict[tuple[str, date], tuple[str, int]] = {}
    for mid, grp in flagged.groupby("merchant_id", sort=True):
        days_sorted = sorted(set(grp["_day"].tolist()))
        run: list[date] = [days_sorted[0]]
        for cur in days_sorted[1:]:
            if (cur - run[-1]).days == 1:
                run.append(cur)
            else:
                ep_id = f"EP-{mid}-{run[0].isoformat()}"
                ep_len = len(run)
                for d in run:
                    ep_map[(str(mid), d)] = (ep_id, ep_len)
                run = [cur]
        ep_id = f"EP-{mid}-{run[0].isoformat()}"
        ep_len = len(run)
        for d in run:
            ep_map[(str(mid), d)] = (ep_id, ep_len)

    ids: list[str] = []
    lengths: list[int] = []
    for mid, d in zip(flagged["merchant_id"], flagged["_day"], strict=True):
        ep_id, ep_len = ep_map[(str(mid), d)]
        ids.append(ep_id)
        lengths.append(ep_len)
    return ids, lengths


def _attach_merchant_metadata(
    flagged: pd.DataFrame,
    merchants_df: pd.DataFrame,
) -> pd.DataFrame:
    out = flagged.copy()
    if merchants_df.empty:
        out["value_tier"] = "medium"
        if "category" not in out.columns:
            out["category"] = "unknown"
        return out

    meta_cols = [c for c in ("merchant_id", "value_tier", "category") if c in merchants_df.columns]
    meta = merchants_df[meta_cols].copy()
    meta["merchant_id"] = meta["merchant_id"].astype(str).str.strip()
    meta = meta.drop_duplicates(subset=["merchant_id"], keep="first")

    if "value_tier" in out.columns:
        out = out.drop(columns=["value_tier"])
    if "category" in out.columns and "category" in meta.columns:
        meta = meta.rename(columns={"category": "_meta_category"})
        out = out.merge(meta, on="merchant_id", how="left")
        out["category"] = out["category"].fillna(out["_meta_category"]).fillna("unknown")
        out = out.drop(columns=["_meta_category"])
    else:
        out = out.merge(meta, on="merchant_id", how="left")
        if "category" not in out.columns:
            out["category"] = "unknown"
        else:
            out["category"] = out["category"].fillna("unknown")

    out["value_tier"] = out.get("value_tier", pd.Series("medium", index=out.index)).fillna("medium")
    out["value_tier"] = out["value_tier"].astype(str).str.lower()
    return out


def _compute_priority_scores(flagged: pd.DataFrame, tcfg: dict[str, Any]) -> np.ndarray:
    w_score = float(tcfg.get("anomaly_score", 40.0))
    w_sev = float(tcfg.get("severity_points", 25.0))
    w_tier = float(tcfg.get("value_tier_points", 20.0))
    w_type = float(tcfg.get("type_urgency_points", 5.0))

    sev_map = {
        str(k).lower(): float(v)
        for k, v in tcfg.get("severity_weight", DEFAULT_SEVERITY_WEIGHT).items()
    }
    tier_map = {
        str(k).lower(): float(v)
        for k, v in tcfg.get("value_tier_weight", DEFAULT_VALUE_TIER_WEIGHT).items()
    }
    type_map = {
        str(k).upper(): float(v)
        for k, v in tcfg.get("type_urgency_weight", DEFAULT_TYPE_URGENCY).items()
    }

    bonus_cfg = tcfg.get("episode_persistence_bonus", {})
    if isinstance(bonus_cfg, dict):
        per_extra = float(bonus_cfg.get("per_extra_day", 2.0))
        max_bonus = float(bonus_cfg.get("max_bonus", 10.0))
    else:
        per_extra = float(bonus_cfg)
        max_bonus = 10.0

    anom_scores = np.clip(
        np.nan_to_num(flagged["anomaly_score"].to_numpy(dtype=np.float64), nan=0.0),
        0.0,
        1.0,
    )
    sev_vals = np.array(
        [sev_map.get(str(s).lower(), 0.5) for s in flagged["severity"]],
        dtype=np.float64,
    )
    tier_vals = np.array(
        [tier_map.get(str(t).lower(), 0.7) for t in flagged["value_tier"]],
        dtype=np.float64,
    )
    type_vals = np.array(
        [type_map.get(str(a).upper(), 0.5) for a in flagged["anomaly_type"]],
        dtype=np.float64,
    )
    ep_extra = np.maximum(flagged["episode_length"].to_numpy(dtype=np.float64) - 1.0, 0.0)
    ep_bonus = np.minimum(ep_extra * per_extra, max_bonus)

    raw = w_score * anom_scores + w_sev * sev_vals + w_tier * tier_vals + w_type * type_vals
    total = np.clip(raw + ep_bonus, 0.0, 100.0)
    return np.round(total, 2)


def _assign_priority_bands(scores: np.ndarray, tcfg: dict[str, Any]) -> list[str]:
    bands_cfg = tcfg.get("priority_bands", {})
    p1_cut = float(bands_cfg.get("P1", 75.0))
    p2_cut = float(bands_cfg.get("P2", 50.0))
    return ["P1" if float(s) >= p1_cut else ("P2" if float(s) >= p2_cut else "P3") for s in scores]


def _validate_clean_output(queue: pd.DataFrame) -> None:
    if "masked_pan" in queue.columns:
        raise ValueError("Triage queue must never contain masked_pan")
    for col in TEXT_GUARD_COLUMNS:
        if col not in queue.columns:
            continue
        for val in pd.unique(queue[col].astype(str)):
            assert_clean(val)
            if contains_pan(val):
                raise ValueError(f"PAN-like pattern detected in triage column {col!r}")


def build_triage_queue(
    scored_df: pd.DataFrame,
    merchants_df: pd.DataFrame,
    cfg: dict[str, Any],
) -> pd.DataFrame:
    """Build deterministic prioritized operator triage queue for predicted anomalies."""
    if scored_df.empty or "pred_anomaly" not in scored_df.columns:
        return _empty_triage_frame()

    pred_flags = pd.to_numeric(scored_df["pred_anomaly"], errors="coerce").fillna(0).astype(int)
    flagged = scored_df.loc[pred_flags == 1].copy().reset_index(drop=True)
    if flagged.empty:
        return _empty_triage_frame()

    flagged["merchant_id"] = flagged["merchant_id"].astype(str).str.strip()
    flagged["_day"] = _resolve_date_series(flagged)
    flagged["date"] = [d.isoformat() for d in flagged["_day"]]
    flagged = flagged.drop_duplicates(subset=["merchant_id", "date"], keep="first").reset_index(
        drop=True
    )

    flagged = _attach_merchant_metadata(flagged, merchants_df)
    ep_ids, ep_lengths = _assign_episodes(flagged)
    flagged["episode_id"] = ep_ids
    flagged["episode_length"] = np.asarray(ep_lengths, dtype=np.int64)

    tcfg = cfg.get("triage", cfg) if isinstance(cfg, dict) else {}
    scores = _compute_priority_scores(flagged, tcfg)
    flagged["priority_score"] = scores
    flagged["priority_band"] = _assign_priority_bands(scores, tcfg)
    flagged["triage_id"] = [
        f"TRG-{mid}-{dt}" for mid, dt in zip(flagged["merchant_id"], flagged["date"], strict=True)
    ]
    flagged["status"] = "open"

    if "sla_hours" not in flagged.columns:
        flagged["sla_hours"] = [
            DEFAULT_SLA_BY_TYPE.get(str(a).upper(), 24) for a in flagged["anomaly_type"]
        ]
    flagged["sla_hours"] = pd.to_numeric(flagged["sla_hours"], errors="coerce").fillna(24).astype(
        np.int64
    )

    defaults: dict[str, str] = {
        "split": "test",
        "primary_signal": "none",
        "playbook_title": "Operational incident",
        "explanation_summary": "Operational deviation detected.",
        "recommended_action": "Review merchant indicators on the monitoring dashboard.",
        "top_drivers_json": "[]",
    }
    for col, fallback in defaults.items():
        if col not in flagged.columns:
            flagged[col] = fallback
        else:
            flagged[col] = flagged[col].fillna(fallback).astype(str)

    flagged["anomaly_score"] = np.round(
        np.clip(
            np.nan_to_num(flagged["anomaly_score"].to_numpy(dtype=np.float64), nan=0.0),
            0.0,
            1.0,
        ),
        6,
    )
    flagged["anomaly_type"] = flagged["anomaly_type"].astype(str)
    flagged["severity"] = flagged["severity"].astype(str)

    queue = (
        flagged[list(TRIAGE_COLUMNS)]
        .sort_values(
            by=["priority_score", "date", "merchant_id"],
            ascending=[False, False, True],
            kind="mergesort",
        )
        .reset_index(drop=True)
    )
    _validate_clean_output(queue)
    return queue


def summarize_triage_counts(triage_df: pd.DataFrame) -> dict[str, int]:
    """Return deterministic P1/P2/P3/total counts for run_summary.json."""
    if triage_df.empty or "priority_band" not in triage_df.columns:
        return {"P1": 0, "P2": 0, "P3": 0, "total": 0}
    vc = triage_df["priority_band"].astype(str).value_counts()
    return {
        "P1": int(vc.get("P1", 0)),
        "P2": int(vc.get("P2", 0)),
        "P3": int(vc.get("P3", 0)),
        "total": int(len(triage_df)),
    }
