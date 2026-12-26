"""Read-only artifact repository overlaying live SQLite operator state for FastAPI."""

from __future__ import annotations

import json
import math
from datetime import date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from satim.pipeline.evaluate import evaluate_predictions, extract_episodes
from satim.storage.state import OperatorStateStore


def _to_json_scalar(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, bool | np.bool_):
        return bool(val)
    if isinstance(val, int | np.integer):
        return int(val)
    if isinstance(val, float | np.floating):
        fval = float(val)
        return round(fval, 6) if math.isfinite(fval) else None
    if isinstance(val, datetime | pd.Timestamp):
        return val.isoformat()
    if isinstance(val, date):
        return val.isoformat()
    try:
        if pd.isna(val):
            return None
    except (TypeError, ValueError):
        pass
    return val


def _frame_to_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    if df.empty:
        return []
    return [
        {str(k): _to_json_scalar(v) for k, v in rec.items()}
        for rec in df.to_dict(orient="records")
    ]


class ArtifactRepository:
    """Cached reader for processed Parquet/JSON pipeline artifacts plus operator state."""

    def __init__(self, processed_dir: Path, state_db_path: Path) -> None:
        self.processed_dir = Path(processed_dir)
        self.state_store = OperatorStateStore(Path(state_db_path))

        self._merchants: pd.DataFrame = pd.DataFrame()
        self._daily: pd.DataFrame = pd.DataFrame()
        self._hourly: pd.DataFrame = pd.DataFrame()
        self._anomalies_train: pd.DataFrame = pd.DataFrame()
        self._anomalies_test: pd.DataFrame = pd.DataFrame()
        self._triage: pd.DataFrame = pd.DataFrame()
        self._forecasts: pd.DataFrame = pd.DataFrame()
        self._health: pd.DataFrame = pd.DataFrame()
        self._run_summary: dict[str, Any] = {}
        self._portfolio_summary: dict[str, Any] = {}
        self._model_comparison_rows: list[dict[str, Any]] = []

        self.reload()

    def _read_parquet(self, name: str) -> pd.DataFrame:
        path = self.processed_dir / name
        if not path.is_file():
            raise FileNotFoundError(f"Processed artifact not found: {path}")
        return pd.read_parquet(path)

    def _read_json(self, name: str) -> Any:
        path = self.processed_dir / name
        if not path.is_file():
            raise FileNotFoundError(f"Processed artifact not found: {path}")
        return json.loads(path.read_text(encoding="utf-8"))

    def reload(self) -> None:
        """Load or refresh all Parquet and JSON artifacts from ``processed_dir``."""
        self._merchants = self._read_parquet("merchants.parquet")
        self._daily = self._read_parquet("daily_features.parquet")
        self._hourly = self._read_parquet("hourly_features.parquet")
        self._anomalies_train = self._read_parquet("anomalies_train.parquet")
        self._anomalies_test = self._read_parquet("anomalies_test.parquet")
        self._triage = self._read_parquet("triage_queue.parquet")
        self._forecasts = self._read_parquet("forecasts.parquet")
        self._health = self._read_parquet("merchant_health.parquet")
        self._run_summary = self._read_json("run_summary.json")
        self._portfolio_summary = self._read_json("portfolio_summary.json")
        raw_comp = self._read_json("model_comparison.json")
        self._model_comparison_rows = raw_comp if isinstance(raw_comp, list) else []

    def get_run_summary(self) -> dict[str, Any]:
        return dict(self._run_summary)

    def get_portfolio_summary(self) -> dict[str, Any]:
        return dict(self._portfolio_summary)

    def get_model_comparison(self) -> dict[str, Any]:
        selected = next(
            (row["model_name"] for row in self._model_comparison_rows if row.get("selected")),
            "hybrid_engine",
        )
        return {
            "selected_model": selected,
            "threshold": self._run_summary.get("threshold"),
            "models": list(self._model_comparison_rows),
        }

    def list_merchants(
        self,
        status: str | None = None,
        category: str | None = None,
        search: str | None = None,
    ) -> list[dict[str, Any]]:
        if self._health.empty:
            return []

        merged = self._health.copy()
        extra_cols = [
            c
            for c in (
                "merchant_id",
                "first_seen",
                "last_seen",
                "history_days_at_test_start",
                "is_new_in_test",
            )
            if c in self._merchants.columns
        ]
        if extra_cols and "merchant_id" in extra_cols:
            merged = merged.merge(self._merchants[extra_cols], on="merchant_id", how="left")

        if status:
            target_status = status.strip().lower()
            merged = merged[merged["health_status"].astype(str).str.lower() == target_status]
        if category:
            target_cat = category.strip().lower()
            merged = merged[merged["category"].astype(str).str.lower() == target_cat]
        if search:
            q = search.strip().lower()
            mask = merged["merchant_id"].astype(str).str.lower().str.contains(
                q, regex=False
            ) | merged["category"].astype(str).str.lower().str.contains(q, regex=False)
            merged = merged[mask]

        return _frame_to_records(merged)

    def get_merchant_detail(self, merchant_id: str) -> dict[str, Any] | None:
        mid = str(merchant_id).strip()
        prof_df = self._merchants[self._merchants["merchant_id"].astype(str) == mid]
        health_df = self._health[self._health["merchant_id"].astype(str) == mid]
        if prof_df.empty and health_df.empty:
            return None

        daily_sub = self._daily[self._daily["merchant_id"].astype(str) == mid].copy()
        if not daily_sub.empty and "day" in daily_sub.columns:
            daily_sub = daily_sub.sort_values("day", kind="mergesort")

        hourly_sub = self._hourly[self._hourly["merchant_id"].astype(str) == mid].copy()
        if not hourly_sub.empty:
            sort_cols = [c for c in ("day", "hour") if c in hourly_sub.columns]
            if sort_cols:
                hourly_sub = hourly_sub.sort_values(sort_cols, kind="mergesort")

        anoms_sub = (
            daily_sub[daily_sub["pred_anomaly"] == 1]
            if not daily_sub.empty and "pred_anomaly" in daily_sub.columns
            else daily_sub.iloc[0:0]
        )

        profile = _frame_to_records(prof_df)[0] if not prof_df.empty else {"merchant_id": mid}
        health = _frame_to_records(health_df)[0] if not health_df.empty else {"merchant_id": mid}
        return {
            "profile": profile,
            "health": health,
            "daily_series": _frame_to_records(daily_sub),
            "hourly_series": _frame_to_records(hourly_sub),
            "anomalies": _frame_to_records(anoms_sub),
            "forecasts": self.get_forecasts(mid),
        }

    def _overlay_triage_records(self) -> list[dict[str, Any]]:
        records = _frame_to_records(self._triage)
        states = self.state_store.get_all_states()
        for item in records:
            tid = str(item["triage_id"])
            state = states.get(tid)
            if state is not None:
                item["status"] = state["status"]
                item["assignee"] = state["assignee"]
                item["note"] = state["note"]
                item["updated_at"] = state["updated_at"]
            else:
                item.setdefault("status", "open")
                item["assignee"] = None
                item["note"] = None
                item["updated_at"] = None
        return records

    def list_triage_queue(
        self,
        priority_band: str | None = None,
        status: str | None = None,
        anomaly_type: str | None = None,
        split: str | None = None,
    ) -> list[dict[str, Any]]:
        items = self._overlay_triage_records()
        if priority_band:
            want_band = priority_band.strip().upper()
            items = [x for x in items if str(x.get("priority_band", "")).upper() == want_band]
        if status:
            want_status = status.strip().lower()
            items = [x for x in items if str(x.get("status", "")).lower() == want_status]
        if anomaly_type:
            want_type = anomaly_type.strip().upper()
            items = [x for x in items if str(x.get("anomaly_type", "")).upper() == want_type]
        if split:
            want_split = split.strip().lower()
            items = [x for x in items if str(x.get("split", "")).lower() == want_split]
        return items

    def update_triage_item(
        self,
        triage_id: str,
        status: str,
        assignee: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        tid = str(triage_id).strip()
        existing_ids = (
            set(self._triage["triage_id"].astype(str).tolist())
            if not self._triage.empty and "triage_id" in self._triage.columns
            else set()
        )
        if tid not in existing_ids:
            raise KeyError(f"Unknown triage_id: {tid}")

        self.state_store.update_triage(tid, status=status, assignee=assignee, note=note)
        for item in self._overlay_triage_records():
            if item["triage_id"] == tid:
                return item
        raise KeyError(f"Unknown triage_id: {tid}")

    def get_forecasts(self, merchant_id: str | None = None) -> list[dict[str, Any]]:
        if self._forecasts.empty:
            return []
        sub = self._forecasts
        if merchant_id is not None:
            mid = str(merchant_id).strip()
            sub = sub[sub["merchant_id"].astype(str) == mid]
        return _frame_to_records(sub)

    def get_audit_log(
        self,
        triage_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        return self.state_store.get_audit_log(triage_id=triage_id, limit=limit)

    def get_ypred_csv(self) -> str:
        """Return ``y_pred_anomalies.csv`` content aligned with the test submission format."""
        candidates = [
            self.processed_dir.parent / "outputs" / "y_pred_anomalies.csv",
            self.processed_dir.parent.parent / "outputs" / "y_pred_anomalies.csv",
        ]
        for path in candidates:
            if path.is_file():
                return path.read_text(encoding="utf-8")

        if self._daily.empty:
            return "merchant_id,date,is_anomaly,anomaly_score\n"

        test_df = self._daily[self._daily["split"].astype(str) == "test"].copy()
        if test_df.empty:
            return "merchant_id,date,is_anomaly,anomaly_score\n"

        date_col = "day" if "day" in test_df.columns else "date"
        test_df["date"] = pd.to_datetime(test_df[date_col]).dt.strftime("%Y-%m-%d")
        test_df = test_df.sort_values(["merchant_id", "date"], kind="mergesort")
        out = pd.DataFrame(
            {
                "merchant_id": test_df["merchant_id"].astype(str),
                "date": test_df["date"].astype(str),
                "is_anomaly": test_df["pred_anomaly"].astype(np.int64),
                "anomaly_score": np.round(
                    np.clip(test_df["anomaly_score"].to_numpy(dtype=np.float64), 0.0, 1.0),
                    6,
                ),
            }
        )
        return out.to_csv(index=False, lineterminator="\n", float_format="%.6f")

    def simulate_threshold(self, threshold: float) -> dict[str, Any]:
        """Compute read-only train/test tradeoff metrics at ``threshold`` without mutating state."""
        tau = float(threshold)
        train_df = self._daily[self._daily["split"].astype(str) == "train"].copy()
        test_df = self._daily[self._daily["split"].astype(str) == "test"].copy()

        if not train_df.empty:
            tr_scores = np.nan_to_num(
                train_df["anomaly_score"].to_numpy(dtype=np.float64), nan=0.0
            )
            train_df["_sim_pred"] = (tr_scores >= tau).astype(np.int64)
            raw_metrics = evaluate_predictions(
                train_df,
                y_true_col="is_anomaly",
                y_pred_col="_sim_pred",
                score_col="anomaly_score",
            )
            train_metrics = {str(k): _to_json_scalar(v) for k, v in raw_metrics.items()}
        else:
            train_metrics = {
                "day_precision": 0.0,
                "day_recall": 0.0,
                "day_f1": 0.0,
                "false_alarm_rate": 0.0,
                "n_pred_days": 0,
                "n_true_days": 0,
                "episode_precision": 0.0,
                "episode_recall": 0.0,
                "episode_f1": 0.0,
                "n_pred_episodes": 0,
                "n_true_episodes": 0,
                "passes_precision_guardrail": False,
            }

        total_test = int(len(test_df))
        if total_test > 0:
            te_scores = np.nan_to_num(
                test_df["anomaly_score"].to_numpy(dtype=np.float64), nan=0.0
            )
            test_df["_sim_pred"] = (te_scores >= tau).astype(np.int64)
            n_test_pred = int(test_df["_sim_pred"].sum())
            n_test_eps = len(extract_episodes(test_df, "_sim_pred"))
            pct_flagged = round(100.0 * float(n_test_pred) / float(total_test), 2)
        else:
            n_test_pred = 0
            n_test_eps = 0
            pct_flagged = 0.0

        return {
            "threshold": round(tau, 4),
            "train_metrics": train_metrics,
            "test_summary": {
                "total_rows": total_test,
                "n_pred_days": n_test_pred,
                "pct_flagged": pct_flagged,
                "n_pred_episodes": n_test_eps,
            },
        }
