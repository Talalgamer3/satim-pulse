"""Two-pass strictly past-only robust baselines with cold-start peer fallback (ADR-007)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

BASE_METRICS: tuple[str, ...] = (
    "tx_count",
    "amount_sum",
    "avg_ticket",
    "reject_rate",
    "cancel_rate",
    "unique_cards",
    "active_hours",
)

MAD_NORMAL_SCALE: float = 1.4826
WEEKDAY_FACTOR_MIN: float = 0.3
WEEKDAY_FACTOR_MAX: float = 3.0
PEER_SCALE_MIN: float = 0.1
PEER_SCALE_MAX: float = 10.0

_RATE_METRICS: frozenset[str] = frozenset({"reject_rate", "cancel_rate"})
_RATE_METRIC_MASK: np.ndarray = np.array([m in _RATE_METRICS for m in BASE_METRICS], dtype=bool)
_DEFAULT_SPREAD_FLOORS: dict[str, float] = {
    "tx_count": 3.0,
    "amount_sum": 500.0,
    "reject_rate": 0.02,
    "cancel_rate": 0.02,
    "avg_ticket": 50.0,
    "unique_cards": 3.0,
    "active_hours": 1.0,
}


def _extract_baseline_cfg(
    cfg: dict[str, Any],
) -> tuple[int, int, bool, float, np.ndarray]:
    bcfg = cfg.get("baseline", cfg) if isinstance(cfg, dict) else {}
    window_days = int(bcfg.get("window_days", 28))
    min_history_days = int(bcfg.get("min_history_days", 7))
    weekday_adjust = bool(bcfg.get("weekday_adjust", True))
    exclude_abs_z = float(bcfg.get("exclude_abs_z_above", 4.0))
    floor_cfg = dict(_DEFAULT_SPREAD_FLOORS)
    floor_cfg.update({k: float(v) for k, v in bcfg.get("spread_floor", {}).items()})
    floors = np.array([floor_cfg[m] for m in BASE_METRICS], dtype=np.float64)
    return window_days, min_history_days, weekday_adjust, exclude_abs_z, floors


def _trailing_merchant_pass(
    days: list[date],
    dows: np.ndarray,
    vals: np.ndarray,
    window_days: int,
    weekday_adjust: bool,
    exclude_mask: np.ndarray | None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    n_rows, n_metrics = vals.shape
    raw_level = np.full((n_rows, n_metrics), np.nan, dtype=np.float64)
    own_base = np.full((n_rows, n_metrics), np.nan, dtype=np.float64)
    own_spread = np.full((n_rows, n_metrics), np.nan, dtype=np.float64)
    hist_days = np.zeros(n_rows, dtype=np.int64)

    left = 0
    first_day = days[0]
    for i in range(n_rows):
        cur_day = days[i]
        hist_days[i] = max(0, (cur_day - first_day).days)
        if i == 0:
            continue

        min_day = cur_day - timedelta(days=window_days)
        while left < i and days[left] < min_day:
            left += 1

        win_idx = np.arange(left, i)
        if exclude_mask is not None:
            kept = win_idx[~exclude_mask[win_idx]]
            if kept.size > 0:
                win_idx = kept

        win_vals = vals[win_idx]
        med = np.median(win_vals, axis=0)
        mad = np.median(np.abs(win_vals - med), axis=0) * MAD_NORMAL_SCALE
        raw_level[i] = med
        own_spread[i] = mad

        if weekday_adjust:
            same_dow = win_vals[dows[win_idx] == dows[i]]
            if same_dow.shape[0] > 0:
                dow_med = np.median(same_dow, axis=0)
                raw_ratio = dow_med / np.maximum(med, 1e-9)
                factor = np.where(
                    med > 1e-9,
                    np.clip(raw_ratio, WEEKDAY_FACTOR_MIN, WEEKDAY_FACTOR_MAX),
                    1.0,
                )
                own_base[i] = med * factor
            else:
                own_base[i] = med
        else:
            own_base[i] = med

    return raw_level, own_base, own_spread, hist_days


def _run_two_pass_own_baselines(
    work: pd.DataFrame,
    vals: np.ndarray,
    window_days: int,
    weekday_adjust: bool,
    exclude_abs_z: float,
    floors: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    n_rows, n_metrics = vals.shape
    raw_level = np.full((n_rows, n_metrics), np.nan, dtype=np.float64)
    own_base = np.full((n_rows, n_metrics), np.nan, dtype=np.float64)
    own_spread = np.full((n_rows, n_metrics), np.nan, dtype=np.float64)
    hist_days = np.zeros(n_rows, dtype=np.int64)

    tx_idx = BASE_METRICS.index("tx_count")
    rej_idx = BASE_METRICS.index("reject_rate")

    for _, grp in work.groupby("merchant_id", sort=False):
        pos = grp.index.to_numpy()
        order = np.argsort(grp["day"].to_numpy(), kind="mergesort")
        ord_pos = pos[order]
        m_days: list[date] = [grp["day"].iloc[k] for k in order]
        m_dows = grp["dow"].to_numpy(dtype=np.int64)[order]
        m_vals = vals[ord_pos]

        _, b1, s1, _ = _trailing_merchant_pass(
            m_days, m_dows, m_vals, window_days, weekday_adjust, None
        )
        denom_tx = np.maximum(np.nan_to_num(s1[:, tx_idx], nan=floors[tx_idx]), floors[tx_idx])
        denom_rej = np.maximum(np.nan_to_num(s1[:, rej_idx], nan=floors[rej_idx]), floors[rej_idx])
        z1_tx = (m_vals[:, tx_idx] - b1[:, tx_idx]) / denom_tx
        z1_rej = (m_vals[:, rej_idx] - b1[:, rej_idx]) / denom_rej
        excl = np.isfinite(z1_tx) & (
            (np.abs(z1_tx) > exclude_abs_z) | (np.abs(z1_rej) > exclude_abs_z)
        )

        lvl2, b2, s2, hd2 = _trailing_merchant_pass(
            m_days, m_dows, m_vals, window_days, weekday_adjust, excl
        )
        raw_level[ord_pos] = lvl2
        own_base[ord_pos] = b2
        own_spread[ord_pos] = s2
        hist_days[ord_pos] = hd2

    return raw_level, own_base, own_spread, hist_days


def _scale_peer_to_merchant(
    peer_base: np.ndarray,
    peer_spread: np.ndarray,
    peer_level: np.ndarray,
    obs_level: np.ndarray,
    has_prior: bool,
    floors: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    if not has_prior or not np.isfinite(obs_level).all():
        return peer_base.copy(), np.maximum(peer_spread, floors)

    can_scale = (~_RATE_METRIC_MASK) & (obs_level > 0.0) & (peer_level > 1e-9)
    scale = np.where(
        can_scale,
        np.clip(obs_level / np.maximum(peer_level, 1e-9), PEER_SCALE_MIN, PEER_SCALE_MAX),
        1.0,
    )
    return peer_base * scale, np.maximum(peer_spread * scale, floors)


def _resolve_peer_fallbacks(
    work: pd.DataFrame,
    vals: np.ndarray,
    raw_level: np.ndarray,
    own_base: np.ndarray,
    own_spread: np.ndarray,
    hist_days: np.ndarray,
    min_history_days: int,
    floors: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    n_rows, n_metrics = vals.shape
    final_base = np.zeros((n_rows, n_metrics), dtype=np.float64)
    final_spread = np.broadcast_to(floors, (n_rows, n_metrics)).copy()
    is_own = hist_days >= min_history_days
    source = np.where(is_own, "own", "peer")

    final_base[is_own] = own_base[is_own]
    final_spread[is_own] = np.maximum(own_spread[is_own], floors)

    cats = work["_cat"].to_numpy(dtype=str)
    for _, grp in work.groupby("day", sort=False):
        day_idx = grp.index.to_numpy()
        cold_idx = day_idx[~is_own[day_idx]]
        if cold_idx.size == 0:
            continue

        own_day_idx = day_idx[is_own[day_idx]]
        prior_day_idx = day_idx[np.isfinite(own_base[day_idx, 0])]

        for r in cold_idx:
            r_cat = cats[r]
            if own_day_idx.size > 0:
                cat_peers = own_day_idx[cats[own_day_idx] == r_cat]
                ref_idx = cat_peers if cat_peers.size > 0 else own_day_idx
                p_base = np.median(own_base[ref_idx], axis=0)
                p_spread = np.median(own_spread[ref_idx], axis=0)
                p_level = np.median(raw_level[ref_idx], axis=0)
                final_base[r], final_spread[r] = _scale_peer_to_merchant(
                    p_base, p_spread, p_level, raw_level[r], hist_days[r] >= 1, floors
                )
            elif prior_day_idx.size > 0:
                cat_peers = prior_day_idx[cats[prior_day_idx] == r_cat]
                ref_idx = cat_peers if cat_peers.size > 0 else prior_day_idx
                p_base = np.median(own_base[ref_idx], axis=0)
                p_spread = np.median(own_spread[ref_idx], axis=0)
                p_level = np.median(raw_level[ref_idx], axis=0)
                final_base[r], final_spread[r] = _scale_peer_to_merchant(
                    p_base, p_spread, p_level, raw_level[r], hist_days[r] >= 1, floors
                )
            else:
                cat_peers = day_idx[cats[day_idx] == r_cat]
                ref_idx = cat_peers if cat_peers.size > 0 else day_idx
                day_vals = vals[ref_idx]
                med = np.median(day_vals, axis=0)
                mad = np.median(np.abs(day_vals - med), axis=0) * MAD_NORMAL_SCALE
                final_base[r] = med
                final_spread[r] = np.maximum(mad, floors)

    return final_base, final_spread, source


def compute_baselines(daily: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    """Compute strictly past-only robust baselines, z-scores, ratios, and peer/network ratios."""
    out = daily.copy().reset_index(drop=True)
    if out.empty:
        for m in BASE_METRICS:
            out[f"base_{m}"] = pd.Series(dtype=np.float64)
            out[f"spread_{m}"] = pd.Series(dtype=np.float64)
            out[f"z_{m}"] = pd.Series(dtype=np.float64)
            out[f"ratio_{m}"] = pd.Series(dtype=np.float64)
        out["history_days"] = pd.Series(dtype=np.int64)
        out["baseline_source"] = pd.Series(dtype=str)
        out["network_ratio_tx"] = pd.Series(dtype=np.float64)
        out["peer_ratio_tx"] = pd.Series(dtype=np.float64)
        return out

    out["day"] = pd.to_datetime(out["day"]).dt.date
    if "dow" not in out.columns:
        out["dow"] = pd.to_datetime(out["day"]).dt.dayofweek.astype(np.int64)

    work = pd.DataFrame(
        {
            "merchant_id": out["merchant_id"].astype(str),
            "day": out["day"],
            "dow": out["dow"].astype(np.int64),
            "_cat": (
                out["category"].fillna("_ALL_").astype(str)
                if "category" in out.columns
                else "_ALL_"
            ),
        }
    )

    window_days, min_hist_days, weekday_adjust, excl_z, floors = _extract_baseline_cfg(cfg)
    vals = np.column_stack([out[m].to_numpy(dtype=np.float64) for m in BASE_METRICS])

    raw_lvl, own_base, own_spread, hist_days = _run_two_pass_own_baselines(
        work, vals, window_days, weekday_adjust, excl_z, floors
    )
    final_base, final_spread, source = _resolve_peer_fallbacks(
        work, vals, raw_lvl, own_base, own_spread, hist_days, min_hist_days, floors
    )

    final_base = np.maximum(np.nan_to_num(final_base, nan=0.0, posinf=0.0, neginf=0.0), 0.0)
    final_spread = np.maximum(
        np.nan_to_num(final_spread, nan=0.0, posinf=0.0, neginf=0.0),
        floors,
    )

    for k, m in enumerate(BASE_METRICS):
        b_col = final_base[:, k]
        s_col = final_spread[:, k]
        eps_m = max(1e-4, 0.1 * float(floors[k]))
        out[f"base_{m}"] = b_col
        out[f"spread_{m}"] = s_col
        out[f"z_{m}"] = (vals[:, k] - b_col) / s_col
        out[f"ratio_{m}"] = vals[:, k] / np.maximum(b_col, eps_m)

    out["history_days"] = hist_days
    out["baseline_source"] = source

    work["ratio_tx"] = out["ratio_tx_count"].to_numpy(dtype=np.float64)
    net_med = work.groupby("day")["ratio_tx"].transform("median").to_numpy(dtype=np.float64)
    peer_med = (
        work.groupby(["day", "_cat"])["ratio_tx"].transform("median").to_numpy(dtype=np.float64)
    )
    ratio_tx = work["ratio_tx"].to_numpy(dtype=np.float64)
    net_ratio = np.where(net_med > 1e-6, ratio_tx / np.maximum(net_med, 1e-6), 1.0)
    peer_ratio = np.where(peer_med > 1e-6, ratio_tx / np.maximum(peer_med, 1e-6), net_ratio)

    out["network_ratio_tx"] = net_ratio
    out["peer_ratio_tx"] = peer_ratio
    return out
