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
from satim.pipeline.signals import compute_signals
from satim.wording import find_forbidden

VALID_SEVERITIES = {"none", "low", "medium", "high", "critical"}


def _base_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "merchant_id": "M001",
        "category": "Supermarket & Grocery",
        "day": date(2026, 10, 15),
        "split": "train",
        "dow": 3,
        "is_weekend": False,
        "is_holiday": False,
        "holiday_name": "",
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
        "s8_multivariate": 0.04,
    }
    row.update(overrides)
    return row


@pytest.fixture()
def cfg(settings: Settings) -> dict:
    return load_config("detection", settings)


def test_hybrid_score_bounded_and_deterministic(cfg: dict) -> None:
    from satim.pipeline.detector import score_hybrid

    df = compute_signals(
        pd.DataFrame(
            [
                _base_row(day=date(2026, 10, 14), s8_multivariate=0.03),
                _base_row(
                    day=date(2026, 10, 15),
                    tx_count=10,
                    amount_sum=10000.0,
                    z_tx_count=-8.5,
                    ratio_tx_count=0.17,
                    z_amount_sum=-8.5,
                    ratio_amount_sum=0.17,
                    network_ratio_tx=0.17,
                    s8_multivariate=0.75,
                ),
                _base_row(
                    day=date(2026, 10, 16),
                    tx_count=0,
                    approved_count=0,
                    amount_sum=0.0,
                    avg_ticket=0.0,
                    active_hours=0,
                    has_activity=False,
                    max_gap_hours=15,
                    z_tx_count=-10.0,
                    ratio_tx_count=0.0,
                    network_ratio_tx=0.0,
                    s8_multivariate=0.92,
                ),
            ]
        ),
        cfg,
    )

    scored_1 = score_hybrid(df, cfg)
    scored_2 = score_hybrid(df, cfg)

    s1 = scored_1["anomaly_score"].to_numpy(dtype=float)
    s2 = scored_2["anomaly_score"].to_numpy(dtype=float)
    assert np.isfinite(s1).all()
    assert ((s1 >= 0.0) & (s1 <= 1.0)).all()
    assert np.array_equal(s1, s2)
    assert set(scored_1["severity"].unique()).issubset(VALID_SEVERITIES)
    assert list(scored_1["severity"]) == list(scored_2["severity"])
    assert list(scored_1["anomaly_type"]) == list(scored_2["anomaly_type"])


def test_hybrid_detects_injected_anomalies_above_normal(cfg: dict) -> None:
    from satim.pipeline.detector import score_hybrid

    df = compute_signals(
        pd.DataFrame(
            [
                # 0: Normal baseline day
                _base_row(day=date(2026, 10, 10), s8_multivariate=0.03),
                # 1: Complete technical outage / interruption
                _base_row(
                    day=date(2026, 10, 11),
                    tx_count=0,
                    approved_count=0,
                    amount_sum=0.0,
                    avg_ticket=0.0,
                    active_hours=0,
                    has_activity=False,
                    max_gap_hours=15,
                    base_tx_count=40.0,
                    z_tx_count=-9.0,
                    ratio_tx_count=0.0,
                    network_ratio_tx=0.0,
                    s8_multivariate=0.88,
                ),
                # 2: Severe isolated volume drop (-82%)
                _base_row(
                    day=date(2026, 10, 12),
                    tx_count=11,
                    amount_sum=11000.0,
                    z_tx_count=-8.2,
                    ratio_tx_count=0.18,
                    z_amount_sum=-8.2,
                    ratio_amount_sum=0.18,
                    network_ratio_tx=0.18,
                    s8_multivariate=0.72,
                ),
                # 3: Gateway/terminal decline spike (55% rejected)
                _base_row(
                    day=date(2026, 10, 13),
                    tx_count=30,
                    reject_rate=0.55,
                    base_reject_rate=0.02,
                    spread_reject_rate=0.02,
                    z_reject_rate=26.5,
                    s8_multivariate=0.85,
                ),
                # 4: Atypical volume/amount surge (3.2x)
                _base_row(
                    day=date(2026, 10, 14),
                    tx_count=192,
                    amount_sum=192000.0,
                    z_tx_count=22.0,
                    ratio_tx_count=3.2,
                    z_amount_sum=22.0,
                    ratio_amount_sum=3.2,
                    network_ratio_tx=3.1,
                    s8_multivariate=0.80,
                ),
            ]
        ),
        cfg,
    )

    scored = score_hybrid(df, cfg)
    normal_score = float(scored["anomaly_score"].iloc[0])
    injected_scores = scored["anomaly_score"].iloc[1:].to_numpy(dtype=float)

    assert normal_score < 0.25
    assert (injected_scores > normal_score + 0.45).all()
    assert scored["anomaly_type"].iloc[0] == "NORMAL"
    assert scored["anomaly_type"].iloc[1] == "INTERRUPTION"
    assert scored["anomaly_type"].iloc[2] == "DROP_VOLUME"
    assert scored["anomaly_type"].iloc[3] == "SPIKE_DECLINED"
    assert scored["anomaly_type"].iloc[4] == "ATYPICAL_SURGE"

    for label in scored["anomaly_type"].tolist():
        assert find_forbidden(str(label)) == []


