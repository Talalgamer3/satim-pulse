"""Algerian weekend (Friday/Saturday) and cited public holiday calendar (FR-A6)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

ALGERIAN_WEEKEND_DOW = frozenset({4, 5})  # 0=Monday .. 4=Friday, 5=Saturday, 6=Sunday


def load_holidays(path: Path) -> pd.DataFrame:
    """Load cited public holidays CSV (ignoring ``#`` comment lines) as ``[day, name]``."""
    if not path.is_file():
        raise FileNotFoundError(f"Holidays CSV not found: {path}")

    raw = pd.read_csv(path, comment="#", dtype=str, keep_default_na=False, encoding="utf-8")
    missing = [col for col in ("day", "name") if col not in raw.columns]
    if missing:
        raise ValueError(f"Holidays CSV {path.name} missing required column(s): {missing}")

    if raw.empty:
        return pd.DataFrame({"day": pd.Series(dtype=object), "name": pd.Series(dtype=str)})

    out = pd.DataFrame(
        {
            "day": pd.to_datetime(raw["day"].str.strip(), format="%Y-%m-%d").dt.date,
            "name": raw["name"].str.strip(),
        }
    )
    out = out.drop_duplicates(subset=["day"], keep="first").sort_values("day", kind="mergesort")
    return out.reset_index(drop=True)


def add_calendar(df: pd.DataFrame, holidays: pd.DataFrame) -> pd.DataFrame:
    """Add ``dow``, ``is_weekend`` (Fri/Sat), ``is_holiday``, and ``holiday_name`` columns."""
    if "day" not in df.columns:
        raise ValueError("Input DataFrame must contain a 'day' column")

    out = df.copy()
    if out.empty:
        out["dow"] = pd.Series(dtype="int64")
        out["is_weekend"] = pd.Series(dtype=bool)
        out["is_holiday"] = pd.Series(dtype=bool)
        out["holiday_name"] = pd.Series(dtype=object)
        return out

    ts_days = pd.to_datetime(out["day"])
    date_days = ts_days.dt.date
    out["day"] = date_days
    out["dow"] = ts_days.dt.dayofweek.astype("int64")
    out["is_weekend"] = out["dow"].isin(ALGERIAN_WEEKEND_DOW).astype(bool)

    if holidays.empty:
        holiday_map: dict[object, str] = {}
    else:
        hol_days = pd.to_datetime(holidays["day"]).dt.date
        holiday_map = dict(zip(hol_days, holidays["name"].astype(str), strict=True))

    out["is_holiday"] = date_days.isin(holiday_map).astype(bool)
    out["holiday_name"] = [holiday_map.get(d) for d in date_days]
    return out
