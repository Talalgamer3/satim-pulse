from datetime import date, timedelta

import numpy as np
import pandas as pd

EXPECTED_COLUMNS = {
    "merchant_id",
    "date",
    "day_of_week",
    "is_weekend",
    "is_holiday",
    "expected_tx_count",
    "tx_lower",
    "tx_upper",
    "expected_amount_sum",
    "amount_lower",
    "amount_upper",
    "forecast_source",
}


def _make_history(
    merchant_id: str,
    category: str,
    n_days: int,
    end_day: date = date(2026, 11, 13),
    base_tx: float = 20.0,
    base_amt: float = 20000.0,
) -> list[dict[str, object]]:
    start = end_day - timedelta(days=n_days - 1)
    rows: list[dict[str, object]] = []
    for offset in range(n_days):
        cur = start + timedelta(days=offset)
        dow = cur.weekday()
        mult = 1.25 if dow in {4, 5} else 1.0
        tx_val = round(base_tx * mult + ((offset % 3) - 1))
        amt_val = round(base_amt * mult + ((offset % 3) - 1) * 800.0, 2)
        rows.append(
            {
                "merchant_id": merchant_id,
                "category": category,
                "day": cur,
                "dow": dow,
                "tx_count": int(tx_val),
                "amount_sum": float(amt_val),
                "pred_anomaly": 0,
            }
        )
    return rows


def _make_merchants() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"merchant_id": "MER-A", "category": "Grocery", "value_tier": "high"},
            {"merchant_id": "MER-B", "category": "Grocery", "value_tier": "medium"},
        ]
    )


def test_forecast_produces_7_days_per_merchant_with_valid_bounds() -> None:
    from satim.pipeline.forecast import build_merchant_forecasts

    end_day = date(2026, 11, 13)
    daily_df = pd.DataFrame(
        _make_history("MER-A", "Grocery", n_days=30, end_day=end_day, base_tx=25.0, base_amt=25000)
        + _make_history(
            "MER-B", "Grocery", n_days=30, end_day=end_day, base_tx=12.0, base_amt=12000
        )
    )
    merchants_df = _make_merchants()

    fc = build_merchant_forecasts(daily_df, merchants_df, horizon_days=7)

    assert len(fc) == 7 * len(merchants_df)
    assert EXPECTED_COLUMNS.issubset(fc.columns)

    expected_dates = [(end_day + timedelta(days=k)).isoformat() for k in range(1, 8)]
    for mid in ("MER-A", "MER-B"):
        sub = fc[fc["merchant_id"] == mid]
        assert sub["date"].tolist() == expected_dates
        assert (sub["forecast_source"] == "own_history").all()

    # Check Algerian weekend flag (Fri=4, Sat=5)
    assert (fc["is_weekend"] == fc["day_of_week"].isin([4, 5])).all()

    for col in (
        "expected_tx_count",
        "tx_lower",
        "tx_upper",
        "expected_amount_sum",
        "amount_lower",
        "amount_upper",
    ):
        vals = fc[col].to_numpy(dtype=float)
        assert np.isfinite(vals).all(), col
        assert (vals >= 0.0).all(), col

    assert (fc["tx_lower"] <= fc["expected_tx_count"]).all()
    assert (fc["expected_tx_count"] <= fc["tx_upper"]).all()
    assert (fc["amount_lower"] <= fc["expected_amount_sum"]).all()
    assert (fc["expected_amount_sum"] <= fc["amount_upper"]).all()
    assert (fc.loc[fc["expected_tx_count"] > 0, "tx_upper"] > fc["tx_lower"]).all()


def test_forecast_excludes_anomalous_days_from_normal_profile() -> None:
    from satim.pipeline.forecast import build_merchant_forecasts

    end_day = date(2026, 11, 13)
    clean_rows = _make_history("MER-A", "Grocery", n_days=28, end_day=end_day, base_tx=30.0)
    merchants_df = pd.DataFrame([{"merchant_id": "MER-A", "category": "Grocery"}])

    baseline_fc = build_merchant_forecasts(pd.DataFrame(clean_rows), merchants_df, horizon_days=7)

    # Inject severe 5-day zero-activity outage flagged as pred_anomaly == 1
    outage_rows = [dict(r) for r in clean_rows]
    for r in outage_rows[-5:]:
        r["tx_count"] = 0
        r["amount_sum"] = 0.0
        r["pred_anomaly"] = 1

    outage_fc = build_merchant_forecasts(pd.DataFrame(outage_rows), merchants_df, horizon_days=7)

    # Forecast must remain resilient (~30 tx/day) rather than collapsing toward 0
    assert float(outage_fc["expected_tx_count"].mean()) >= 25.0
    assert abs(
        float(outage_fc["expected_tx_count"].mean())
        - float(baseline_fc["expected_tx_count"].mean())
    ) <= 3.0


def test_forecast_handles_cold_start_merchant_via_peer_blend() -> None:
    from satim.pipeline.forecast import build_merchant_forecasts

    end_day = date(2026, 11, 13)
    rows = _make_history(
        "MER-A", "Pharmacy", n_days=30, end_day=end_day, base_tx=20.0, base_amt=30000.0
    ) + _make_history(
        "MER-NEW", "Pharmacy", n_days=6, end_day=end_day, base_tx=10.0, base_amt=15000.0
    )
    merchants_df = pd.DataFrame(
        [
            {"merchant_id": "MER-A", "category": "Pharmacy", "value_tier": "high"},
            {"merchant_id": "MER-NEW", "category": "Pharmacy", "value_tier": "low"},
        ]
    )

    fc = build_merchant_forecasts(pd.DataFrame(rows), merchants_df, horizon_days=7)
    new_fc = fc[fc["merchant_id"] == "MER-NEW"]
    assert len(new_fc) == 7
    assert (new_fc["forecast_source"] == "peer_blend").all()
    assert (new_fc["expected_tx_count"] > 5.0).all()
    assert (new_fc["expected_amount_sum"] > 5000.0).all()
    assert (new_fc["tx_upper"] > new_fc["tx_lower"]).all()


def test_forecast_is_deterministic() -> None:
    from satim.pipeline.forecast import build_merchant_forecasts

    end_day = date(2026, 11, 13)
    daily_df = pd.DataFrame(
        _make_history("MER-A", "Grocery", n_days=25, end_day=end_day)
        + _make_history("MER-B", "Grocery", n_days=8, end_day=end_day, base_tx=10.0)
    )
    merchants_df = _make_merchants()

    fc1 = build_merchant_forecasts(daily_df, merchants_df, horizon_days=7)
    fc2 = build_merchant_forecasts(daily_df, merchants_df, horizon_days=7)
    pd.testing.assert_frame_equal(fc1, fc2)
