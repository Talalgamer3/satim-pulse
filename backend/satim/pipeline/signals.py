"""Interpretable statistical signal scorers S1-S7 and S9 (FR-A2, FR-A6)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

SIGNAL_COLS: tuple[str, ...] = (
    "s1_drop",
    "s2_surge",
    "s3_reject",
    "s4_interruption",
    "s5_atypical",
    "s6_cancel",
    "s7_channel_shift",
    "s9_peer_coldstart",
)


def _sigmoid_score(x: np.ndarray | float, center: float, scale: float) -> np.ndarray:
    """Map evidence ``x`` smoothly into ``[0.0, 1.0]`` with overflow protection."""
    arr = np.nan_to_num(np.asarray(x, dtype=np.float64), nan=-1e6, posinf=1e6, neginf=-1e6)
    safe_scale = max(float(scale), 1e-6)
    logits = np.clip((arr - float(center)) / safe_scale, -40.0, 40.0)
    return 1.0 / (1.0 + np.exp(-logits))


def _score_s1_drop(df: pd.DataFrame, scfg: dict[str, Any]) -> np.ndarray:
    c = scfg.get("s1_drop", {})
    z_center = float(c.get("z_center", 3.0))
    z_scale = float(c.get("z_scale", 0.8))
    frac_center = float(c.get("drop_frac_center", 0.35))
    frac_scale = float(c.get("drop_frac_scale", 0.08))
    min_base_tx = float(c.get("min_base_tx", 3.0))
    hol_damp = float(c.get("holiday_damping", 0.15))
    hol_net_min = float(c.get("holiday_network_ratio_min", 0.70))

    neg_z_tx = -df["z_tx_count"].to_numpy(dtype=np.float64)
    neg_z_amt = -df["z_amount_sum"].to_numpy(dtype=np.float64)
    drop_tx = 1.0 - df["ratio_tx_count"].to_numpy(dtype=np.float64)
    drop_amt = 1.0 - df["ratio_amount_sum"].to_numpy(dtype=np.float64)
    base_tx = df["base_tx_count"].to_numpy(dtype=np.float64)

    vol_score = _sigmoid_score(neg_z_tx, z_center, z_scale) * _sigmoid_score(
        drop_tx, frac_center, frac_scale
    )
    amt_score = _sigmoid_score(neg_z_amt, z_center, z_scale) * _sigmoid_score(
        drop_amt, frac_center, frac_scale
    )
    base_gate = _sigmoid_score(base_tx, min_base_tx, 0.7)
    raw = np.maximum(vol_score, amt_score) * base_gate

    # Let s4_interruption lead on complete zero-activity days while keeping s1 high on drops.
    has_act = df["has_activity"].to_numpy(dtype=bool)
    raw = np.where(has_act, raw, raw * 0.85)

    is_hol = (
        df["is_holiday"].to_numpy(dtype=bool)
        if "is_holiday" in df.columns
        else np.zeros(len(df), dtype=bool)
    )
    net_ratio = df["network_ratio_tx"].to_numpy(dtype=np.float64)
    hol_factor = hol_damp + (1.0 - hol_damp) * _sigmoid_score(
        hol_net_min - net_ratio, 0.15, 0.05
    )
    return np.where(is_hol, raw * hol_factor, raw)


def _score_s2_surge(df: pd.DataFrame, scfg: dict[str, Any]) -> np.ndarray:
    c = scfg.get("s2_surge", {})
    z_center = float(c.get("z_center", 3.0))
    z_scale = float(c.get("z_scale", 0.8))
    r_center = float(c.get("ratio_center", 1.70))
    r_scale = float(c.get("ratio_scale", 0.25))
    min_tx = float(c.get("min_tx_for_ticket", 5.0))
    net_damp = float(c.get("network_surge_damping", 0.60))

    z_tx = df["z_tx_count"].to_numpy(dtype=np.float64)
    r_tx = df["ratio_tx_count"].to_numpy(dtype=np.float64)
    z_amt = df["z_amount_sum"].to_numpy(dtype=np.float64)
    r_amt = df["ratio_amount_sum"].to_numpy(dtype=np.float64)
    z_tkt = df["z_avg_ticket"].to_numpy(dtype=np.float64)
    r_tkt = df["ratio_avg_ticket"].to_numpy(dtype=np.float64)
    tx_cnt = df["tx_count"].to_numpy(dtype=np.float64)
    net_ratio = df["network_ratio_tx"].to_numpy(dtype=np.float64)

    vol_surge = _sigmoid_score(z_tx, z_center, z_scale) * _sigmoid_score(r_tx, r_center, r_scale)
    # Dampen volume surge if the entire network surged together cleanly.
    co_surge = (r_tx > 1.5) & (net_ratio < 1.25)
    vol_surge = np.where(co_surge, vol_surge * net_damp, vol_surge)

    amt_surge = _sigmoid_score(z_amt, z_center, z_scale) * _sigmoid_score(
        r_amt, r_center, r_scale
    )
    tkt_gate = _sigmoid_score(tx_cnt, min_tx, 1.0)
    tkt_surge = (
        _sigmoid_score(z_tkt, z_center + 0.2, z_scale)
        * _sigmoid_score(r_tkt, r_center, r_scale)
        * tkt_gate
    )
    return np.maximum.reduce([vol_surge, amt_surge, tkt_surge])


def _score_rate_spike(
    rate: np.ndarray,
    base_rate: np.ndarray,
    z_rate: np.ndarray,
    tx_cnt: np.ndarray,
    rcfg: dict[str, Any],
    default_delta: float,
) -> np.ndarray:
    z_center = float(rcfg.get("z_center", 3.0))
    z_scale = float(rcfg.get("z_scale", 0.8))
    d_center = float(rcfg.get("delta_center", default_delta))
    d_scale = float(rcfg.get("delta_scale", 0.04))
    min_tx_center = float(rcfg.get("min_tx_center", 5.5))
    min_tx_scale = float(rcfg.get("min_tx_scale", 1.0))

    delta = rate - base_rate
    z_part = _sigmoid_score(z_rate, z_center, z_scale)
    d_part = _sigmoid_score(delta, d_center, d_scale)
    support = _sigmoid_score(tx_cnt, min_tx_center, min_tx_scale)
    return z_part * d_part * support


def _score_s4_interruption(df: pd.DataFrame, scfg: dict[str, Any]) -> np.ndarray:
    c = scfg.get("s4_interruption", {})
    base_tx_center = float(c.get("min_base_tx_center", 3.5))
    base_tx_scale = float(c.get("min_base_tx_scale", 0.7))
    gap_center = float(c.get("gap_center_hours", 6.0))
    gap_scale = float(c.get("gap_scale_hours", 0.8))
    act_hr_center = float(c.get("min_base_active_hours_center", 7.5))
    act_hr_scale = float(c.get("min_base_active_hours_scale", 1.2))

    has_act = df["has_activity"].to_numpy(dtype=bool)
    base_tx = df["base_tx_count"].to_numpy(dtype=np.float64)
    base_act_hr = df["base_active_hours"].to_numpy(dtype=np.float64)
    max_gap = df["max_gap_hours"].to_numpy(dtype=np.float64)

    base_tx_gate = _sigmoid_score(base_tx, base_tx_center, base_tx_scale)
    silence_score = np.where(~has_act, base_tx_gate, 0.0)

    gap_gate = _sigmoid_score(base_act_hr, act_hr_center, act_hr_scale) * base_tx_gate
    gap_score = np.where(has_act, _sigmoid_score(max_gap, gap_center, gap_scale) * gap_gate, 0.0)
    return np.maximum(silence_score, gap_score)


def _score_s5_atypical(df: pd.DataFrame, scfg: dict[str, Any]) -> np.ndarray:
    c = scfg.get("s5_atypical", {})
    z_center = float(c.get("z_center", 3.5))
    z_scale = float(c.get("z_scale", 0.8))
    min_tx_center = float(c.get("min_tx_center", 5.5))
    min_tx_scale = float(c.get("min_tx_scale", 1.0))

    abs_tkt = np.abs(df["z_avg_ticket"].to_numpy(dtype=np.float64))
    abs_crd = np.abs(df["z_unique_cards"].to_numpy(dtype=np.float64))
    abs_ahr = np.abs(df["z_active_hours"].to_numpy(dtype=np.float64))
    has_act = df["has_activity"].to_numpy(dtype=bool)
    tx_cnt = df["tx_count"].to_numpy(dtype=np.float64)

    weighted = 0.45 * abs_tkt + 0.30 * abs_crd + 0.25 * abs_ahr
    peak = 0.75 * np.maximum.reduce([abs_tkt, abs_crd, abs_ahr])
    combined = np.maximum(weighted, peak)
    support = _sigmoid_score(tx_cnt, min_tx_center, min_tx_scale)
    return np.where(has_act, _sigmoid_score(combined, z_center, z_scale) * support, 0.0)


def _score_s7_channel_shift(df: pd.DataFrame, scfg: dict[str, Any]) -> np.ndarray:
    share_cols = sorted(col for col in df.columns if col.startswith("share_"))
    if not share_cols or df.empty:
        return np.zeros(len(df), dtype=np.float64)

    c = scfg.get("s7_channel_shift", {})
    win_days = int(c.get("window_days", 28))
    min_prior_active = int(c.get("min_prior_active_days", 3))
    l1_center = float(c.get("l1_center", 0.55))
    l1_scale = float(c.get("l1_scale", 0.10))
    min_tx_center = float(c.get("min_tx_center", 6.0))
    min_tx_scale = float(c.get("min_tx_scale", 1.2))

    shares = df[share_cols].to_numpy(dtype=np.float64)
    has_act = df["has_activity"].to_numpy(dtype=bool)
    tx_cnt = df["tx_count"].to_numpy(dtype=np.float64)
    days_series = pd.to_datetime(df["day"]).dt.date

    l1_dist = np.zeros(len(df), dtype=np.float64)
    valid_prior = np.zeros(len(df), dtype=bool)

    for _, grp in df.groupby("merchant_id", sort=False):
        pos = grp.index.to_numpy()
        m_days_arr = days_series.iloc[pos].to_numpy()
        order = np.argsort(m_days_arr, kind="mergesort")
        ord_pos = pos[order]
        m_days: list[date] = [m_days_arr[k] for k in order]
        m_shares = shares[ord_pos]
        m_act = has_act[ord_pos]

        left = 0
        for i, cur_day in enumerate(m_days):
            min_day = cur_day - timedelta(days=win_days)
            while left < i and m_days[left] < min_day:
                left += 1
            if not m_act[i] or i == 0:
                continue
            prior_slice = m_shares[left:i][m_act[left:i]]
            if prior_slice.shape[0] < min_prior_active:
                continue
            med_share = np.median(prior_slice, axis=0)
            l1_dist[ord_pos[i]] = float(np.abs(m_shares[i] - med_share).sum())
            valid_prior[ord_pos[i]] = True

    support = _sigmoid_score(tx_cnt, min_tx_center, min_tx_scale)
    raw = _sigmoid_score(l1_dist, l1_center, l1_scale) * support
    return np.where(valid_prior, raw, 0.0)


def _score_s9_peer_coldstart(df: pd.DataFrame, scfg: dict[str, Any]) -> np.ndarray:
    c = scfg.get("s9_peer_coldstart", {})
    log_center = float(c.get("log_peer_ratio_center", 1.35))
    log_scale = float(c.get("log_peer_ratio_scale", 0.30))
    rej_center = float(c.get("reject_delta_center", 0.18))
    rej_scale = float(c.get("reject_delta_scale", 0.05))
    sil_center = float(c.get("silence_base_tx_center", 8.0))
    sil_scale = float(c.get("silence_base_tx_scale", 1.5))
    min_tx_center = float(c.get("min_tx_center", 5.5))
    min_tx_scale = float(c.get("min_tx_scale", 1.0))

    is_peer = df["baseline_source"].astype(str).to_numpy() == "peer"
    if not is_peer.any():
        return np.zeros(len(df), dtype=np.float64)

    peer_ratio = np.clip(df["peer_ratio_tx"].to_numpy(dtype=np.float64), 0.05, 20.0)
    has_act = df["has_activity"].to_numpy(dtype=bool)
    tx_cnt = df["tx_count"].to_numpy(dtype=np.float64)
    base_tx = df["base_tx_count"].to_numpy(dtype=np.float64)
    rej_delta = (
        df["reject_rate"].to_numpy(dtype=np.float64)
        - df["base_reject_rate"].to_numpy(dtype=np.float64)
    )

    dev_score = np.where(
        has_act,
        _sigmoid_score(np.abs(np.log(peer_ratio)), log_center, log_scale)
        * _sigmoid_score(tx_cnt, 3.0, 1.0),
        0.0,
    )
    rej_score = _sigmoid_score(rej_delta, rej_center, rej_scale) * _sigmoid_score(
        tx_cnt, min_tx_center, min_tx_scale
    )
    sil_score = np.where(~has_act, _sigmoid_score(base_tx, sil_center, sil_scale), 0.0)
    combined = np.maximum.reduce([dev_score, rej_score, sil_score])
    return np.where(is_peer, combined, 0.0)


def compute_signals(df: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    """Compute bounded ``[0, 1]`` signals S1-S7 & S9 plus max score and primary signal."""
    out = df.copy().reset_index(drop=True)
    if out.empty:
        for col in SIGNAL_COLS:
            out[col] = pd.Series(dtype=np.float64)
        out["max_signal_score"] = pd.Series(dtype=np.float64)
        out["primary_signal"] = pd.Series(dtype=str)
        return out

    scfg = cfg.get("signals", cfg) if isinstance(cfg, dict) else {}
    min_primary = float(scfg.get("min_primary_score", 0.30))
    peer_damp = float(scfg.get("peer_signal_damping", 0.75))
    is_peer = out["baseline_source"].astype(str).to_numpy() == "peer"
    tx_cnt = out["tx_count"].to_numpy(dtype=np.float64)

    raw_signals: dict[str, np.ndarray] = {
        "s1_drop": _score_s1_drop(out, scfg),
        "s2_surge": _score_s2_surge(out, scfg),
        "s3_reject": _score_rate_spike(
            out["reject_rate"].to_numpy(dtype=np.float64),
            out["base_reject_rate"].to_numpy(dtype=np.float64),
            out["z_reject_rate"].to_numpy(dtype=np.float64),
            tx_cnt,
            scfg.get("s3_reject", {}),
            default_delta=0.12,
        ),
        "s4_interruption": _score_s4_interruption(out, scfg),
        "s5_atypical": _score_s5_atypical(out, scfg),
        "s6_cancel": _score_rate_spike(
            out["cancel_rate"].to_numpy(dtype=np.float64),
            out["base_cancel_rate"].to_numpy(dtype=np.float64),
            out["z_cancel_rate"].to_numpy(dtype=np.float64),
            tx_cnt,
            scfg.get("s6_cancel", {}),
            default_delta=0.10,
        ),
        "s7_channel_shift": _score_s7_channel_shift(out, scfg),
        "s9_peer_coldstart": _score_s9_peer_coldstart(out, scfg),
    }

    for col in SIGNAL_COLS:
        arr = raw_signals[col]
        if col != "s9_peer_coldstart":
            arr = np.where(is_peer, arr * peer_damp, arr)
        out[col] = np.clip(np.nan_to_num(arr, nan=0.0, posinf=1.0, neginf=0.0), 0.0, 1.0)

    sig_matrix = out[list(SIGNAL_COLS)].to_numpy(dtype=np.float64)
    max_scores = sig_matrix.max(axis=1)
    best_indices = sig_matrix.argmax(axis=1)
    out["max_signal_score"] = np.clip(max_scores, 0.0, 1.0)
    out["primary_signal"] = [
        SIGNAL_COLS[int(idx)] if score >= min_primary else "none"
        for idx, score in zip(best_indices, max_scores, strict=True)
    ]
    return out
