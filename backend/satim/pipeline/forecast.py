"""7-day merchant activity forecasting with Algerian calendar and prediction bands (E1 / FR-F1)."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from satim.pipeline.calendar import ALGERIAN_WEEKEND_DOW, load_holidays

FORECAST_COLUMNS: tuple[str, ...] = (
    "merchant_id",
    "date",
    "day_of_week",
    "is_weekend",
    "is_holiday",
    "expected_tx_count",
    "tx_lower",
    "tx_upper",
    "expected_amount_sum",
    "amount_lower",
    "amount_upper",
    "forecast_source",
)

MIN_OWN_HISTORY_DAYS: int = 14
BAND_MULTIPLIER: float = 1.5
MAD_TO_SIGMA: float = 1.4826
IQR_TO_SIGMA: float = 0.7413
TX_SPREAD_FLOOR: float = 1.0
AMOUNT_SPREAD_FLOOR: float = 250.0


def _empty_forecast_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "merchant_id": pd.Series(dtype=str),
            "date": pd.Series(dtype=str),
            "day_of_week": pd.Series(dtype=np.int64),
            "is_weekend": pd.Series(dtype=bool),
            "is_holiday": pd.Series(dtype=bool),
            "expected_tx_count": pd.Series(dtype=np.float64),
            "tx_lower": pd.Series(dtype=np.float64),
            "tx_upper": pd.Series(dtype=np.float64),
            "expected_amount_sum": pd.Series(dtype=np.float64),
            "amount_lower": pd.Series(dtype=np.float64),
            "amount_upper": pd.Series(dtype=np.float64),
            "forecast_source": pd.Series(dtype=str),
        },
        columns=list(FORECAST_COLUMNS),
    )


def _robust_center_spread(values: np.ndarray, floor: float) -> tuple[float, float]:
    clean = values[np.isfinite(values)]
    if clean.size == 0:
        return 0.0, floor
    med = float(np.median(clean))
    mad = float(np.median(np.abs(clean - med))) * MAD_TO_SIGMA
    if mad > 0.0:
        spread = mad
    else:
        q75, q25 = np.quantile(clean, [0.75, 0.25])
        spread = float(q75 - q25) * IQR_TO_SIGMA
    eff_floor = max(floor, 0.15 * max(med, 0.0)) if med > 0.0 else 0.0
    return max(med, 0.0), max(spread, eff_floor)


def _parse_holiday_items(raw_items: Any) -> set[date]:
    found: set[date] = set()
    if isinstance(raw_items, pd.DataFrame):
        if "day" in raw_items.columns and not raw_items.empty:
            found.update(pd.to_datetime(raw_items["day"]).dt.date.tolist())
        elif "date" in raw_items.columns and not raw_items.empty:
            found.update(pd.to_datetime(raw_items["date"]).dt.date.tolist())
        return found
    if isinstance(raw_items, dict):
        raw_items = list(raw_items.keys())
    if isinstance(raw_items, list | tuple | set):
        for item in raw_items:
            if isinstance(item, date):
                found.add(item)
            elif isinstance(item, dict) and ("date" in item or "day" in item):
                val = item.get("date", item.get("day"))
                found.add(pd.to_datetime(str(val)).date())
            elif item:
                found.add(pd.to_datetime(str(item)).date())
    return found


def _resolve_holidays(calendar_cfg: dict[str, Any] | None) -> set[date]:
    if not calendar_cfg:
        return set()
    holidays: set[date] = set()
    if "holidays" in calendar_cfg:
        holidays.update(_parse_holiday_items(calendar_cfg["holidays"]))
    if "holidays_path" in calendar_cfg and calendar_cfg["holidays_path"]:
        path = Path(calendar_cfg["holidays_path"])
        if path.is_file():
            if path.suffix.lower() == ".csv":
                holidays.update(_parse_holiday_items(load_holidays(path)))
            else:
                data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
                if isinstance(data, dict):
                    holidays.update(_parse_holiday_items(data.get("holidays", [])))
    return holidays


def _compute_profile_stats(frame: pd.DataFrame) -> dict[str, Any]:
    tx_vals = frame["tx_count"].to_numpy(dtype=np.float64)
    amt_vals = frame["amount_sum"].to_numpy(dtype=np.float64)
    overall_tx = _robust_center_spread(tx_vals, TX_SPREAD_FLOOR)
    overall_amt = _robust_center_spread(amt_vals, AMOUNT_SPREAD_FLOOR)

    by_dow: dict[int, tuple[tuple[float, float], tuple[float, float], int]] = {}
    for dow, grp in frame.groupby("_dow", sort=True):
        d_int = int(dow)
        d_tx = _robust_center_spread(grp["tx_count"].to_numpy(dtype=np.float64), TX_SPREAD_FLOOR)
        d_amt = _robust_center_spread(
            grp["amount_sum"].to_numpy(dtype=np.float64), AMOUNT_SPREAD_FLOOR
        )
        by_dow[d_int] = (d_tx, d_amt, len(grp))

    return {
        "n": len(frame),
        "overall_tx": overall_tx,
        "overall_amt": overall_amt,
        "by_dow": by_dow,
    }


def _profile_for_dow(
    profile: dict[str, Any],
    dow: int,
) -> tuple[tuple[float, float], tuple[float, float]]:
    overall_tx: tuple[float, float] = profile["overall_tx"]
    overall_amt: tuple[float, float] = profile["overall_amt"]
    dow_entry = profile["by_dow"].get(dow)
    if dow_entry is None:
        return overall_tx, overall_amt
    d_tx, d_amt, n_dow = dow_entry
    if n_dow >= 3:
        return d_tx, d_amt
    if n_dow == 2:
        tx_blend = (
            0.6 * d_tx[0] + 0.4 * overall_tx[0],
            max(d_tx[1], overall_tx[1]),
        )
        amt_blend = (
            0.6 * d_amt[0] + 0.4 * overall_amt[0],
            max(d_amt[1], overall_amt[1]),
        )
        return tx_blend, amt_blend
    return overall_tx, overall_amt


def _forecast_band(expected: float, spread: float, floor: float) -> tuple[float, float, float]:
    exp_val = max(0.0, float(expected))
    if exp_val <= 0.0:
        return 0.0, 0.0, 0.0
    eff_spread = max(float(spread), 0.15 * exp_val, floor)
    lo = max(0.0, exp_val - BAND_MULTIPLIER * eff_spread)
    hi = exp_val + BAND_MULTIPLIER * eff_spread
    exp_r = round(exp_val, 2)
    lo_r = round(min(lo, exp_r), 2)
    hi_r = round(max(hi, exp_r), 2)
    if hi_r <= lo_r:
        hi_r = round(exp_r + max(floor, 0.1), 2)
    return exp_r, lo_r, hi_r


def _resolve_merchant_categories(
    daily: pd.DataFrame,
    merchants_df: pd.DataFrame,
) -> list[tuple[str, str]]:
    cat_map: dict[str, str] = {}
    if not daily.empty and "category" in daily.columns:
        for mid, cat in zip(
            daily["merchant_id"].astype(str),
            daily["category"].fillna("other").astype(str),
            strict=True,
        ):
            cat_map.setdefault(mid, cat)
    if not merchants_df.empty and "merchant_id" in merchants_df.columns:
        cats = (
            merchants_df["category"].fillna("other").astype(str)
            if "category" in merchants_df.columns
            else pd.Series("other", index=merchants_df.index)
        )
        for mid, cat in zip(merchants_df["merchant_id"].astype(str).str.strip(), cats, strict=True):
            cat_map[mid] = cat
    return sorted(cat_map.items(), key=lambda item: item[0])


def build_merchant_forecasts(
    daily_df: pd.DataFrame,
    merchants_df: pd.DataFrame,
    horizon_days: int = 7,
    calendar_cfg: dict[str, Any] | None = None,
) -> pd.DataFrame:
    """Build deterministic H-day merchant forecasts with non-negative prediction bands."""
    if daily_df.empty or horizon_days <= 0:
        return _empty_forecast_frame()

    date_col = "day" if "day" in daily_df.columns else "date"
    if date_col not in daily_df.columns:
        raise ValueError("daily_df must contain a 'day' or 'date' column")

    work = daily_df.copy()
    work["merchant_id"] = work["merchant_id"].astype(str).str.strip()
    work["_day"] = pd.to_datetime(work[date_col]).dt.date
    work["_dow"] = pd.to_datetime(work[date_col]).dt.dayofweek.astype(np.int64)
    work["tx_count"] = pd.to_numeric(work["tx_count"], errors="coerce").fillna(0.0)
    work["amount_sum"] = pd.to_numeric(work["amount_sum"], errors="coerce").fillna(0.0)

    merchant_pairs = _resolve_merchant_categories(work, merchants_df)
    if not merchant_pairs:
        return _empty_forecast_frame()

    cat_lookup = dict(merchant_pairs)
    if "category" not in work.columns:
        work["category"] = work["merchant_id"].map(cat_lookup).fillna("other")
    else:
        work["category"] = work["category"].fillna(work["merchant_id"].map(cat_lookup)).fillna(
            "other"
        )

    max_day: date = max(work["_day"].tolist())
    if "pred_anomaly" in work.columns:
        anom = pd.to_numeric(work["pred_anomaly"], errors="coerce").fillna(0).astype(int)
        normal = work.loc[anom == 0].copy()
        if normal.empty:
            normal = work
    else:
        normal = work

    global_profile = _compute_profile_stats(normal)
    category_profiles = {
        str(cat): _compute_profile_stats(grp)
        for cat, grp in normal.groupby("category", sort=True)
    }
    merchant_profiles = {
        str(mid): _compute_profile_stats(grp)
        for mid, grp in normal.groupby("merchant_id", sort=True)
    }

    holidays = _resolve_holidays(calendar_cfg)
    hol_factor = float((calendar_cfg or {}).get("holiday_factor", 0.70))
    forecast_days = [max_day + timedelta(days=step) for step in range(1, horizon_days + 1)]

    rows: list[dict[str, Any]] = []
    for mid, cat in merchant_pairs:
        m_prof = merchant_profiles.get(mid)
        n_normal = int(m_prof["n"]) if m_prof is not None else 0
        peer_prof = category_profiles.get(cat, global_profile)
        use_own = m_prof is not None and n_normal >= MIN_OWN_HISTORY_DAYS
        source = "own_history" if use_own else "peer_blend"
        alpha = min(max(n_normal / float(MIN_OWN_HISTORY_DAYS), 0.0), 1.0)

        for fc_day in forecast_days:
            dow = int(fc_day.weekday())
            is_wknd = dow in ALGERIAN_WEEKEND_DOW
            is_hol = fc_day in holidays

            if use_own and m_prof is not None:
                (exp_tx, spr_tx), (exp_amt, spr_amt) = _profile_for_dow(m_prof, dow)
            else:
                (p_tx, p_spr_tx), (p_amt, p_spr_amt) = _profile_for_dow(peer_prof, dow)
                if m_prof is not None and n_normal > 0:
                    (m_tx, m_spr_tx), (m_amt, m_spr_amt) = _profile_for_dow(m_prof, dow)
                    exp_tx = alpha * m_tx + (1.0 - alpha) * p_tx
                    spr_tx = max(alpha * m_spr_tx + (1.0 - alpha) * p_spr_tx, 0.5 * p_spr_tx)
                    exp_amt = alpha * m_amt + (1.0 - alpha) * p_amt
                    spr_amt = max(alpha * m_spr_amt + (1.0 - alpha) * p_spr_amt, 0.5 * p_spr_amt)
                else:
                    exp_tx, spr_tx = p_tx, p_spr_tx
                    exp_amt, spr_amt = p_amt, p_spr_amt

            if is_hol:
                exp_tx *= hol_factor
                exp_amt *= hol_factor

            tx_exp, tx_lo, tx_hi = _forecast_band(exp_tx, spr_tx, TX_SPREAD_FLOOR)
            amt_exp, amt_lo, amt_hi = _forecast_band(exp_amt, spr_amt, AMOUNT_SPREAD_FLOOR)
            rows.append(
                {
                    "merchant_id": mid,
                    "date": fc_day.isoformat(),
                    "day_of_week": dow,
                    "is_weekend": is_wknd,
                    "is_holiday": is_hol,
                    "expected_tx_count": tx_exp,
                    "tx_lower": tx_lo,
                    "tx_upper": tx_hi,
                    "expected_amount_sum": amt_exp,
                    "amount_lower": amt_lo,
                    "amount_upper": amt_hi,
                    "forecast_source": source,
                }
            )

    out = pd.DataFrame(rows, columns=list(FORECAST_COLUMNS))
    out["day_of_week"] = out["day_of_week"].astype(np.int64)
    out["is_weekend"] = out["is_weekend"].astype(bool)
    out["is_holiday"] = out["is_holiday"].astype(bool)
    return out.sort_values(["merchant_id", "date"], kind="mergesort").reset_index(drop=True)
