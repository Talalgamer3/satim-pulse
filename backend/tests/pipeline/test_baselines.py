from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from satim.config import Settings, load_config
from satim.pipeline.calendar import add_calendar, load_holidays
from satim.pipeline.clean import clean_transactions
from satim.pipeline.features import (
    build_daily_features,
    build_grid,
    build_hourly,
    build_merchants,
)
from satim.pipeline.ingest import load_raw
from satim.pipeline.privacy import tokenize_pan

PRE_OUTAGE_LEVEL = 120.0
OUTAGE_DAY = date(2026, 9, 25)


@pytest.fixture()
def cfg(settings: Settings) -> dict:
    return load_config("detection", settings)


@pytest.fixture()
def daily(raw_dir: Path, settings: Settings) -> pd.DataFrame:
    raw = load_raw(raw_dir)
    rules = load_config("cleaning", settings)
    tr, _ = clean_transactions(raw.x_train, "train", rules)
    te, _ = clean_transactions(raw.x_test, "test", rules)
    tx = tokenize_pan(pd.concat([tr, te], ignore_index=True), settings.pan_secret)

    test_start = date(2026, 10, 25)
    test_end = date(2026, 11, 3)
    merchants = build_merchants(tx, test_start)
    hol = load_holidays(settings.config_dir / "holidays_dz_2026.csv")
    grid = add_calendar(build_grid(tx, merchants, raw.template, test_end, test_start), hol)
    grid = grid.merge(merchants[["merchant_id", "category"]], on="merchant_id", how="left")
    channels = sorted(set(str(v) for v in rules["channel_map"].values()))
    return build_daily_features(tx, grid, build_hourly(tx), channels=channels)


@pytest.fixture()
def weekly_pattern_daily() -> pd.DataFrame:
    start = date(2026, 9, 1)
    rows = []
    for offset in range(28):
        d = start + timedelta(days=offset)
        dow = d.weekday()
        # Fridays (dow == 4) have exactly half normal volume (50 vs 100).
        tx_cnt = 50 if dow == 4 else 100
        rows.append(
            {
                "merchant_id": "M_WEEKLY",
                "category": "Fuel",
                "day": d,
                "split": "train",
                "dow": dow,
                "is_weekend": dow in {4, 5},
                "is_holiday": False,
                "tx_count": tx_cnt,
                "approved_count": tx_cnt,
                "amount_sum": float(tx_cnt * 1000.0),
                "avg_ticket": 1000.0,
                "reject_rate": 0.02,
                "cancel_rate": 0.01,
                "unique_cards": int(tx_cnt * 0.8),
                "active_hours": 12,
                "has_activity": True,
                "max_gap_hours": 1,
            }
        )
    return pd.DataFrame(rows)


@pytest.fixture()
def daily_with_outage() -> pd.DataFrame:
    start = date(2026, 9, 1)
    rng = np.random.default_rng(42)
    rows = []
    for offset in range(30):
        d = start + timedelta(days=offset)
        dow = d.weekday()
        is_outage = d == OUTAGE_DAY
        tx_cnt = 0 if is_outage else int(PRE_OUTAGE_LEVEL + rng.integers(-3, 4))
        rows.append(
            {
                "merchant_id": "M_OUTAGE",
                "category": "Retail",
                "day": d,
                "split": "train",
                "dow": dow,
                "is_weekend": dow in {4, 5},
                "is_holiday": False,
                "tx_count": tx_cnt,
                "approved_count": tx_cnt,
                "amount_sum": float(tx_cnt * 800.0),
                "avg_ticket": 0.0 if is_outage else 800.0,
                "reject_rate": 0.0 if is_outage else 0.02,
                "cancel_rate": 0.0 if is_outage else 0.01,
                "unique_cards": 0 if is_outage else int(tx_cnt * 0.9),
                "active_hours": 0 if is_outage else 14,
                "has_activity": not is_outage,
                "max_gap_hours": 15 if is_outage else 1,
            }
        )
    return pd.DataFrame(rows)


def test_no_look_ahead(daily: pd.DataFrame, cfg: dict) -> None:
    from satim.pipeline.baselines import compute_baselines

    full = compute_baselines(daily, cfg)
    cut = compute_baselines(daily[daily["day"] <= date(2026, 10, 10)].copy(), cfg)
    keys = ["merchant_id", "day"]
    merged = full.merge(cut, on=keys, suffixes=("", "_cut"))
    assert len(merged) == len(cut)
    assert np.allclose(merged["base_tx_count"], merged["base_tx_count_cut"], equal_nan=True)
    assert np.allclose(merged["z_tx_count"], merged["z_tx_count_cut"], equal_nan=True)
    assert np.allclose(merged["network_ratio_tx"], merged["network_ratio_tx_cut"], equal_nan=True)


def test_weekday_adjustment(weekly_pattern_daily: pd.DataFrame, cfg: dict) -> None:
    from satim.pipeline.baselines import compute_baselines

    baselined = compute_baselines(weekly_pattern_daily, cfg)
    fridays = baselined[(baselined["dow"] == 4) & (baselined["history_days"] >= 14)]
    assert len(fridays) >= 2
    assert (fridays["z_tx_count"].abs() < 2.0).all()


def test_outage_not_absorbed_into_baseline(daily_with_outage: pd.DataFrame, cfg: dict) -> None:
    from satim.pipeline.baselines import compute_baselines

    baselined = compute_baselines(daily_with_outage, cfg)
    after = baselined[baselined["day"] == OUTAGE_DAY + timedelta(days=1)]
    assert len(after) == 1
    assert float(after["base_tx_count"].iloc[0]) > 0.8 * PRE_OUTAGE_LEVEL


def test_new_merchant_uses_peer(daily: pd.DataFrame, cfg: dict) -> None:
    from satim.pipeline.baselines import BASE_METRICS, compute_baselines

    baselined = compute_baselines(daily, cfg)
    cold = baselined[baselined["history_days"] < 7]
    mature = baselined[baselined["history_days"] >= 7]
    assert len(cold) > 0
    assert (cold["baseline_source"] == "peer").all()
    assert (mature["baseline_source"] == "own").all()
    assert np.isfinite(cold["base_tx_count"]).all()
    assert np.isfinite(cold["z_tx_count"]).all()

    out_cols = [
        *[f"{prefix}_{m}" for m in BASE_METRICS for prefix in ("base", "spread", "z", "ratio")],
        "network_ratio_tx",
        "peer_ratio_tx",
    ]
    assert np.isfinite(baselined[out_cols].to_numpy(dtype=float)).all()
