"""Hybrid semi-supervised operational anomaly detector and 3-way model comparison (FR-A1..A6)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from satim.pipeline.evaluate import calibrate_threshold, evaluate_predictions
from satim.pipeline.signals import SIGNAL_COLS, compute_signals
from satim.pipeline.supervised_baseline import evaluate_supervised_cv
from satim.pipeline.unsupervised import fit_unsupervised, score_unsupervised
from satim.wording import assert_clean

SIGNAL_TO_ANOMALY_TYPE: dict[str, str] = {
    "s1_drop": "DROP_VOLUME",
    "s2_surge": "ATYPICAL_SURGE",
    "s3_reject": "SPIKE_DECLINED",
    "s4_interruption": "INTERRUPTION",
    "s5_atypical": "SPIKE_AMOUNT",
    "s6_cancel": "SPIKE_CANCELLED",
    "s7_channel_shift": "CHANNEL_SHIFT",
    "s8_multivariate": "MULTIVARIATE_SHIFT",
    "s9_peer_coldstart": "COLD_START_DEVIATION",
    "none": "NORMAL",
}

DEFAULT_SEVERITY_BANDS: dict[str, float] = {
    "low": 0.55,
    "medium": 0.68,
    "high": 0.80,
    "critical": 0.90,
}


@dataclass
class DetectionResult:
    """Scored train/test merchant-day tables, calibrated threshold, and 3-way comparison."""

    train_scored: pd.DataFrame
    test_scored: pd.DataFrame
    threshold: float
    metrics: dict[str, Any]
    comparison: list[dict[str, Any]]


def _sigmoid_gate(x: np.ndarray, center: float, scale: float) -> np.ndarray:
    safe_scale = max(float(scale), 1e-6)
    logits = np.clip((x - float(center)) / safe_scale, -40.0, 40.0)
    return 1.0 / (1.0 + np.exp(-logits))


def _map_clean_anomaly_type(signal_name: str) -> str:
    label = SIGNAL_TO_ANOMALY_TYPE.get(str(signal_name), "MULTIVARIATE_SHIFT")
    assert_clean(label)
    return label


def _assign_severity(
    scores: np.ndarray,
    threshold: float,
    bands: dict[str, Any],
) -> list[str]:
    med_cut = float(bands.get("medium", DEFAULT_SEVERITY_BANDS["medium"]))
    high_cut = float(bands.get("high", DEFAULT_SEVERITY_BANDS["high"]))
    crit_cut = float(bands.get("critical", DEFAULT_SEVERITY_BANDS["critical"]))

    severities: list[str] = []
    for raw_val in scores:
        val = float(raw_val)
        if val < threshold:
            severities.append("none")
        elif val >= crit_cut:
            severities.append("critical")
        elif val >= high_cut:
            severities.append("high")
        elif val >= med_cut:
            severities.append("medium")
        else:
            severities.append("low")
    return severities


def _adjust_signal_matrix(
    out: pd.DataFrame,
    raw_sig_matrix: np.ndarray,
    hcfg: dict[str, Any],
) -> tuple[np.ndarray, np.ndarray]:
    sig_mat = raw_sig_matrix.copy()
    has_act = out["has_activity"].astype(bool).to_numpy()
    tx_cnt = np.nan_to_num(out["tx_count"].to_numpy(dtype=np.float64), nan=0.0)

    s4_idx = SIGNAL_COLS.index("s4_interruption")
    gap_center = float(hcfg.get("low_vol_gap_tx_center", 12.0))
    gap_scale = float(hcfg.get("low_vol_gap_tx_scale", 2.5))
    gap_floor = float(hcfg.get("low_vol_gap_floor", 0.35))
    gap_gate = np.where(has_act, _sigmoid_gate(tx_cnt, gap_center, gap_scale), 1.0)
    sig_mat[:, s4_idx] = sig_mat[:, s4_idx] * (gap_floor + (1.0 - gap_floor) * gap_gate)

    s3_idx = SIGNAL_COLS.index("s3_reject")
    s6_idx = SIGNAL_COLS.index("s6_cancel")
    bad_center = float(hcfg.get("rate_min_bad_tx_center", 4.2))
    bad_scale = float(hcfg.get("rate_min_bad_tx_scale", 1.0))
    rate_floor = float(hcfg.get("rate_low_count_floor", 0.45))
    sys_min = int(hcfg.get("systemic_reject_min_merchants", 5))

    rej_cnt = tx_cnt * np.nan_to_num(out["reject_rate"].to_numpy(dtype=np.float64), nan=0.0)
    can_cnt = tx_cnt * np.nan_to_num(out["cancel_rate"].to_numpy(dtype=np.float64), nan=0.0)
    day_s3_high = (
        pd.Series(sig_mat[:, s3_idx] >= 0.80)
        .groupby(out["day"])
        .transform("sum")
        .to_numpy(dtype=np.float64)
    )

    rej_gate = _sigmoid_gate(rej_cnt, bad_center, bad_scale)
    can_gate = _sigmoid_gate(can_cnt, bad_center, bad_scale)
    rej_factor = np.maximum(
        rate_floor + (1.0 - rate_floor) * rej_gate,
        np.where(day_s3_high >= sys_min, 0.95, 0.0),
    )
    sig_mat[:, s3_idx] = np.clip(sig_mat[:, s3_idx] * rej_factor, 0.0, 1.0)
    sig_mat[:, s6_idx] = np.clip(
        sig_mat[:, s6_idx] * (rate_floor + (1.0 - rate_floor) * can_gate),
        0.0,
        1.0,
    )
    sys_s3_mask = (day_s3_high >= sys_min) & (sig_mat[:, s3_idx] >= 0.90) & (rej_cnt >= 3.0)
    return sig_mat, sys_s3_mask


def _apply_causal_persistence(
    out: pd.DataFrame,
    raw_scores: np.ndarray,
    hcfg: dict[str, Any],
) -> np.ndarray:
    prev_min = float(hcfg.get("persistence_prev_min", 0.42))
    curr_min = float(hcfg.get("persistence_curr_min", 0.38))
    boost = float(hcfg.get("persistence_boost", 0.16))
    if boost <= 0.0 or len(out) <= 1:
        return raw_scores.copy()

    persisted = raw_scores.copy()
    days_series = pd.to_datetime(out["day"]).dt.date
    for _, grp in out.groupby("merchant_id", sort=False):
        pos = grp.index.to_numpy()
        if pos.size <= 1:
            continue
        d_arr = days_series.iloc[pos].to_numpy()
        order = np.argsort(d_arr, kind="mergesort")
        ord_pos = pos[order]
        for k in range(1, len(ord_pos)):
            cur_i = int(ord_pos[k])
            prev_i = int(ord_pos[k - 1])
            is_consecutive = (d_arr[order[k]] - d_arr[order[k - 1]]).days == 1
            if is_consecutive and raw_scores[prev_i] >= prev_min and raw_scores[cur_i] >= curr_min:
                persisted[cur_i] = min(1.0, float(raw_scores[cur_i] + boost * raw_scores[prev_i]))
    return persisted


def _select_primary_signals(
    sig_matrix: np.ndarray,
    s8_scores: np.ndarray,
    anomaly_scores: np.ndarray,
    co_moving_holiday: np.ndarray,
    min_primary: float,
) -> list[str]:
    best_indices = sig_matrix.argmax(axis=1)
    best_named = sig_matrix.max(axis=1)

    chosen: list[str] = []
    for idx, named_val, s8_val, hyb_val, is_hol_dip in zip(
        best_indices,
        best_named,
        s8_scores,
        anomaly_scores,
        co_moving_holiday,
        strict=True,
    ):
        if is_hol_dip and float(hyb_val) < min_primary:
            chosen.append("none")
        elif float(named_val) >= 0.50:
            chosen.append(SIGNAL_COLS[int(idx)])
        elif max(float(named_val), float(s8_val)) >= min_primary:
            chosen.append(
                "s8_multivariate" if float(s8_val) > float(named_val) else SIGNAL_COLS[int(idx)]
            )
        else:
            chosen.append("none")
    return chosen


def score_hybrid(
    df: pd.DataFrame,
    cfg: dict[str, Any],
    threshold: float | None = None,
) -> pd.DataFrame:
    """Blend interpretable signals S1-S7 & S9 with Isolation Forest S8 into [0.0, 1.0]."""
    out = df.copy().reset_index(drop=True)
    if out.empty:
        out["anomaly_score"] = pd.Series(dtype=np.float64)
        out["primary_signal"] = pd.Series(dtype=str)
        out["anomaly_type"] = pd.Series(dtype=str)
        out["severity"] = pd.Series(dtype=str)
        return out

    if not all(col in out.columns for col in SIGNAL_COLS):
        out = compute_signals(out, cfg)

    hcfg = cfg.get("hybrid", {}) if isinstance(cfg, dict) else {}
    w_max = float(hcfg.get("max_signal_weight", 0.55))
    w_s8 = float(hcfg.get("s8_weight", 0.30))
    w_sec = float(hcfg.get("second_signal_boost", 0.15))
    hol_cap = float(hcfg.get("holiday_score_cap_factor", 0.45))
    hol_net_tol = float(hcfg.get("holiday_network_ratio_tolerance", 0.30))
    min_primary = float(cfg.get("signals", {}).get("min_primary_score", 0.30))
    bands = hcfg.get("severity_bands", DEFAULT_SEVERITY_BANDS)
    active_thr = (
        float(threshold)
        if threshold is not None
        else float(hcfg.get("default_threshold", bands.get("low", 0.55)))
    )

    raw_sig_matrix = np.clip(
        np.nan_to_num(out[list(SIGNAL_COLS)].to_numpy(dtype=np.float64), nan=0.0),
        0.0,
        1.0,
    )
    sig_matrix, sys_s3_mask = _adjust_signal_matrix(out, raw_sig_matrix, hcfg)
    sorted_sigs = np.sort(sig_matrix, axis=1)
    top1 = sorted_sigs[:, -1]
    top2 = sorted_sigs[:, -2] if sorted_sigs.shape[1] >= 2 else np.zeros(len(out), dtype=np.float64)

    s8 = (
        np.clip(
            np.nan_to_num(out["s8_multivariate"].to_numpy(dtype=np.float64), nan=0.0),
            0.0,
            1.0,
        )
        if "s8_multivariate" in out.columns
        else np.zeros(len(out), dtype=np.float64)
    )
    out["s8_multivariate"] = s8

    weight_sum = max(w_max + w_s8 + w_sec, 1e-6)
    blended = (w_max * top1 + w_s8 * s8 + w_sec * top2) / weight_sum

    has_act = out["has_activity"].astype(bool).to_numpy()
    is_hol = (
        out["is_holiday"].astype(bool).to_numpy()
        if "is_holiday" in out.columns
        else np.zeros(len(out), dtype=bool)
    )
    base_tx = np.nan_to_num(out["base_tx_count"].to_numpy(dtype=np.float64), nan=0.0)
    sil_min_tx = float(hcfg.get("silence_min_base_tx", 6.0))
    full_silence = (~has_act) & (base_tx >= sil_min_tx) & (~is_hol)
    blended = np.where(
        full_silence,
        np.maximum(blended, 0.78 * top1 + 0.22 * np.maximum(s8, top2)),
        blended,
    )
    s3_adj = sig_matrix[:, SIGNAL_COLS.index("s3_reject")]
    blended = np.where(sys_s3_mask, np.maximum(blended, 0.72 * s3_adj + 0.28 * s8), blended)

    warmup_days = float(hcfg.get("warmup_days", 21.0))
    warmup_floor = float(hcfg.get("warmup_floor", 0.78))
    hist = (
        np.nan_to_num(out["history_days"].to_numpy(dtype=np.float64), nan=warmup_days)
        if "history_days" in out.columns
        else np.full(len(out), warmup_days, dtype=np.float64)
    )
    is_own = out["baseline_source"].astype(str).to_numpy() == "own"
    warmup = np.where(
        is_own & (hist < warmup_days),
        warmup_floor + (1.0 - warmup_floor) * np.clip(hist / max(warmup_days, 1.0), 0.0, 1.0),
        1.0,
    )
    persisted = _apply_causal_persistence(out, blended * warmup, hcfg)

    s3_raw = out["s3_reject"].to_numpy(dtype=np.float64)
    s4_adj = sig_matrix[:, SIGNAL_COLS.index("s4_interruption")]
    net_ratio = (
        np.nan_to_num(out["network_ratio_tx"].to_numpy(dtype=np.float64), nan=1.0)
        if "network_ratio_tx" in out.columns
        else np.ones(len(out), dtype=np.float64)
    )
    co_moving_holiday = (
        is_hol
        & (s3_raw < 0.5)
        & (s4_adj < 0.5)
        & ((np.abs(net_ratio - 1.0) <= hol_net_tol) | has_act)
    )

    scores = np.where(co_moving_holiday, persisted * hol_cap, persisted)
    scores = np.clip(np.nan_to_num(scores, nan=0.0, posinf=1.0, neginf=0.0), 0.0, 1.0)

    primary = _select_primary_signals(raw_sig_matrix, s8, scores, co_moving_holiday, min_primary)
    anomaly_types = [_map_clean_anomaly_type(sig) for sig in primary]
    severities = _assign_severity(scores, active_thr, bands)

    if "holiday_name" in out.columns:
        out["holiday_name"] = out["holiday_name"].fillna("").astype(str)

    out["anomaly_score"] = scores.astype(np.float64)
    out["primary_signal"] = primary
    out["anomaly_type"] = anomaly_types
    out["severity"] = severities
    return out


def _align_training_labels(train_df: pd.DataFrame, y_train: pd.DataFrame) -> pd.DataFrame:
    out = train_df.drop(columns=["is_anomaly"], errors="ignore").copy().reset_index(drop=True)
    out["day"] = pd.to_datetime(out["day"]).dt.date

    if y_train.empty:
        out["is_anomaly"] = 0
        return out

    date_col = "day" if "day" in y_train.columns else "date"
    raw_flag = pd.to_numeric(y_train["is_anomaly"], errors="coerce").fillna(0.0)
    lbl = pd.DataFrame(
        {
            "merchant_id": y_train["merchant_id"].astype(str).str.strip(),
            "day": pd.to_datetime(y_train[date_col]).dt.date,
            "is_anomaly": (raw_flag > 0.0).astype(np.int64),
        }
    ).drop_duplicates(subset=["merchant_id", "day"], keep="first")

    merged = out.merge(lbl, on=["merchant_id", "day"], how="left")
    merged["is_anomaly"] = merged["is_anomaly"].fillna(0).astype(np.int64)
    return merged


def _ensure_signals_causal(
    train_df: pd.DataFrame,
    test_df: pd.DataFrame,
    cfg: dict[str, Any],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    has_train = all(col in train_df.columns for col in SIGNAL_COLS)
    has_test = test_df.empty or all(col in test_df.columns for col in SIGNAL_COLS)
    if has_train and has_test:
        return train_df.copy().reset_index(drop=True), test_df.copy().reset_index(drop=True)

    tr_work = train_df.copy().reset_index(drop=True)
    te_work = test_df.copy().reset_index(drop=True)
    tr_work["_row_split"] = "train"
    te_work["_row_split"] = "test"
    combined = compute_signals(pd.concat([tr_work, te_work], ignore_index=True), cfg)
    tr_out = (
        combined[combined["_row_split"] == "train"]
        .drop(columns=["_row_split"])
        .reset_index(drop=True)
    )
    te_out = (
        combined[combined["_row_split"] == "test"]
        .drop(columns=["_row_split"])
        .reset_index(drop=True)
    )
    tr_out["is_anomaly"] = tr_work["is_anomaly"].to_numpy(dtype=np.int64)
    return tr_out, te_out


def _comparison_entry(
    model_name: str,
    threshold: float,
    metrics: dict[str, Any],
    *,
    selected: bool,
) -> dict[str, Any]:
    return {
        "model_name": model_name,
        "selected": selected,
        "threshold": float(threshold),
        **metrics,
    }


def fit_and_score_hybrid(
    train_df: pd.DataFrame,
    test_df: pd.DataFrame,
    y_train: pd.DataFrame,
    cfg: dict[str, Any],
) -> DetectionResult:
    """Fit semi-supervised detector on train, calibrate threshold, score test, and compare."""
    if train_df.empty:
        raise ValueError("Cannot fit hybrid detector on an empty training DataFrame")

    labeled_train = _align_training_labels(train_df, y_train)
    tr_sig, te_sig = _ensure_signals_causal(labeled_train, test_df, cfg)

    normal_mask = tr_sig["is_anomaly"] == 0
    unsup_bundle = fit_unsupervised(tr_sig, cfg, normal_mask=normal_mask)
    tr_unsup = score_unsupervised(tr_sig, unsup_bundle)
    te_unsup = score_unsupervised(te_sig, unsup_bundle)

    # Score train strictly on train; score test with causal t-1 continuity from train tail.
    train_scored = score_hybrid(tr_unsup, cfg)
    if te_unsup.empty:
        test_scored = score_hybrid(te_unsup, cfg)
    else:
        tr_tail = tr_unsup.drop(columns=["is_anomaly"], errors="ignore").copy()
        tr_tail["_hyb_split"] = "train"
        te_part = te_unsup.copy()
        te_part["_hyb_split"] = "test"
        both_scored = score_hybrid(pd.concat([tr_tail, te_part], ignore_index=True), cfg)
        test_scored = (
            both_scored[both_scored["_hyb_split"] == "test"]
            .drop(columns=["_hyb_split"])
            .reset_index(drop=True)
        )

    hcfg = cfg.get("hybrid", {}) if isinstance(cfg, dict) else {}
    min_ep_prec = float(
        hcfg.get(
            "min_episode_precision",
            cfg.get("threshold", {}).get("min_episode_precision", 0.60),
        )
    )
    bands = hcfg.get("severity_bands", DEFAULT_SEVERITY_BANDS)

    threshold, _ = calibrate_threshold(
        train_scored,
        score_col="anomaly_score",
        y_col="is_anomaly",
        min_episode_precision=min_ep_prec,
    )

    for frame in (train_scored, test_scored):
        scores = frame["anomaly_score"].to_numpy(dtype=np.float64)
        frame["pred_anomaly"] = (scores >= threshold).astype(np.int64)
        frame["severity"] = _assign_severity(scores, threshold, bands)

    hybrid_metrics = evaluate_predictions(
        train_scored,
        y_true_col="is_anomaly",
        y_pred_col="pred_anomaly",
        score_col="anomaly_score",
    )

    if_tau, if_metrics = calibrate_threshold(
        train_scored,
        score_col="s8_multivariate",
        y_col="is_anomaly",
        min_episode_precision=min_ep_prec,
    )
    sup_res = evaluate_supervised_cv(train_scored, cfg)

    comparison = [
        _comparison_entry("hybrid_engine", threshold, hybrid_metrics, selected=True),
        _comparison_entry("unsupervised_iforest_only", if_tau, if_metrics, selected=False),
        _comparison_entry(
            "supervised_lgbm",
            float(sup_res["threshold"]),
            sup_res["metrics"],
            selected=False,
        ),
    ]

    return DetectionResult(
        train_scored=train_scored,
        test_scored=test_scored,
        threshold=float(threshold),
        metrics=hybrid_metrics,
        comparison=comparison,
    )
