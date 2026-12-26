"""Episode-aware evaluation metrics, merchant-grouped CV, and threshold calibration (FR-A5)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score

PRECISION_HARD_GATE: float = 0.40


@dataclass(frozen=True)
class Episode:
    """Contiguous stretch of anomalous calendar days for a single merchant."""

    merchant_id: str
    start_day: date
    end_day: date
    length: int


def _to_binary_array(series: pd.Series) -> np.ndarray:
    if pd.api.types.is_bool_dtype(series):
        return series.to_numpy(dtype=np.int64)
    numeric = pd.to_numeric(series, errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
    return (numeric > 0.0).astype(np.int64)


def _resolve_days(df: pd.DataFrame) -> pd.Series:
    col = "day" if "day" in df.columns else "date"
    if col not in df.columns:
        raise ValueError("DataFrame must contain a 'day' or 'date' column")
    return pd.to_datetime(df[col]).dt.date


def extract_episodes(df: pd.DataFrame, flag_col: str = "is_anomaly") -> list[Episode]:
    """Extract consecutive flagged calendar-day episodes grouped by ``merchant_id``."""
    if df.empty:
        return []
    flags = _to_binary_array(df[flag_col])
    if not flags.any():
        return []

    flagged = pd.DataFrame(
        {
            "merchant_id": df["merchant_id"].astype(str).to_numpy(),
            "day": _resolve_days(df).to_numpy(),
        }
    ).loc[flags == 1]

    episodes: list[Episode] = []
    for mid, grp in flagged.groupby("merchant_id", sort=True):
        unique_days: list[date] = sorted(set(grp["day"].tolist()))
        start = unique_days[0]
        prev = unique_days[0]
        for cur in unique_days[1:]:
            if (cur - prev).days == 1:
                prev = cur
            else:
                episodes.append(Episode(str(mid), start, prev, (prev - start).days + 1))
                start = cur
                prev = cur
        episodes.append(Episode(str(mid), start, prev, (prev - start).days + 1))
    return episodes


def _flagged_days_by_merchant(
    merchants: np.ndarray,
    days: np.ndarray,
    flags: np.ndarray,
) -> dict[str, set[date]]:
    by_merchant: dict[str, set[date]] = {}
    for mid, d in zip(merchants[flags == 1], days[flags == 1], strict=True):
        by_merchant.setdefault(str(mid), set()).add(d)
    return by_merchant


def _compute_episode_stats(
    true_episodes: list[Episode],
    pred_episodes: list[Episode],
    true_days_by_m: dict[str, set[date]],
    pred_days_by_m: dict[str, set[date]],
) -> tuple[float, float, float, float]:
    n_true = len(true_episodes)
    n_pred = len(pred_episodes)
    detected_true = 0
    delays: list[int] = []

    for ep in true_episodes:
        hits = [
            d
            for d in pred_days_by_m.get(ep.merchant_id, set())
            if ep.start_day <= d <= ep.end_day
        ]
        if hits:
            detected_true += 1
            delays.append((min(hits) - ep.start_day).days)

    valid_pred = sum(
        1
        for pep in pred_episodes
        if any(
            pep.start_day <= d <= pep.end_day
            for d in true_days_by_m.get(pep.merchant_id, set())
        )
    )

    ep_recall = float(detected_true / n_true) if n_true > 0 else 0.0
    ep_precision = float(valid_pred / n_pred) if n_pred > 0 else 0.0
    ep_f1 = (
        float(2.0 * ep_precision * ep_recall / (ep_precision + ep_recall))
        if (ep_precision + ep_recall) > 0.0
        else 0.0
    )
    mean_delay = float(np.mean(delays)) if delays else 0.0
    return ep_precision, ep_recall, ep_f1, mean_delay


def evaluate_predictions(
    df: pd.DataFrame,
    y_true_col: str = "is_anomaly",
    y_pred_col: str = "pred_anomaly",
    score_col: str = "anomaly_score",
) -> dict[str, float | int | bool]:
    """Compute day-level and episode-level classification metrics."""
    if df.empty:
        return {
            "day_precision": 0.0,
            "day_recall": 0.0,
            "day_f1": 0.0,
            "pr_auc": 0.0,
            "false_alarm_rate": 0.0,
            "n_true_days": 0,
            "n_pred_days": 0,
            "n_true_episodes": 0,
            "n_pred_episodes": 0,
            "episode_precision": 0.0,
            "episode_recall": 0.0,
            "episode_f1": 0.0,
            "mean_detection_delay_days": 0.0,
            "passes_precision_guardrail": False,
        }

    y_true = _to_binary_array(df[y_true_col])
    y_pred = _to_binary_array(df[y_pred_col])
    scores = (
        np.nan_to_num(df[score_col].to_numpy(dtype=np.float64), nan=0.0)
        if score_col in df.columns
        else y_pred.astype(np.float64)
    )

    tp = int(((y_true == 1) & (y_pred == 1)).sum())
    fp = int(((y_true == 0) & (y_pred == 1)).sum())
    fn = int(((y_true == 1) & (y_pred == 0)).sum())
    tn = int(((y_true == 0) & (y_pred == 0)).sum())
    n_true_days = tp + fn
    n_pred_days = tp + fp

    day_prec = float(tp / n_pred_days) if n_pred_days > 0 else 0.0
    day_rec = float(tp / n_true_days) if n_true_days > 0 else 0.0
    day_f1 = (
        float(2.0 * day_prec * day_rec / (day_prec + day_rec))
        if (day_prec + day_rec) > 0.0
        else 0.0
    )
    far = float(fp / (fp + tn)) if (fp + tn) > 0 else 0.0
    pr_auc = (
        float(average_precision_score(y_true, scores))
        if 0 < n_true_days < len(y_true)
        else 0.0
    )

    merchants = df["merchant_id"].astype(str).to_numpy()
    days = _resolve_days(df).to_numpy()
    true_eps = extract_episodes(df, y_true_col)
    pred_eps = extract_episodes(df, y_pred_col)
    true_map = _flagged_days_by_merchant(merchants, days, y_true)
    pred_map = _flagged_days_by_merchant(merchants, days, y_pred)
    ep_prec, ep_rec, ep_f1, mean_delay = _compute_episode_stats(
        true_eps, pred_eps, true_map, pred_map
    )

    return {
        "day_precision": day_prec,
        "day_recall": day_rec,
        "day_f1": day_f1,
        "pr_auc": pr_auc,
        "false_alarm_rate": far,
        "n_true_days": n_true_days,
        "n_pred_days": n_pred_days,
        "n_true_episodes": len(true_eps),
        "n_pred_episodes": len(pred_eps),
        "episode_precision": ep_prec,
        "episode_recall": ep_rec,
        "episode_f1": ep_f1,
        "mean_detection_delay_days": mean_delay,
        "passes_precision_guardrail": bool(ep_prec >= PRECISION_HARD_GATE),
    }


def merchant_group_folds(
    df: pd.DataFrame,
    y_col: str = "is_anomaly",
    n_splits: int = 5,
) -> list[tuple[np.ndarray, np.ndarray]]:
    """Build deterministic merchant-grouped CV folds balancing positive merchants."""
    if df.empty:
        return []
    m_series = df["merchant_id"].astype(str)
    unique_merchants = sorted(m_series.unique().tolist())
    k_splits = min(max(int(n_splits), 2), len(unique_merchants))
    if k_splits < 2:
        raise ValueError("At least 2 distinct merchants are required for merchant_group_folds")

    y_bin = _to_binary_array(df[y_col])
    summary = (
        pd.DataFrame({"merchant_id": m_series.to_numpy(), "y": y_bin})
        .groupby("merchant_id", as_index=False)
        .agg(n_pos=("y", "sum"), n_rows=("y", "count"))
    )

    pos_m = (
        summary[summary["n_pos"] > 0]
        .sort_values(["n_pos", "merchant_id"], ascending=[False, True])["merchant_id"]
        .tolist()
    )
    neg_m = (
        summary[summary["n_pos"] == 0]
        .sort_values(["n_rows", "merchant_id"], ascending=[False, True])["merchant_id"]
        .tolist()
    )

    fold_buckets: list[set[str]] = [set() for _ in range(k_splits)]
    for idx, mid in enumerate(pos_m):
        fold_buckets[idx % k_splits].add(mid)
    for mid in neg_m:
        target_fold = min(range(k_splits), key=lambda f: (len(fold_buckets[f]), f))
        fold_buckets[target_fold].add(mid)

    m_arr = m_series.to_numpy()
    folds: list[tuple[np.ndarray, np.ndarray]] = []
    for f in range(k_splits):
        in_val = np.isin(m_arr, list(fold_buckets[f]))
        train_idx = np.flatnonzero(~in_val).astype(np.int64)
        val_idx = np.flatnonzero(in_val).astype(np.int64)
        folds.append((train_idx, val_idx))
    return folds


def calibrate_threshold(
    df: pd.DataFrame,
    score_col: str,
    y_col: str = "is_anomaly",
    min_episode_precision: float = 0.60,
) -> tuple[float, dict[str, Any]]:
    """Select threshold in ``[0.10, 0.95]`` maximizing ``episode_f1`` under precision gate."""
    grid = [round(float(t), 2) for t in np.arange(0.10, 0.95 + 1e-9, 0.01)]
    scores = np.nan_to_num(df[score_col].to_numpy(dtype=np.float64), nan=0.0)
    work = df.copy()

    candidates: list[tuple[float, dict[str, Any]]] = []
    for tau in grid:
        work["_tmp_pred"] = (scores >= tau).astype(np.int64)
        metrics = evaluate_predictions(
            work, y_true_col=y_col, y_pred_col="_tmp_pred", score_col=score_col
        )
        candidates.append((tau, metrics))

    tier_primary = [
        item for item in candidates if float(item[1]["episode_precision"]) >= min_episode_precision
    ]
    tier_guardrail = [
        item for item in candidates if float(item[1]["episode_precision"]) >= PRECISION_HARD_GATE
    ]

    if tier_primary:
        best_tau, best_m = max(
            tier_primary,
            key=lambda item: (float(item[1]["episode_f1"]), float(item[1]["day_f1"]), item[0]),
        )
    elif tier_guardrail:
        best_tau, best_m = max(
            tier_guardrail,
            key=lambda item: (float(item[1]["episode_f1"]), float(item[1]["day_f1"]), item[0]),
        )
    else:
        best_tau, best_m = max(
            candidates,
            key=lambda item: (
                float(item[1]["episode_precision"]),
                float(item[1]["episode_f1"]),
                float(item[1]["day_f1"]),
                item[0],
            ),
        )
    return float(best_tau), best_m
