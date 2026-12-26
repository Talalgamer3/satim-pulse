import json
from datetime import date, timedelta

import numpy as np
import pandas as pd

from satim.pipeline.privacy import contains_pan
from satim.wording import assert_clean

HEALTH_COLUMNS = {
    "merchant_id",
    "category",
    "value_tier",
    "health_score",
    "health_status",
    "total_tx_30d",
    "total_amount_30d",
    "avg_reject_rate",
    "anomaly_days_count",
    "open_p1_count",
    "last_anomaly_date",
    "last_anomaly_type",
}

KPI_KEYS = {
    "total_merchants",
    "healthy_count",
    "watch_count",
    "at_risk_count",
    "total_tx",
    "total_amount_dzd",
    "avg_reject_rate",
    "test_anomaly_days",
    "open_p1_incidents",
}


def _build_synthetic_inputs() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    merchants_df = pd.DataFrame(
        [
            {"merchant_id": "MER-CLEAN", "category": "Grocery", "value_tier": "high"},
            {"merchant_id": "MER-WATCH", "category": "Fuel", "value_tier": "medium"},
            {"merchant_id": "MER-RISK", "category": "Pharmacy", "value_tier": "high"},
        ]
    )

    end_day = date(2026, 11, 13)
    rows: list[dict[str, object]] = []
    for offset in range(25):
        cur = end_day - timedelta(days=24 - offset)
        split = "test" if cur >= date(2026, 10, 25) else "train"
        # Clean merchant: zero anomalies, low reject rate
        rows.append(
            {
                "merchant_id": "MER-CLEAN",
                "category": "Grocery",
                "day": cur,
                "split": split,
                "tx_count": 20,
                "amount_sum": 40000.0,
                "reject_rate": 0.02,
                "cancel_rate": 0.01,
                "pred_anomaly": 0,
                "severity": "none",
                "anomaly_type": "NORMAL",
            }
        )
        # Watch merchant: 2 high-severity volume drop days
        is_watch_anom = 1 if offset in {20, 21} else 0
        rows.append(
            {
                "merchant_id": "MER-WATCH",
                "category": "Fuel",
                "day": cur,
                "split": split,
                "tx_count": 4 if is_watch_anom else 15,
                "amount_sum": 8000.0 if is_watch_anom else 30000.0,
                "reject_rate": 0.03,
                "cancel_rate": 0.01,
                "pred_anomaly": is_watch_anom,
                "severity": "high" if is_watch_anom else "none",
                "anomaly_type": "DROP_VOLUME" if is_watch_anom else "NORMAL",
            }
        )
        # At-risk merchant: 5 critical interruption days + elevated declines
        is_risk_anom = 1 if offset >= 20 else 0
        rows.append(
            {
                "merchant_id": "MER-RISK",
                "category": "Pharmacy",
                "day": cur,
                "split": split,
                "tx_count": 0 if is_risk_anom else 12,
                "amount_sum": 0.0 if is_risk_anom else 18000.0,
                "reject_rate": 0.0 if is_risk_anom else 0.14,
                "cancel_rate": 0.02,
                "pred_anomaly": is_risk_anom,
                "severity": "critical" if is_risk_anom else "none",
                "anomaly_type": "INTERRUPTION" if is_risk_anom else "NORMAL",
            }
        )

    daily_df = pd.DataFrame(rows)
    triage_df = pd.DataFrame(
        [
            {
                "triage_id": f"TRG-MER-RISK-2026-11-{day_num:02d}",
                "merchant_id": "MER-RISK",
                "date": f"2026-11-{day_num:02d}",
                "priority_band": "P1",
                "status": "open",
                "anomaly_type": "INTERRUPTION",
            }
            for day_num in range(9, 14)
        ]
        + [
            {
                "triage_id": "TRG-MER-WATCH-2026-11-09",
                "merchant_id": "MER-WATCH",
                "date": "2026-11-09",
                "priority_band": "P2",
                "status": "open",
                "anomaly_type": "DROP_VOLUME",
            },
            {
                "triage_id": "TRG-MER-WATCH-2026-11-10",
                "merchant_id": "MER-WATCH",
                "date": "2026-11-10",
                "priority_band": "P2",
                "status": "open",
                "anomaly_type": "DROP_VOLUME",
            },
        ]
    )
    return daily_df, merchants_df, triage_df


