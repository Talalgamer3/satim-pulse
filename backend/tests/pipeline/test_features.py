from datetime import date, datetime, timedelta

import pandas as pd
import pytest


def _make_tx(
    merchant_id: str = "M001",
    day: date = date(2026, 10, 5),
    hours: list[int] | None = None,
    statuses: list[str] | None = None,
    channels: list[str] | None = None,
    amounts: list[float] | None = None,
) -> pd.DataFrame:
    n = max(
        len(hours) if hours is not None else 0,
        len(statuses) if statuses is not None else 0,
        len(channels) if channels is not None else 0,
        len(amounts) if amounts is not None else 0,
        1,
    )
    hrs = hours if hours is not None else [10 + (i % 8) for i in range(n)]
    sts = statuses if statuses is not None else ["approved"] * n
    chs = channels if channels is not None else ["POS"] * n
    amts = amounts if amounts is not None else [1000.0] * n

    rows = []
    for idx in range(n):
        h = int(hrs[idx])
        st_grp = sts[idx]
        rows.append(
            {
                "tx_id": idx,
                "merchant_id": merchant_id,
                "card_ref": f"card{idx:08d}",
                "ts": datetime(day.year, day.month, day.day, h, idx % 60, 0),
                "day": day,
                "hour": h,
                "amount": float(amts[idx]),
                "channel": chs[idx],
                "status": st_grp,
                "status_group": st_grp,
                "category": "Fuel",
                "split": "train",
                "source_row": idx,
            }
        )
    return pd.DataFrame(rows)


def _grid_of(days: list[date], merchant_id: str = "M001") -> pd.DataFrame:
    return pd.DataFrame(
        [{"merchant_id": merchant_id, "day": d, "split": "train"} for d in sorted(days)]
    )


def test_reject_rate() -> None:
    from satim.pipeline.features import build_daily_features, build_hourly

    tx = _make_tx(statuses=["approved"] * 8 + ["rejected"] * 2)
    daily = build_daily_features(tx, _grid_of([date(2026, 10, 5)]), build_hourly(tx))
    assert daily["reject_rate"].iloc[0] == pytest.approx(0.2)
    assert int(daily["tx_count"].iloc[0]) == 10
    assert int(daily["approved_count"].iloc[0]) == 8
    assert daily["amount_sum"].iloc[0] == pytest.approx(8000.0)
    assert daily["avg_ticket"].iloc[0] == pytest.approx(1000.0)


def test_zero_activity_row_has_zeros() -> None:
    from satim.pipeline.features import build_daily_features, build_hourly

    tx = _make_tx(day=date(2026, 10, 5), hours=[9, 12, 15])
    grid = _grid_of([date(2026, 10, 5), date(2026, 10, 6)])
    daily = build_daily_features(
        tx, grid, build_hourly(tx), channels=["POS", "ECOM", "MOBILE"]
    )

    silent = daily.loc[daily["day"] == date(2026, 10, 6)].iloc[0]
    assert int(silent["tx_count"]) == 0
    assert int(silent["approved_count"]) == 0
    assert float(silent["amount_sum"]) == 0.0
    assert float(silent["reject_rate"]) == 0.0
    assert float(silent["cancel_rate"]) == 0.0
    assert float(silent["avg_ticket"]) == 0.0
    assert int(silent["unique_cards"]) == 0
    assert int(silent["active_hours"]) == 0
    assert int(silent["first_hour"]) == -1
    assert int(silent["last_hour"]) == -1
    assert bool(silent["has_activity"]) is False
    # Default active window is 08..22 inclusive -> 15 hours
    assert int(silent["max_gap_hours"]) == 15


def test_max_gap_detects_midday_outage() -> None:
    from satim.pipeline.features import build_daily_features, build_hourly

    # Active at 8..10 and 16..21 -> silent hours 11..15 (5 hours) inside default 08..22 window.
    tx = _make_tx(hours=[8, 9, 10, 16, 17, 18, 19, 20, 21])
    daily = build_daily_features(tx, _grid_of([date(2026, 10, 5)]), build_hourly(tx))
    assert int(daily["max_gap_hours"].iloc[0]) == 5


def test_channel_shares_sum_to_one_on_active_days() -> None:
    from satim.pipeline.features import build_daily_features, build_hourly

    tx = _make_tx(
        day=date(2026, 10, 5),
        channels=["POS", "POS", "ECOM", "MOBILE"],
    )
    grid = _grid_of([date(2026, 10, 5), date(2026, 10, 6)])
    channels = ["POS", "ECOM", "MOBILE"]
    daily = build_daily_features(tx, grid, build_hourly(tx), channels=channels)

    share_cols = [f"share_{ch}" for ch in channels]
    assert all(col in daily.columns for col in share_cols)

    active_row = daily.loc[daily["day"] == date(2026, 10, 5), share_cols].iloc[0]
    assert float(active_row.sum()) == pytest.approx(1.0)
    assert float(active_row["share_POS"]) == pytest.approx(0.5)
    assert float(active_row["share_ECOM"]) == pytest.approx(0.25)
    assert float(active_row["share_MOBILE"]) == pytest.approx(0.25)

    silent_row = daily.loc[daily["day"] == date(2026, 10, 6), share_cols].iloc[0]
    assert (silent_row == 0.0).all()


def test_max_gap_past_only_no_lookahead() -> None:
    from satim.pipeline.features import build_daily_features, build_hourly

    start = date(2026, 9, 1)
    days = [start + timedelta(days=i) for i in range(12)]
    # First 10 days active strictly 10..18; day 10 silent; day 11 active 0..23
    frames = [_make_tx(day=days[i], hours=list(range(10, 19))) for i in range(10)]
    frames.append(_make_tx(day=days[11], hours=list(range(0, 24))))
    tx_full = pd.concat(frames, ignore_index=True)
    tx_cut = pd.concat(frames[:-1], ignore_index=True)

    full = build_daily_features(tx_full, _grid_of(days), build_hourly(tx_full))
    cut = build_daily_features(tx_cut, _grid_of(days[:11]), build_hourly(tx_cut))

    gap_full = int(full.loc[full["day"] == days[10], "max_gap_hours"].iloc[0])
    gap_cut = int(cut.loc[cut["day"] == days[10], "max_gap_hours"].iloc[0])
    assert gap_full == 9  # learned 10..18 inclusive = 9 hours
    assert gap_full == gap_cut
