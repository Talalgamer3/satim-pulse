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


def _make_synthetic_feature_frame(n_rows: int = 120, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        {
            "merchant_id": [f"M{(i % 6) + 1:03d}" for i in range(n_rows)],
            "baseline_source": ["own"] * n_rows,
            "z_tx_count": rng.normal(0.0, 0.8, size=n_rows),
            "z_amount_sum": rng.normal(0.0, 0.8, size=n_rows),
            "z_avg_ticket": rng.normal(0.0, 0.7, size=n_rows),
            "z_reject_rate": rng.normal(0.0, 0.6, size=n_rows),
            "z_cancel_rate": rng.normal(0.0, 0.6, size=n_rows),
            "z_unique_cards": rng.normal(0.0, 0.8, size=n_rows),
            "z_active_hours": rng.normal(0.0, 0.7, size=n_rows),
            "reject_rate": np.clip(rng.normal(0.025, 0.01, size=n_rows), 0.0, 1.0),
            "cancel_rate": np.clip(rng.normal(0.015, 0.008, size=n_rows), 0.0, 1.0),
            "max_gap_hours": rng.integers(0, 3, size=n_rows),
            "network_ratio_tx": rng.normal(1.0, 0.1, size=n_rows),
        }
    )


def _make_extreme_outliers(n_rows: int = 5) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "merchant_id": [f"M{i + 1:03d}" for i in range(n_rows)],
            "baseline_source": ["own"] * n_rows,
            "z_tx_count": [-12.0] * n_rows,
            "z_amount_sum": [-11.0] * n_rows,
            "z_avg_ticket": [9.5] * n_rows,
            "z_reject_rate": [14.0] * n_rows,
            "z_cancel_rate": [10.0] * n_rows,
            "z_unique_cards": [-10.0] * n_rows,
            "z_active_hours": [-9.0] * n_rows,
            "reject_rate": [0.72] * n_rows,
            "cancel_rate": [0.40] * n_rows,
            "max_gap_hours": [14] * n_rows,
            "network_ratio_tx": [0.12] * n_rows,
        }
    )


@pytest.fixture()
def cfg(settings: Settings) -> dict:
    return load_config("detection", settings)


def test_iforest_scores_bounded_and_deterministic(cfg: dict) -> None:
    from satim.pipeline.unsupervised import fit_unsupervised, score_unsupervised

    train_normal = _make_synthetic_feature_frame(n_rows=150, seed=11)
    eval_df = pd.concat(
        [
            _make_synthetic_feature_frame(n_rows=40, seed=22),
            _make_extreme_outliers(n_rows=5),
        ],
        ignore_index=True,
    )

    bundle_1 = fit_unsupervised(train_normal, cfg)
    scored_1 = score_unsupervised(eval_df, bundle_1)

    bundle_2 = fit_unsupervised(train_normal, cfg)
    scored_2 = score_unsupervised(eval_df, bundle_2)

    s8_1 = scored_1["s8_multivariate"].to_numpy(dtype=float)
    s8_2 = scored_2["s8_multivariate"].to_numpy(dtype=float)
    assert np.isfinite(s8_1).all()
    assert np.isfinite(scored_1["iforest_raw"].to_numpy(dtype=float)).all()
    assert ((s8_1 >= 0.0) & (s8_1 <= 1.0)).all()
    assert np.array_equal(s8_1, s8_2)

    normal_mean = float(s8_1[:40].mean())
    outlier_mean = float(s8_1[40:].mean())
    assert outlier_mean > normal_mean + 0.25


def test_iforest_no_test_leakage(cfg: dict) -> None:
    from satim.pipeline.unsupervised import fit_unsupervised, score_unsupervised

    train_df = _make_synthetic_feature_frame(n_rows=120, seed=1)
    test_df = _make_synthetic_feature_frame(n_rows=25, seed=2)
    extreme_rows = _make_extreme_outliers(n_rows=10)

    bundle = fit_unsupervised(train_df, cfg)
    alone = score_unsupervised(test_df, bundle)
    combined = score_unsupervised(
        pd.concat([test_df, extreme_rows], ignore_index=True),
        bundle,
    ).iloc[: len(test_df)]

    assert np.array_equal(
        alone["iforest_raw"].to_numpy(dtype=np.float64),
        combined["iforest_raw"].to_numpy(dtype=np.float64),
    )
    assert np.array_equal(
        alone["s8_multivariate"].to_numpy(dtype=np.float64),
        combined["s8_multivariate"].to_numpy(dtype=np.float64),
    )


def test_iforest_handles_cold_start_rows(
    raw_dir: Path,
    settings: Settings,
    cfg: dict,
) -> None:
    from satim.pipeline.unsupervised import fit_unsupervised, score_unsupervised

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

    train_split = baselined[baselined["split"] == "train"].reset_index(drop=True)
    bundle = fit_unsupervised(train_split, cfg)
    scored = score_unsupervised(baselined, bundle)

    peer_rows = scored[scored["baseline_source"] == "peer"]
    assert len(peer_rows) > 0
    assert np.isfinite(peer_rows["iforest_raw"].to_numpy(dtype=float)).all()
    assert np.isfinite(peer_rows["s8_multivariate"].to_numpy(dtype=float)).all()
    assert ((peer_rows["s8_multivariate"] >= 0.0) & (peer_rows["s8_multivariate"] <= 1.0)).all()