def test_merchant_health_scores_bounded_and_ordered() -> None:
    from satim.pipeline.health import build_merchant_health

    daily_df, merchants_df, triage_df = _build_synthetic_inputs()
    health = build_merchant_health(daily_df, merchants_df, triage_df)

    assert len(health) == len(merchants_df)
    assert HEALTH_COLUMNS.issubset(health.columns)

    scores = health["health_score"].to_numpy(dtype=float)
    assert np.isfinite(scores).all()
    assert ((scores >= 0.0) & (scores <= 100.0)).all()
    assert set(health["health_status"]).issubset({"healthy", "watch", "at_risk"})

    # Sorted by health_score ascending (most at-risk merchant first)
    assert health.iloc[0]["merchant_id"] == "MER-RISK"
    assert health.iloc[0]["health_status"] == "at_risk"
    assert health.iloc[-1]["merchant_id"] == "MER-CLEAN"
    assert health.iloc[-1]["health_status"] == "healthy"
    assert float(health.iloc[0]["health_score"]) < float(health.iloc[-1]["health_score"])
    assert int(health.iloc[0]["open_p1_count"]) == 5
    assert int(health.iloc[0]["anomaly_days_count"]) == 5
    assert health.iloc[0]["last_anomaly_date"] == "2026-11-13"
    assert health.iloc[0]["last_anomaly_type"] == "INTERRUPTION"


def test_portfolio_summary_computes_network_kpis_and_breakdowns() -> None:
    from satim.pipeline.health import build_merchant_health, build_portfolio_summary

    daily_df, merchants_df, triage_df = _build_synthetic_inputs()
    health = build_merchant_health(daily_df, merchants_df, triage_df)
    summary = build_portfolio_summary(daily_df, health, triage_df)

    # Must serialize cleanly to JSON
    encoded = json.dumps(summary)
    assert isinstance(encoded, str)

    assert set(summary) >= {
        "network_kpis",
        "daily_network_series",
        "category_breakdown",
        "anomaly_type_breakdown",
    }
    kpis = summary["network_kpis"]
    assert KPI_KEYS.issubset(kpis.keys())
    assert kpis["total_merchants"] == 3
    assert kpis["healthy_count"] + kpis["watch_count"] + kpis["at_risk_count"] == 3
    assert kpis["open_p1_incidents"] == 5
    assert kpis["test_anomaly_days"] == 7

    series = summary["daily_network_series"]
    assert len(series) == 25
    dates = [pt["date"] for pt in series]
    assert dates == sorted(dates)
    assert set(series[0]) >= {"date", "tx_count", "amount_sum", "reject_rate", "anomaly_count"}

    assert len(summary["category_breakdown"]) == 3
    anom_types = {row["anomaly_type"]: row["count"] for row in summary["anomaly_type_breakdown"]}
    assert anom_types == {"INTERRUPTION": 5, "DROP_VOLUME": 2}


def test_health_and_portfolio_are_deterministic_and_clean() -> None:
    from satim.pipeline.health import build_merchant_health, build_portfolio_summary

    daily_df, merchants_df, triage_df = _build_synthetic_inputs()
    h1 = build_merchant_health(daily_df, merchants_df, triage_df)
    h2 = build_merchant_health(daily_df, merchants_df, triage_df)
    pd.testing.assert_frame_equal(h1, h2)

    s1 = build_portfolio_summary(daily_df, h1, triage_df)
    s2 = build_portfolio_summary(daily_df, h2, triage_df)
    assert s1 == s2

    for col in ("merchant_id", "category", "value_tier", "health_status", "last_anomaly_type"):
        for val in h1[col].astype(str).tolist():
            assert assert_clean(val) == val
            assert not contains_pan(val)

    summary_text = json.dumps(s1)
    assert assert_clean(summary_text) == summary_text
    assert not contains_pan(summary_text)
    assert "masked_pan" not in summary_text