def test_hybrid_holiday_dampening_prevents_mass_false_alarms(cfg: dict) -> None:
    from satim.pipeline.detector import score_hybrid

    df = compute_signals(
        pd.DataFrame(
            [
                # Revolution Day co-movement: merchant dipped -38% alongside whole network
                _base_row(
                    day=date(2026, 11, 1),
                    is_holiday=True,
                    holiday_name="Revolution Day",
                    tx_count=37,
                    amount_sum=37000.0,
                    z_tx_count=-3.8,
                    ratio_tx_count=0.62,
                    z_amount_sum=-3.8,
                    ratio_amount_sum=0.62,
                    network_ratio_tx=0.97,
                    max_gap_hours=2,
                    s8_multivariate=0.45,
                ),
                # Real full-day terminal outage happening on a holiday -> must still fire
                _base_row(
                    day=date(2026, 11, 1),
                    is_holiday=True,
                    holiday_name="Revolution Day",
                    tx_count=0,
                    approved_count=0,
                    amount_sum=0.0,
                    avg_ticket=0.0,
                    active_hours=0,
                    has_activity=False,
                    max_gap_hours=15,
                    base_tx_count=45.0,
                    z_tx_count=-7.5,
                    ratio_tx_count=0.0,
                    network_ratio_tx=0.0,
                    s8_multivariate=0.90,
                ),
            ]
        ),
        cfg,
    )

    scored = score_hybrid(df, cfg)
    default_thr = float(cfg.get("hybrid", {}).get("default_threshold", 0.55))
    assert float(scored["anomaly_score"].iloc[0]) < default_thr
    assert scored["severity"].iloc[0] == "none"
    assert float(scored["anomaly_score"].iloc[1]) >= default_thr
    assert scored["severity"].iloc[1] in {"low", "medium", "high", "critical"}


def test_fit_and_score_hybrid_calibrates_threshold(
    raw_dir: Path,
    settings: Settings,
    cfg: dict,
) -> None:
    from satim.pipeline.detector import fit_and_score_hybrid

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
    signaled = compute_signals(baselined, cfg)

    train_df = signaled[signaled["split"] == "train"].reset_index(drop=True)
    test_df = signaled[signaled["split"] == "test"].reset_index(drop=True)

    res = fit_and_score_hybrid(train_df, test_df, raw.y_train, cfg)

    assert 0.10 < res.threshold < 0.95
    model_names = {row["model_name"] for row in res.comparison}
    assert model_names == {
        "hybrid_engine",
        "unsupervised_iforest_only",
        "supervised_lgbm",
    }
    assert not res.train_scored.isna().any().any()
    assert not res.test_scored.isna().any().any()
    assert set(res.train_scored["pred_anomaly"].unique()).issubset({0, 1})
    assert set(res.test_scored["pred_anomaly"].unique()).issubset({0, 1})
