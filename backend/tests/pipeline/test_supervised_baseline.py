from datetime import date, timedelta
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


def _make_labeled_train_frame(seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    start = date(2026, 9, 1)
    rows: list[dict[str, object]] = []
    for m_idx in range(10):
        mid = f"M{m_idx + 1:03d}"
        for d_idx in range(20):
            cur_day = start + timedelta(days=d_idx)
            dow = cur_day.weekday()
            # Inject 3-day anomaly episodes on first 5 merchants at days 14..16
            is_anom = 1 if (m_idx < 5 and 14 <= d_idx <= 16) else 0
            rows.append(
                {
                    "merchant_id": mid,
                    "day": cur_day,
                    "baseline_source": "own" if d_idx >= 7 else "peer",
                    "is_anomaly": is_anom,
                    "z_tx_count": float(-8.0 if is_anom else rng.normal(0.0, 0.8)),
                    "z_amount_sum": float(-7.5 if is_anom else rng.normal(0.0, 0.8)),
                    "z_avg_ticket": float(rng.normal(0.0, 0.7)),
                    "z_reject_rate": float(10.0 if is_anom else rng.normal(0.0, 0.6)),
                    "z_cancel_rate": float(rng.normal(0.0, 0.6)),
                    "z_unique_cards": float(-6.0 if is_anom else rng.normal(0.0, 0.8)),
                    "z_active_hours": float(-5.0 if is_anom else rng.normal(0.0, 0.7)),
                    "ratio_tx_count": float(0.18 if is_anom else rng.normal(1.0, 0.12)),
                    "reject_rate": float(
                        0.55 if is_anom else np.clip(rng.normal(0.03, 0.01), 0.0, 1.0)
                    ),
                    "cancel_rate": float(np.clip(rng.normal(0.015, 0.008), 0, 1)),
                    "max_gap_hours": int(9 if is_anom else rng.integers(0, 3)),
                    "has_activity": True,
                    "is_weekend": dow in {4, 5},
                    "is_holiday": False,
                    "network_ratio_tx": float(0.20 if is_anom else rng.normal(1.0, 0.1)),
                    "peer_ratio_tx": float(0.20 if is_anom else rng.normal(1.0, 0.1)),
                }
            )
    return pd.DataFrame(rows)


@pytest.fixture()
def cfg(settings: Settings) -> dict:
    return load_config("detection", settings)


def test_supervised_oof_scores_bounded_and_deterministic(cfg: dict) -> None:
    from satim.pipeline.supervised_baseline import evaluate_supervised_cv

    train_df = _make_labeled_train_frame(seed=7)
    res_1 = evaluate_supervised_cv(train_df, cfg, n_splits=5)
    res_2 = evaluate_supervised_cv(train_df, cfg, n_splits=5)

    assert res_1["model_name"] == "supervised_lgbm"
    assert isinstance(res_1["threshold"], float)
    assert "episode_precision" in res_1["metrics"]
    assert "episode_f1" in res_1["metrics"]

    oof_1 = res_1["oof_scores"]
    oof_2 = res_2["oof_scores"]
    assert len(oof_1) == len(train_df)
    assert np.isfinite(oof_1).all()
    assert ((oof_1 >= 0.0) & (oof_1 <= 1.0)).all()
    assert np.array_equal(oof_1, oof_2)


def test_supervised_predicts_cold_start_rows(
    raw_dir: Path,
    settings: Settings,
    cfg: dict,
) -> None:
    from satim.pipeline.supervised_baseline import fit_predict_supervised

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

    y_lbl = raw.y_train.copy()
    y_lbl["day"] = pd.to_datetime(y_lbl["date"]).dt.date
    y_lbl["is_anomaly"] = y_lbl["is_anomaly"].astype(int)

    train_df = baselined[baselined["split"] == "train"].merge(
        y_lbl[["merchant_id", "day", "is_anomaly"]],
        on=["merchant_id", "day"],
        how="inner",
    )
    test_df = baselined[baselined["split"] == "test"].reset_index(drop=True)
    assert (test_df["baseline_source"] == "peer").any()

    probs = fit_predict_supervised(train_df, test_df, cfg)
    assert probs.shape == (len(test_df),)
    assert np.isfinite(probs).all()
    assert ((probs >= 0.0) & (probs <= 1.0)).all()
