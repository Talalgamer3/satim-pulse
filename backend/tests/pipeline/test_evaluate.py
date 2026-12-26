from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest


def test_extract_episodes_merges_consecutive_days() -> None:
    from satim.pipeline.evaluate import Episode, extract_episodes

    start = date(2026, 10, 1)
    days = [start + timedelta(days=i) for i in range(6)]
    # Flags at indices 0, 1, 2 (3-day episode), gap at 3, flag at 4 (1-day episode), 0 at 5
    df = pd.DataFrame(
        {
            "merchant_id": ["M001"] * 6,
            "day": days,
            "is_anomaly": [1, 1, 1, 0, 1, 0],
        }
    )
    eps = extract_episodes(df, flag_col="is_anomaly")
    assert eps == [
        Episode(
            merchant_id="M001",
            start_day=date(2026, 10, 1),
            end_day=date(2026, 10, 3),
            length=3,
        ),
        Episode(
            merchant_id="M001",
            start_day=date(2026, 10, 5),
            end_day=date(2026, 10, 5),
            length=1,
        ),
    ]


def test_episode_precision_and_recall() -> None:
    from satim.pipeline.evaluate import evaluate_predictions

    start = date(2026, 10, 1)
    days = [start + timedelta(days=i) for i in range(10)]
    # M001: true episode days 1..3 (hit day 2 -> delay 1d) + false-alarm episode days 7..8.
    # M002 has true episode days 1..3 (missed completely -> 0 hits).
    m1 = pd.DataFrame(
        {
            "merchant_id": ["M001"] * 10,
            "day": days,
            "is_anomaly": [0, 1, 1, 1, 0, 0, 0, 0, 0, 0],
            "pred_anomaly": [0, 0, 1, 0, 0, 0, 0, 1, 1, 0],
            "anomaly_score": [0.1, 0.4, 0.9, 0.4, 0.1, 0.1, 0.1, 0.8, 0.8, 0.1],
        }
    )
    m2 = pd.DataFrame(
        {
            "merchant_id": ["M002"] * 10,
            "day": days,
            "is_anomaly": [0, 1, 1, 1, 0, 0, 0, 0, 0, 0],
            "pred_anomaly": [0] * 10,
            "anomaly_score": [0.2] * 10,
        }
    )
    df = pd.concat([m1, m2], ignore_index=True)
    metrics = evaluate_predictions(df)

    assert metrics["n_true_episodes"] == 2
    assert metrics["n_pred_episodes"] == 2
    assert metrics["episode_recall"] == pytest.approx(0.5)
    assert metrics["episode_precision"] == pytest.approx(0.5)
    assert metrics["episode_f1"] == pytest.approx(0.5)
    assert metrics["mean_detection_delay_days"] == pytest.approx(1.0)
    assert metrics["passes_precision_guardrail"] is True


def test_day_metrics_and_pr_auc() -> None:
    from satim.pipeline.evaluate import evaluate_predictions

    days = [date(2026, 10, 1) + timedelta(days=i) for i in range(5)]
    df = pd.DataFrame(
        {
            "merchant_id": ["M001"] * 5,
            "day": days,
            "is_anomaly": [1, 1, 0, 0, 0],
            "pred_anomaly": [1, 0, 1, 0, 0],
            "anomaly_score": [0.95, 0.80, 0.70, 0.20, 0.10],
        }
    )
    m = evaluate_predictions(df)
    # TP=1, FP=1, FN=1, TN=2
    assert m["day_precision"] == pytest.approx(0.5)
    assert m["day_recall"] == pytest.approx(0.5)
    assert m["day_f1"] == pytest.approx(0.5)
    assert m["false_alarm_rate"] == pytest.approx(1.0 / 3.0)
    assert m["pr_auc"] == pytest.approx(1.0)

    # Edge case: zero predicted positives -> 0.0 without ZeroDivisionError
    zero_pred = df.assign(pred_anomaly=0)
    m_zero = evaluate_predictions(zero_pred)
    assert m_zero["day_precision"] == 0.0
    assert m_zero["day_recall"] == 0.0
    assert m_zero["day_f1"] == 0.0
    assert m_zero["episode_precision"] == 0.0
    assert m_zero["episode_recall"] == 0.0
    assert m_zero["passes_precision_guardrail"] is False


def test_merchant_group_folds_no_merchant_leakage() -> None:
    from satim.pipeline.evaluate import merchant_group_folds

    rows = []
    for m_idx in range(10):
        mid = f"M{m_idx + 1:03d}"
        for d_idx in range(6):
            rows.append(
                {
                    "merchant_id": mid,
                    "day": date(2026, 10, 1) + timedelta(days=d_idx),
                    "is_anomaly": 1 if (m_idx < 5 and d_idx == 4) else 0,
                }
            )
    df = pd.DataFrame(rows)

    folds_1 = merchant_group_folds(df, y_col="is_anomaly", n_splits=5)
    folds_2 = merchant_group_folds(df, y_col="is_anomaly", n_splits=5)
    assert len(folds_1) == 5

    seen_val_merchants: list[str] = []
    for (tr_1, va_1), (tr_2, va_2) in zip(folds_1, folds_2, strict=True):
        assert np.array_equal(tr_1, tr_2)
        assert np.array_equal(va_1, va_2)
        tr_m = set(df.iloc[tr_1]["merchant_id"])
        va_m = set(df.iloc[va_1]["merchant_id"])
        assert tr_m.isdisjoint(va_m)
        seen_val_merchants.extend(sorted(va_m))
        # Each of the 5 folds should receive 1 of the 5 positive merchants
        assert int(df.iloc[va_1]["is_anomaly"].sum()) >= 1

    assert sorted(seen_val_merchants) == sorted(df["merchant_id"].unique())


def test_calibrate_threshold_respects_min_episode_precision() -> None:
    from satim.pipeline.evaluate import calibrate_threshold

    days = [date(2026, 10, 1) + timedelta(days=i) for i in range(6)]
    # True episode on M001 days 0..1 (scores 0.85, 0.82)
    # True episode on M002 days 0..1 (scores 0.55, 0.52)
    # Two false-alarm singletons on M003 day 2 (0.60) and day 5 (0.58)
    # At tau <= 0.55: hits 2 true eps + 2 false eps -> ep_precision = 0.50 (< 0.60)
    # At tau >= 0.61 (up to 0.85): hits 1 true ep + 0 false eps -> ep_precision = 1.00 (>= 0.60)
    df = pd.concat(
        [
            pd.DataFrame(
                {
                    "merchant_id": ["M001"] * 6,
                    "day": days,
                    "is_anomaly": [1, 1, 0, 0, 0, 0],
                    "score": [0.85, 0.82, 0.02, 0.02, 0.02, 0.02],
                }
            ),
            pd.DataFrame(
                {
                    "merchant_id": ["M002"] * 6,
                    "day": days,
                    "is_anomaly": [1, 1, 0, 0, 0, 0],
                    "score": [0.55, 0.52, 0.02, 0.02, 0.02, 0.02],
                }
            ),
            pd.DataFrame(
                {
                    "merchant_id": ["M003"] * 6,
                    "day": days,
                    "is_anomaly": [0, 0, 0, 0, 0, 0],
                    "score": [0.02, 0.02, 0.60, 0.02, 0.02, 0.58],
                }
            ),
        ],
        ignore_index=True,
    )
    tau, metrics = calibrate_threshold(df, score_col="score", min_episode_precision=0.60)
    assert 0.61 <= tau <= 0.85
    assert float(metrics["episode_precision"]) >= 0.60
