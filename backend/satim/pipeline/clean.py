"""Deterministic transaction cleaning and data-quality issue tracking (FR-D2, FR-D6)."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

import numpy as np
import pandas as pd

ISSUE_COLUMNS: tuple[str, ...] = (
    "source_file",
    "source_row",
    "issue_type",
    "action",
    "detail",
)

CLEAN_COLUMNS: tuple[str, ...] = (
    "tx_id",
    "merchant_id",
    "masked_pan",
    "ts",
    "day",
    "hour",
    "amount",
    "channel",
    "status",
    "status_group",
    "category",
    "split",
    "source_row",
)

_KEY_ALIASES: dict[str, str] = {
    "transaction_date": "ts",
    "payment_channel": "channel",
    "transaction_status": "status",
    "merchant_category": "category",
}


def _make_issues_rows(
    frame: pd.DataFrame,
    mask: pd.Series,
    issue_type: str,
    action: str,
    detail: str,
) -> list[dict[str, object]]:
    if not mask.any():
        return []
    sub = frame.loc[mask, ["source_file", "source_row"]]
    return [
        {
            "source_file": str(sf),
            "source_row": int(sr),
            "issue_type": issue_type,
            "action": action,
            "detail": detail,
        }
        for sf, sr in zip(sub["source_file"], sub["source_row"], strict=True)
    ]


def _parse_timestamps(raw_dates: pd.Series, formats: list[str]) -> pd.Series:
    stripped = raw_dates.astype(str).str.strip()
    parsed = pd.Series(pd.NaT, index=stripped.index, dtype="datetime64[ns]")
    for fmt in formats:
        remaining = parsed.isna() & (stripped != "")
        if not remaining.any():
            break
        parsed.loc[remaining] = pd.to_datetime(
            stripped.loc[remaining], format=fmt, errors="coerce"
        )
    return parsed


def _filter_dates_and_window(
    work: pd.DataFrame,
    split: Literal["train", "test"],
    rules: dict[str, Any],
    issue_log: list[dict[str, object]],
) -> pd.DataFrame:
    work["ts"] = _parse_timestamps(work["transaction_date"], list(rules["date_formats"]))
    bad_ts = work["ts"].isna()
    issue_log.extend(
        _make_issues_rows(
            work, bad_ts, "unparseable_date", "dropped", "unparseable transaction_date"
        )
    )
    work = work.loc[~bad_ts].copy()
    if work.empty:
        work["day"] = pd.Series(dtype=object)
        work["hour"] = pd.Series(dtype=np.int8)
        return work

    work["day"] = work["ts"].dt.date
    work["hour"] = work["ts"].dt.hour.astype(np.int8)

    win_lo_str, win_hi_str = rules["windows"][split]
    win_lo, win_hi = date.fromisoformat(str(win_lo_str)), date.fromisoformat(str(win_hi_str))
    out_win = (work["day"] < win_lo) | (work["day"] > win_hi)
    issue_log.extend(
        _make_issues_rows(
            work,
            out_win,
            "out_of_window",
            "dropped",
            f"date outside {split} window [{win_lo}, {win_hi}]",
        )
    )
    return work.loc[~out_win].copy()


def _filter_required_and_amount(
    work: pd.DataFrame,
    rules: dict[str, Any],
    issue_log: list[dict[str, object]],
) -> pd.DataFrame:
    work["merchant_id"] = work["merchant_id"].astype(str).str.strip()
    work["masked_pan"] = work["masked_pan"].astype(str).str.strip()

    no_merchant = work["merchant_id"] == ""
    issue_log.extend(
        _make_issues_rows(work, no_merchant, "missing_merchant", "dropped", "empty merchant_id")
    )
    work = work.loc[~no_merchant].copy()

    raw_amt = work["amount"].astype(str).str.strip()
    num_amt = pd.to_numeric(raw_amt, errors="coerce")
    bad_amt = num_amt.isna()
    issue_log.extend(
        _make_issues_rows(
            work, bad_amt, "missing_amount", "dropped", "missing or non-numeric amount"
        )
    )
    work = work.loc[~bad_amt].copy()
    work["amount"] = num_amt.loc[~bad_amt].astype(np.float64)

    non_pos = work["amount"] <= 0.0
    policy = str(rules.get("non_positive_amount", "drop")).lower()
    if policy == "drop":
        issue_log.extend(
            _make_issues_rows(work, non_pos, "non_positive_amount", "dropped", "amount <= 0")
        )
        return work.loc[~non_pos].copy()

    issue_log.extend(
        _make_issues_rows(work, non_pos, "non_positive_amount", "flagged", "amount <= 0 retained")
    )
    return work


def _normalise_status_and_channel(
    work: pd.DataFrame,
    rules: dict[str, Any],
    issue_log: list[dict[str, object]],
) -> pd.DataFrame:
    status_map: dict[str, str] = {str(k).lower(): str(v) for k, v in rules["status_map"].items()}
    group_map: dict[str, str] = {str(k): str(v) for k, v in rules["status_group"].items()}
    channel_map: dict[str, str] = {str(k).lower(): str(v) for k, v in rules["channel_map"].items()}

    st_norm = work["transaction_status"].astype(str).str.strip().str.lower()
    mapped_st = st_norm.map(status_map)
    unk_st = mapped_st.isna()
    issue_log.extend(
        _make_issues_rows(work, unk_st, "unknown_status", "flagged", "unmapped status -> other")
    )
    work["status"] = mapped_st.fillna("other")
    work["status_group"] = work["status"].map(group_map).fillna("other")

    ch_norm = work["payment_channel"].astype(str).str.strip().str.lower()
    mapped_ch = ch_norm.map(channel_map)
    unk_ch = mapped_ch.isna()
    issue_log.extend(
        _make_issues_rows(
            work, unk_ch, "unknown_channel", "flagged", "missing or unmapped channel -> other"
        )
    )
    work["channel"] = mapped_ch.fillna("other")
    return work


def _majority_category_by_merchant(work: pd.DataFrame) -> dict[str, str]:
    known = work.loc[work["_mapped_cat"].notna(), ["merchant_id", "_mapped_cat"]]
    if known.empty:
        return {}
    counts = (
        known.groupby(["merchant_id", "_mapped_cat"], as_index=False)
        .size()
        .sort_values(["merchant_id", "size", "_mapped_cat"], ascending=[True, False, True])
    )
    first = counts.drop_duplicates(subset=["merchant_id"], keep="first")
    return dict(zip(first["merchant_id"], first["_mapped_cat"], strict=True))


def _resolve_categories(
    work: pd.DataFrame,
    rules: dict[str, Any],
    issue_log: list[dict[str, object]],
) -> pd.DataFrame:
    cat_map: dict[str, str] = {str(k).lower(): str(v) for k, v in rules["category_map"].items()}
    raw_norm = work["merchant_category"].astype(str).str.strip().str.lower()
    work["_mapped_cat"] = raw_norm.map(cat_map)

    if str(rules.get("category_conflict", "majority")).lower() == "majority":
        maj_map = _majority_category_by_merchant(work)
        maj_series = work["merchant_id"].map(maj_map)
        needs_fix = maj_series.notna() & (work["_mapped_cat"] != maj_series)
        issue_log.extend(
            _make_issues_rows(
                work,
                needs_fix,
                "category_conflict",
                "fixed",
                "resolved blank or conflicting category to merchant majority",
            )
        )
        resolved = maj_series.where(maj_series.notna(), work["_mapped_cat"])
    else:
        resolved = work["_mapped_cat"]

    still_unknown = resolved.isna()
    issue_log.extend(
        _make_issues_rows(
            work, still_unknown, "category_conflict", "flagged", "unknown category -> other"
        )
    )
    work["category"] = resolved.fillna("other")
    return work.drop(columns=["_mapped_cat"])


def _drop_exact_duplicates(
    work: pd.DataFrame,
    rules: dict[str, Any],
    issue_log: list[dict[str, object]],
) -> pd.DataFrame:
    dup_cols = [_KEY_ALIASES.get(str(k), str(k)) for k in rules["duplicate_keys"]]
    is_dup = work.duplicated(subset=dup_cols, keep="first")
    issue_log.extend(
        _make_issues_rows(
            work, is_dup, "exact_duplicate", "dropped", "duplicate on duplicate_keys"
        )
    )
    return work.loc[~is_dup].copy()


def _finalize_clean_and_issues(
    work: pd.DataFrame,
    split: Literal["train", "test"],
    issue_log: list[dict[str, object]],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    work["split"] = split
    if work.empty:
        empty_clean = pd.DataFrame({col: pd.Series(dtype=object) for col in CLEAN_COLUMNS})
        empty_clean["tx_id"] = empty_clean["tx_id"].astype(np.int64)
        empty_clean["ts"] = pd.to_datetime(empty_clean["ts"])
        empty_clean["hour"] = empty_clean["hour"].astype(np.int8)
        empty_clean["amount"] = empty_clean["amount"].astype(np.float64)
        empty_clean["source_row"] = empty_clean["source_row"].astype(np.int64)
        clean_out = empty_clean[list(CLEAN_COLUMNS)]
    else:
        sorted_work = work.sort_values(
            ["ts", "merchant_id", "source_row"], kind="mergesort"
        ).reset_index(drop=True)
        sorted_work["tx_id"] = np.arange(len(sorted_work), dtype=np.int64)
        clean_out = sorted_work[list(CLEAN_COLUMNS)].copy()

    if issue_log:
        issues_df = pd.DataFrame(issue_log, columns=list(ISSUE_COLUMNS))
        issues_df["source_row"] = issues_df["source_row"].astype(np.int64)
        issues_df = issues_df.sort_values(
            ["source_file", "source_row", "issue_type"], kind="mergesort"
        ).reset_index(drop=True)
    else:
        issues_df = pd.DataFrame(
            {
                "source_file": pd.Series(dtype=str),
                "source_row": pd.Series(dtype=np.int64),
                "issue_type": pd.Series(dtype=str),
                "action": pd.Series(dtype=str),
                "detail": pd.Series(dtype=str),
            }
        )
    return clean_out, issues_df


def clean_transactions(
    df: pd.DataFrame,
    split: Literal["train", "test"],
    rules: dict[str, Any],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Clean raw string transactions deterministically and return ``(clean, issues)``."""
    work = df.copy()
    if "source_row" not in work.columns:
        work["source_row"] = np.arange(len(work), dtype=np.int64)
    else:
        work["source_row"] = work["source_row"].astype(np.int64)
    if "source_file" not in work.columns:
        work["source_file"] = f"X_{split}_transactions.csv"

    issue_log: list[dict[str, object]] = []
    work = _filter_dates_and_window(work, split, rules, issue_log)
    if not work.empty:
        work = _filter_required_and_amount(work, rules, issue_log)
    if not work.empty:
        work = _normalise_status_and_channel(work, rules, issue_log)
        work = _resolve_categories(work, rules, issue_log)
        work = _drop_exact_duplicates(work, rules, issue_log)

    return _finalize_clean_and_issues(work, split, issue_log)
