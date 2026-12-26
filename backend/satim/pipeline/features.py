"""Merchant dimension, complete grid, and daily/hourly feature builders (FR-M1..M4, FR-A6)."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

MERCHANTS_COLUMNS: tuple[str, ...] = (
    "merchant_id",
    "category",
    "first_seen",
    "last_seen",
    "history_days_at_test_start",
    "is_new_in_test",
    "value_tier",
)

GRID_COLUMNS: tuple[str, ...] = ("merchant_id", "day", "split")

HOURLY_COLUMNS: tuple[str, ...] = (
    "merchant_id",
    "day",
    "hour",
    "tx_count",
    "rejected",
    "cancelled",
    "amount_sum",
)

DEFAULT_ACTIVE_WINDOW: tuple[int, int] = (8, 22)
MIN_PRIOR_DAYS_FOR_WINDOW: int = 7
PRIOR_WINDOW_DAYS: int = 28


def _majority_categories(tx: pd.DataFrame) -> dict[str, str]:
    if "category" not in tx.columns or tx.empty:
        return {}
    counts = (
        tx.groupby(["merchant_id", "category"], as_index=False)
        .size()
        .sort_values(["merchant_id", "size", "category"], ascending=[True, False, True])
    )
    first = counts.drop_duplicates(subset=["merchant_id"], keep="first")
    return dict(zip(first["merchant_id"], first["category"], strict=True))


def _approved_totals_by_merchant(tx: pd.DataFrame, merchant_ids: pd.Series) -> pd.Series:
    if "status_group" in tx.columns:
        approved = tx[tx["status_group"] == "approved"]
    elif "status" in tx.columns:
        approved = tx[tx["status"].isin(["approved", "Accepted"])]
    else:
        approved = tx

    if approved.empty or "amount" not in approved.columns:
        return pd.Series(0.0, index=merchant_ids.tolist(), dtype=float)

    sums = approved.groupby("merchant_id")["amount"].sum()
    return merchant_ids.map(sums).fillna(0.0).astype(float)


def _assign_value_tiers(totals: pd.Series) -> list[str]:
    if totals.empty:
        return []
    q33, q67 = np.quantile(totals.to_numpy(dtype=float), [1.0 / 3.0, 2.0 / 3.0])
    tiers: list[str] = []
    for val in totals.to_numpy(dtype=float):
        if val > 0.0 and val > q67:
            tiers.append("high")
        elif val > 0.0 and val > q33:
            tiers.append("medium")
        else:
            tiers.append("low")
    return tiers


def build_merchants(tx: pd.DataFrame, test_start: date) -> pd.DataFrame:
    """Build deterministic merchant profile table with cold-start flag and value tier."""
    if tx.empty:
        return pd.DataFrame({col: pd.Series(dtype=object) for col in MERCHANTS_COLUMNS})

    work = tx[["merchant_id", "day"]].copy()
    work["day"] = pd.to_datetime(work["day"]).dt.date
    bounds = (
        work.groupby("merchant_id", as_index=False)["day"]
        .agg(first_seen="min", last_seen="max")
        .sort_values("merchant_id", kind="mergesort")
        .reset_index(drop=True)
    )

    cat_map = _majority_categories(tx)
    bounds["category"] = bounds["merchant_id"].map(cat_map).fillna("other")
    bounds["history_days_at_test_start"] = np.array(
        [max(0, (test_start - fs).days) for fs in bounds["first_seen"]],
        dtype=np.int64,
    )
    bounds["is_new_in_test"] = np.array(
        [bool(fs >= test_start) for fs in bounds["first_seen"]],
        dtype=bool,
    )
    totals = _approved_totals_by_merchant(tx, bounds["merchant_id"])
    bounds["value_tier"] = _assign_value_tiers(totals)
    return bounds[list(MERCHANTS_COLUMNS)].copy()


def _extract_template_pairs(template: pd.DataFrame) -> pd.DataFrame:
    if template.empty:
        return pd.DataFrame({"merchant_id": pd.Series(dtype=str), "day": pd.Series(dtype=object)})
    date_col = "day" if "day" in template.columns else "date"
    return pd.DataFrame(
        {
            "merchant_id": template["merchant_id"].astype(str).str.strip(),
            "day": pd.to_datetime(template[date_col].astype(str).str.strip()).dt.date,
        }
    )


def build_grid(
    tx: pd.DataFrame,
    merchants: pd.DataFrame,
    template: pd.DataFrame,
    end_day: date,
    test_start: date | None = None,
) -> pd.DataFrame:
    """Build complete ``(merchant_id, day, split)`` grid unioned with ``template``."""
    del tx  # signature kept symmetrical with pipeline stage callers
    tpl_pairs = _extract_template_pairs(template)
    resolved_test_start = (
        test_start
        if test_start is not None
        else (tpl_pairs["day"].min() if not tpl_pairs.empty else end_day + timedelta(days=1))
    )

    span_rows: list[tuple[str, date]] = []
    if not merchants.empty:
        for mid, fs_raw in zip(merchants["merchant_id"], merchants["first_seen"], strict=True):
            fs = fs_raw if isinstance(fs_raw, date) else pd.to_datetime(fs_raw).date()
            n_days = (end_day - fs).days + 1
            for offset in range(max(0, n_days)):
                span_rows.append((str(mid), fs + timedelta(days=offset)))

    span_df = (
        pd.DataFrame(span_rows, columns=["merchant_id", "day"])
        if span_rows
        else pd.DataFrame({"merchant_id": pd.Series(dtype=str), "day": pd.Series(dtype=object)})
    )
    combined = pd.concat([span_df, tpl_pairs], ignore_index=True)
    if combined.empty:
        return pd.DataFrame({col: pd.Series(dtype=object) for col in GRID_COLUMNS})

    combined = (
        combined.drop_duplicates(subset=["merchant_id", "day"], keep="first")
        .sort_values(["merchant_id", "day"], kind="mergesort")
        .reset_index(drop=True)
    )
    combined["split"] = np.where(combined["day"] < resolved_test_start, "train", "test")
    return combined[list(GRID_COLUMNS)].copy()


def build_hourly(tx: pd.DataFrame) -> pd.DataFrame:
    """Build ``(merchant_id, day, hour)`` rollups with approved ``amount_sum``."""
    if tx.empty:
        return pd.DataFrame(
            {
                "merchant_id": pd.Series(dtype=str),
                "day": pd.Series(dtype=object),
                "hour": pd.Series(dtype=np.int8),
                "tx_count": pd.Series(dtype=np.int64),
                "rejected": pd.Series(dtype=np.int64),
                "cancelled": pd.Series(dtype=np.int64),
                "amount_sum": pd.Series(dtype=np.float64),
            }
        )

    st_grp = tx["status_group"].astype(str)
    work = pd.DataFrame(
        {
            "merchant_id": tx["merchant_id"].astype(str),
            "day": pd.to_datetime(tx["day"]).dt.date,
            "hour": tx["hour"].astype(np.int8),
            "_rej": (st_grp == "rejected").astype(np.int64),
            "_can": (st_grp == "cancelled").astype(np.int64),
            "_app_amt": np.where(st_grp == "approved", tx["amount"].astype(np.float64), 0.0),
        }
    )
    hourly = (
        work.groupby(["merchant_id", "day", "hour"], as_index=False)
        .agg(
            tx_count=("hour", "count"),
            rejected=("_rej", "sum"),
            cancelled=("_can", "sum"),
            amount_sum=("_app_amt", "sum"),
        )
        .sort_values(["merchant_id", "day", "hour"], kind="mergesort")
        .reset_index(drop=True)
    )
    hourly["hour"] = hourly["hour"].astype(np.int8)
    hourly["tx_count"] = hourly["tx_count"].astype(np.int64)
    hourly["rejected"] = hourly["rejected"].astype(np.int64)
    hourly["cancelled"] = hourly["cancelled"].astype(np.int64)
    hourly["amount_sum"] = hourly["amount_sum"].astype(np.float64)
    return hourly[list(HOURLY_COLUMNS)]


def _aggregate_daily_tx(tx: pd.DataFrame) -> pd.DataFrame:
    if tx.empty:
        return pd.DataFrame(
            columns=[
                "merchant_id",
                "day",
                "tx_count",
                "approved_count",
                "rejected_count",
                "cancelled_count",
                "amount_sum",
                "unique_cards",
            ]
        )

    st_grp = tx["status_group"].astype(str)
    card_col = "card_ref" if "card_ref" in tx.columns else "masked_pan"
    work = pd.DataFrame(
        {
            "merchant_id": tx["merchant_id"].astype(str),
            "day": pd.to_datetime(tx["day"]).dt.date,
            "card_id": tx[card_col].astype(str) if card_col in tx.columns else "",
            "_app": (st_grp == "approved").astype(np.int64),
            "_rej": (st_grp == "rejected").astype(np.int64),
            "_can": (st_grp == "cancelled").astype(np.int64),
            "_app_amt": np.where(st_grp == "approved", tx["amount"].astype(np.float64), 0.0),
        }
    )
    return work.groupby(["merchant_id", "day"], as_index=False).agg(
        tx_count=("_app", "count"),
        approved_count=("_app", "sum"),
        rejected_count=("_rej", "sum"),
        cancelled_count=("_can", "sum"),
        amount_sum=("_app_amt", "sum"),
        unique_cards=("card_id", "nunique"),
    )


def _longest_zero_run(counts_slice: np.ndarray) -> int:
    if counts_slice.size == 0:
        return 0
    is_zero = counts_slice == 0
    if not is_zero.any():
        return 0
    padded = np.concatenate(([False], is_zero, [False]))
    edges = np.flatnonzero(padded[1:] != padded[:-1])
    return int((edges[1::2] - edges[0::2]).max())


def _compute_max_gap_hours(grid: pd.DataFrame, hourly: pd.DataFrame) -> np.ndarray:
    if grid.empty:
        return np.zeros(0, dtype=np.int64)

    if hourly.empty:
        hist_matrix = np.zeros((len(grid), 24), dtype=np.int64)
    else:
        hr_work = hourly[["merchant_id", "day", "hour", "tx_count"]].copy()
        hr_work["day"] = pd.to_datetime(hr_work["day"]).dt.date
        piv = hr_work.pivot_table(
            index=["merchant_id", "day"],
            columns="hour",
            values="tx_count",
            aggfunc="sum",
            fill_value=0,
        ).reindex(columns=range(24), fill_value=0)
        idx = pd.MultiIndex.from_arrays([grid["merchant_id"], grid["day"]])
        hist_matrix = piv.reindex(idx, fill_value=0).to_numpy(dtype=np.int64)

    gaps = np.zeros(len(grid), dtype=np.int64)
    for _, grp in grid.groupby("merchant_id", sort=False):
        pos = grp.index.to_numpy()
        order = np.argsort(grp["day"].to_numpy(), kind="mergesort")
        ord_pos = pos[order]
        m_days: list[date] = [grp["day"].iloc[k] for k in order]
        m_hist = hist_matrix[ord_pos]
        prefix = np.vstack([np.zeros((1, 24), dtype=np.int64), np.cumsum(m_hist, axis=0)])

        left = 0
        first_day = m_days[0]
        for i, cur_day in enumerate(m_days):
            min_prior_day = cur_day - timedelta(days=PRIOR_WINDOW_DAYS)
            while left < i and m_days[left] < min_prior_day:
                left += 1
            prior_hist = prefix[i] - prefix[left]
            total_prior_tx = int(prior_hist.sum())
            if (cur_day - first_day).days < MIN_PRIOR_DAYS_FOR_WINDOW or total_prior_tx == 0:
                w_lo, w_hi = DEFAULT_ACTIVE_WINDOW
            else:
                cum = np.cumsum(prior_hist)
                w_lo = int(np.searchsorted(cum, 0.05 * (total_prior_tx - 1), side="right"))
                w_hi = int(np.searchsorted(cum, 0.95 * (total_prior_tx - 1), side="right"))
            gaps[ord_pos[i]] = _longest_zero_run(m_hist[i, w_lo : w_hi + 1])
    return gaps


def _attach_channel_shares(
    daily: pd.DataFrame,
    tx: pd.DataFrame,
    channel_list: list[str],
) -> pd.DataFrame:
    if not channel_list:
        return daily

    if tx.empty or "channel" not in tx.columns:
        for ch in channel_list:
            daily[f"share_{ch}"] = 0.0
        return daily

    ch_work = pd.DataFrame(
        {
            "merchant_id": tx["merchant_id"].astype(str),
            "day": pd.to_datetime(tx["day"]).dt.date,
            "channel": tx["channel"].astype(str),
        }
    )
    counts = (
        ch_work.groupby(["merchant_id", "day", "channel"])
        .size()
        .unstack(fill_value=0)
        .reindex(columns=channel_list, fill_value=0)
    )
    idx = pd.MultiIndex.from_arrays([daily["merchant_id"], daily["day"]])
    aligned = counts.reindex(idx, fill_value=0).to_numpy(dtype=np.float64)
    denom = np.maximum(daily["tx_count"].to_numpy(dtype=np.float64), 1.0)[:, None]
    active_mask = (daily["tx_count"].to_numpy() > 0)[:, None]
    shares = np.where(active_mask, aligned / denom, 0.0)
    for j, ch in enumerate(channel_list):
        daily[f"share_{ch}"] = shares[:, j]
    return daily


def build_daily_features(
    tx: pd.DataFrame,
    grid: pd.DataFrame,
    hourly: pd.DataFrame,
    channels: list[str] | None = None,
) -> pd.DataFrame:
    """Build complete daily feature table on ``grid`` with past-only ``max_gap_hours``."""
    base = grid.copy().reset_index(drop=True)
    if not base.empty:
        base["day"] = pd.to_datetime(base["day"]).dt.date

    channel_list = (
        list(dict.fromkeys(str(ch) for ch in channels))
        if channels is not None
        else (
            sorted(tx["channel"].dropna().astype(str).unique().tolist())
            if not tx.empty and "channel" in tx.columns
            else []
        )
    )

    tx_agg = _aggregate_daily_tx(tx)
    daily = base.merge(tx_agg, on=["merchant_id", "day"], how="left")
    for int_col in (
        "tx_count",
        "approved_count",
        "rejected_count",
        "cancelled_count",
        "unique_cards",
    ):
        daily[int_col] = daily[int_col].fillna(0).astype(np.int64)
    daily["amount_sum"] = daily["amount_sum"].fillna(0.0).astype(np.float64)

    tx_cnt = daily["tx_count"].to_numpy(dtype=np.float64)
    app_cnt = daily["approved_count"].to_numpy(dtype=np.float64)
    amt_sum = daily["amount_sum"].to_numpy(dtype=np.float64)
    rej_cnt = daily["rejected_count"].to_numpy(dtype=np.float64)
    can_cnt = daily["cancelled_count"].to_numpy(dtype=np.float64)

    daily["avg_ticket"] = np.where(app_cnt > 0, amt_sum / np.maximum(app_cnt, 1.0), 0.0)
    daily["reject_rate"] = np.where(tx_cnt > 0, rej_cnt / np.maximum(tx_cnt, 1.0), 0.0)
    daily["cancel_rate"] = np.where(tx_cnt > 0, can_cnt / np.maximum(tx_cnt, 1.0), 0.0)
    daily = daily.drop(columns=["rejected_count", "cancelled_count"])

    if not hourly.empty:
        hr_pos = hourly[hourly["tx_count"] > 0].copy()
        hr_pos["day"] = pd.to_datetime(hr_pos["day"]).dt.date
        hr_agg = hr_pos.groupby(["merchant_id", "day"], as_index=False)["hour"].agg(
            active_hours="nunique",
            first_hour="min",
            last_hour="max",
        )
        daily = daily.merge(hr_agg, on=["merchant_id", "day"], how="left")
    else:
        daily["active_hours"] = 0
        daily["first_hour"] = -1
        daily["last_hour"] = -1

    daily["active_hours"] = daily["active_hours"].fillna(0).astype(np.int64)
    daily["first_hour"] = daily["first_hour"].fillna(-1).astype(np.int64)
    daily["last_hour"] = daily["last_hour"].fillna(-1).astype(np.int64)
    daily["has_activity"] = (daily["tx_count"] > 0).astype(bool)
    daily["max_gap_hours"] = _compute_max_gap_hours(base, hourly)
    daily = _attach_channel_shares(daily, tx, channel_list)
    return daily
