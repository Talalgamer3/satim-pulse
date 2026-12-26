from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from satim.config import Settings, load_config
from satim.pipeline.baselines import compute_baselines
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


def _base_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "merchant_id": "M001",
        "category": "Fuel",
        "day": date(2026, 10, 15),
        "split": "train",
        "dow": 3,
        "is_weekend": False,
        "is_holiday": False,
        "holiday_name": None,
        "tx_count": 60,
        "approved_count": 58,
        "amount_sum": 60000.0,
        "avg_ticket": 1034.48,
        "reject_rate": 0.02,
        "cancel_rate": 0.01,
        "unique_cards": 50,
        "active_hours": 13,
        "first_hour": 8,
        "last_hour": 21,
        "has_activity": True,
        "max_gap_hours": 1,
        "share_POS": 0.50,
        "share_ECOM": 0.30,
        "share_MOBILE": 0.20,
        "base_tx_count": 60.0,
        "spread_tx_count": 6.0,
        "z_tx_count": 0.0,
        "ratio_tx_count": 1.0,
        "base_amount_sum": 60000.0,
        "spread_amount_sum": 6000.0,
        "z_amount_sum": 0.0,
        "ratio_amount_sum": 1.0,
        "base_avg_ticket": 1000.0,
        "spread_avg_ticket": 100.0,
        "z_avg_ticket": 0.0,
        "ratio_avg_ticket": 1.0,
        "base_reject_rate": 0.02,
        "spread_reject_rate": 0.02,
        "z_reject_rate": 0.0,
        "ratio_reject_rate": 1.0,
        "base_cancel_rate": 0.01,
        "spread_cancel_rate": 0.02,
        "z_cancel_rate": 0.0,
        "ratio_cancel_rate": 1.0,
        "base_unique_cards": 50.0,
        "spread_unique_cards": 5.0,
        "z_unique_cards": 0.0,
        "ratio_unique_cards": 1.0,
        "base_active_hours": 13.0,
        "spread_active_hours": 1.5,
        "z_active_hours": 0.0,
        "ratio_active_hours": 1.0,
        "history_days": 25,
        "baseline_source": "own",
        "network_ratio_tx": 1.0,
        "peer_ratio_tx": 1.0,
    }
    row.update(overrides)
    return row


@pytest.fixture()
def cfg(settings: Settings) -> dict:
    return load_config("detection", settings)


def test_s1_detects_drop_and_ignores_holiday_network_dip(cfg: dict) -> None:
    from satim.pipeline.signals import compute_signals

    df = pd.DataFrame(
        [
            # Isolated -80% merchant drop on a normal workday
            _base_row(
                day=date(2026, 10, 15),
                tx_count=12,
                amount_sum=12000.0,
                z_tx_count=-8.0,
                ratio_tx_count=0.20,
                z_amount_sum=-8.0,
                ratio_amount_sum=0.20,
                network_ratio_tx=0.20,
                is_holiday=False,
            ),
            # Holiday network-wide dip where merchant moves with the network (network_ratio ~ 1.0)
            _base_row(
                day=date(2026, 11, 1),
                tx_count=36,
                amount_sum=36000.0,
                z_tx_count=-4.0,
                ratio_tx_count=0.60,
                z_amount_sum=-4.0,
                ratio_amount_sum=0.60,
                network_ratio_tx=0.96,
                is_holiday=True,
                holiday_name="Revolution Day",
            ),
        ]
    )
    scored = compute_signals(df, cfg)
    assert float(scored["s1_drop"].iloc[0]) > 0.7
    assert float(scored["s1_drop"].iloc[1]) < 0.3
    assert scored["primary_signal"].iloc[0] == "s1_drop"


def test_s2_detects_surge(cfg: dict) -> None:
    from satim.pipeline.signals import compute_signals

    df = pd.DataFrame(
        [
            _base_row(
                tx_count=180,
                amount_sum=180000.0,
                z_tx_count=20.0,
                ratio_tx_count=3.0,
                z_amount_sum=20.0,
                ratio_amount_sum=3.0,
                network_ratio_tx=2.8,
            )
        ]
    )
    scored = compute_signals(df, cfg)
    assert float(scored["s2_surge"].iloc[0]) > 0.7
    assert scored["primary_signal"].iloc[0] == "s2_surge"


def test_s3_detects_reject_spike_with_min_support(cfg: dict) -> None:
    from satim.pipeline.signals import compute_signals

    df = pd.DataFrame(
        [
            # High reject rate with sufficient volume support (tx_count=20)
            _base_row(
                day=date(2026, 10, 15),
                tx_count=20,
                reject_rate=0.55,
                base_reject_rate=0.03,
                spread_reject_rate=0.02,
                z_reject_rate=26.0,
            ),
            # Same high reject rate on tiny volume (tx_count=2) -> suppressed by noise guard
            _base_row(
                day=date(2026, 10, 16),
                tx_count=2,
                reject_rate=0.50,
                base_reject_rate=0.03,
                spread_reject_rate=0.02,
                z_reject_rate=23.5,
            ),
        ]
    )
    scored = compute_signals(df, cfg)
    assert float(scored["s3_reject"].iloc[0]) > 0.7
    assert float(scored["s3_reject"].iloc[1]) < 0.3


def test_s4_detects_interruption(cfg: dict) -> None:
    from satim.pipeline.signals import compute_signals

    df = pd.DataFrame(
        [
            # Complete zero-activity day on an active merchant (base_tx_count >= 5)
            _base_row(
                day=date(2026, 10, 15),
                tx_count=0,
                approved_count=0,
                amount_sum=0.0,
                avg_ticket=0.0,
                active_hours=0,
                has_activity=False,
                max_gap_hours=15,
                base_tx_count=25.0,
                z_tx_count=-8.0,
                ratio_tx_count=0.0,
            ),
            # Severe midday outage gap (9 consecutive silent hours) on an active merchant
            _base_row(
                day=date(2026, 10, 16),
                tx_count=22,
                active_hours=6,
                has_activity=True,
                max_gap_hours=9,
                base_tx_count=60.0,
                base_active_hours=13.0,
            ),
        ]
    )
    scored = compute_signals(df, cfg)
    assert float(scored["s4_interruption"].iloc[0]) > 0.7
    assert float(scored["s4_interruption"].iloc[1]) > 0.7


def test_s5_s6_s7_s9_bounded_zero_one(raw_dir: Path, settings: Settings, cfg: dict) -> None:
    from satim.pipeline.signals import SIGNAL_COLS, compute_signals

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
    daily = build_daily_features(tx, grid, build_hourly(tx), channels=channels)
    baselined = compute_baselines(daily, cfg)

    scored = compute_signals(baselined, cfg)
    for col in (*SIGNAL_COLS, "max_signal_score"):
        vals = scored[col].to_numpy(dtype=float)
        assert np.isfinite(vals).all(), col
        assert ((vals >= 0.0) & (vals <= 1.0)).all(), col

    # s9_peer_coldstart must be strictly 0.0 whenever baseline_source != "peer"
    own_rows = scored[scored["baseline_source"] != "peer"]
    assert (own_rows["s9_peer_coldstart"] == 0.0).all()

    # primary_signal is "none" iff max_signal_score < 0.3
    quiet = scored[scored["max_signal_score"] < 0.3]
    loud = scored[scored["max_signal_score"] >= 0.3]
    assert (quiet["primary_signal"] == "none").all()
    assert (loud["primary_signal"].isin(SIGNAL_COLS)).all()
