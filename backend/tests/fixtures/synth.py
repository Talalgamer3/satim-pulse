"""Deterministic synthetic transaction dataset generator for unit tests ONLY.

Synthetic data generated here is strictly restricted to unit-test fixtures under
``backend/tests/fixtures/`` and must never be used for model training or official evaluation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Literal

import numpy as np
import pandas as pd

TX_COLUMNS: tuple[str, ...] = (
    "merchant_id",
    "masked_pan",
    "transaction_date",
    "amount",
    "payment_channel",
    "transaction_status",
    "merchant_category",
)

DEFAULT_DUPLICATE_KEYS: tuple[str, ...] = (
    "merchant_id",
    "masked_pan",
    "transaction_date",
    "amount",
    "payment_channel",
    "transaction_status",
)

STATUSES: tuple[str, ...] = (
    "approved",
    "rejected_technical",
    "rejected_insufficient_funds",
    "cancelled",
)
CHANNELS: tuple[str, ...] = ("POS", "ECOM", "MOBILE")
CATEGORIES: tuple[str, ...] = ("Fuel", "Grocery", "Telecom")
ACTIVE_HOURS: tuple[int, ...] = tuple(range(8, 23))
HOUR_WEIGHTS: np.ndarray = np.array(
    [0.03, 0.05, 0.07, 0.09, 0.10, 0.09, 0.08, 0.08, 0.09, 0.09, 0.08, 0.06, 0.04, 0.03, 0.02],
    dtype=float,
)
CHANNEL_PROBS: np.ndarray = np.array([0.50, 0.30, 0.20], dtype=float)
NORMAL_STATUS_PROBS: np.ndarray = np.array([0.93, 0.03, 0.02, 0.02], dtype=float)

TRAIN_END_DATE = date(2026, 10, 24)
TEST_START_DATE = date(2026, 10, 25)
ALGERIAN_WEEKEND = frozenset({4, 5})  # Friday=4, Saturday=5

InjectionKind = Literal[
    "drop",
    "surge",
    "reject",
    "interruption",
    "cancel",
    "channel_outage",
    "new_merchant",
]


@dataclass(frozen=True)
class Injection:
    """Specification for a synthetic operational pattern injected into test fixtures."""

    kind: InjectionKind
    merchant_ids: list[str]
    days: list[date]
    channel: str | None = None

    @property
    def keys(self) -> list[tuple[str, date]]:
        """Return ``(merchant_id, day)`` pairs covered by this injection."""
        return [(merchant_id, day) for merchant_id in self.merchant_ids for day in self.days]


def _date_range(start: date, n_days: int) -> list[date]:
    return [start + timedelta(days=offset) for offset in range(n_days)]


def _pick_workdays(days: list[date], start_offset: int, count: int) -> list[date]:
    candidates = [d for d in days[start_offset:] if d.weekday() not in ALGERIAN_WEEKEND]
    if len(candidates) < count:
        candidates = days[max(0, len(days) - count) :]
    return candidates[:count]


def default_injections(
    n_merchants: int = 6,
    train_days: int = 35,
    test_days: int = 10,
) -> list[Injection]:
    """Build default test injections covering all 7 anomaly kinds once."""
    train_start = TRAIN_END_DATE - timedelta(days=train_days - 1)
    train_dates = _date_range(train_start, train_days)
    test_dates = _date_range(TEST_START_DATE, test_days)
    base_merchants = [f"M{i:03d}" for i in range(1, n_merchants + 1)]
    mid = max(1, train_days // 2)
    workdays = _pick_workdays(train_dates, mid, 10)

    def m_at(idx: int) -> str:
        return base_merchants[idx % len(base_merchants)]

    outage_merchants = base_merchants[: min(3, len(base_merchants))]
    test_workdays = _pick_workdays(test_dates, min(3, max(0, test_days - 1)), 1)
    outage_day = test_workdays[0] if test_workdays else test_dates[0]
    new_merchant_id = f"M{n_merchants + 1:03d}"
    new_start_idx = min(2, max(0, test_days - 1))

    return [
        Injection(kind="drop", merchant_ids=[m_at(0)], days=workdays[0:2]),
        Injection(kind="surge", merchant_ids=[m_at(1)], days=workdays[2:4]),
        Injection(kind="reject", merchant_ids=[m_at(2)], days=workdays[4:6]),
        Injection(kind="interruption", merchant_ids=[m_at(3)], days=workdays[6:7]),
        Injection(kind="cancel", merchant_ids=[m_at(4)], days=workdays[7:9]),
        Injection(
            kind="channel_outage",
            merchant_ids=outage_merchants,
            days=[outage_day],
            channel="POS",
        ),
        Injection(
            kind="new_merchant",
            merchant_ids=[new_merchant_id],
            days=test_dates[new_start_idx:],
        ),
    ]


def _make_card_pool(rng: np.random.Generator, size: int = 60) -> list[str]:
    prefixes = rng.integers(4000, 6000, size=size)
    suffixes = rng.integers(1000, 9999, size=size)
    return [f"{int(p):04d}********{int(s):04d}" for p, s in zip(prefixes, suffixes, strict=True)]


def _day_parameters(
    base_lambda: float,
    day: date,
    inj: Injection | None,
) -> tuple[float, tuple[int, ...], np.ndarray, np.ndarray, np.ndarray, float]:
    lam = base_lambda * (0.45 if day.weekday() in ALGERIAN_WEEKEND else 1.0)
    hours = ACTIVE_HOURS
    hour_probs = HOUR_WEIGHTS.copy()
    chan_probs = CHANNEL_PROBS.copy()
    status_probs = NORMAL_STATUS_PROBS.copy()
    amount_scale = 1.0

    if inj is None:
        return lam, hours, hour_probs, chan_probs, status_probs, amount_scale

    if inj.kind == "drop":
        lam = max(3.0, lam * 0.08)
    elif inj.kind == "surge":
        lam = lam * 3.5
        amount_scale = 1.8
    elif inj.kind == "reject":
        status_probs = np.array([0.50, 0.43, 0.05, 0.02], dtype=float)
    elif inj.kind == "interruption":
        # 9 consecutive silent hours (10:00..18:59) with morning and evening activity.
        hours = (8, 9, 19, 20, 21, 22)
        hour_probs = np.array([0.20, 0.20, 0.20, 0.15, 0.15, 0.10], dtype=float)
        lam = max(8.0, lam * 0.35)
    elif inj.kind == "cancel":
        status_probs = np.array([0.58, 0.03, 0.02, 0.37], dtype=float)
    elif inj.kind == "channel_outage":
        target = inj.channel or "POS"
        if target in CHANNELS:
            idx = CHANNELS.index(target)
            lost_share = float(chan_probs[idx])
            chan_probs[idx] = 0.0
            chan_probs = chan_probs / chan_probs.sum()
            lam = max(5.0, lam * (1.0 - lost_share))
    elif inj.kind == "new_merchant":
        lam = max(12.0, lam * 0.55)

    return lam, hours, hour_probs, chan_probs, status_probs, amount_scale


def _generate_merchant_day_rows(
    rng: np.random.Generator,
    merchant_id: str,
    category: str,
    card_pool: list[str],
    day: date,
    base_lambda: float,
    inj: Injection | None,
) -> list[dict[str, object]]:
    lam, hours, hour_probs, chan_probs, status_probs, amount_scale = _day_parameters(
        base_lambda, day, inj
    )
    n_tx = max(1, int(rng.poisson(lam)))
    chosen_hours = rng.choice(hours, size=n_tx, p=hour_probs)
    minutes = rng.integers(0, 60, size=n_tx)
    seconds = rng.integers(0, 60, size=n_tx)
    channels = rng.choice(CHANNELS, size=n_tx, p=chan_probs)
    statuses = rng.choice(STATUSES, size=n_tx, p=status_probs)
    pans = rng.choice(card_pool, size=n_tx)
    raw_amounts = rng.lognormal(mean=7.5, sigma=0.55, size=n_tx) * amount_scale
    amounts = np.round(np.clip(raw_amounts, 10.0, None), 2)

    day_str = day.isoformat()
    seen_keys: set[tuple[object, ...]] = set()
    rows: list[dict[str, object]] = []
    for i in range(n_tx):
        sec = int(seconds[i])
        ts_str = f"{day_str} {int(chosen_hours[i]):02d}:{int(minutes[i]):02d}:{sec:02d}"
        amt = float(amounts[i])
        key = (merchant_id, str(pans[i]), ts_str, amt, str(channels[i]), str(statuses[i]))
        while key in seen_keys:
            sec = (sec + 1) % 60
            amt = round(amt + 0.01, 2)
            ts_str = f"{day_str} {int(chosen_hours[i]):02d}:{int(minutes[i]):02d}:{sec:02d}"
            key = (merchant_id, str(pans[i]), ts_str, amt, str(channels[i]), str(statuses[i]))
        seen_keys.add(key)
        rows.append(
            {
                "merchant_id": merchant_id,
                "masked_pan": str(pans[i]),
                "transaction_date": ts_str,
                "amount": amt,
                "payment_channel": str(channels[i]),
                "transaction_status": str(statuses[i]),
                "merchant_category": category,
            }
        )
    return rows


def _inject_dirty_train_rows(train_rows: list[dict[str, object]], sample_day: date) -> None:
    approved_indices = [
        idx for idx, row in enumerate(train_rows) if row["transaction_status"] == "approved"
    ]
    if len(approved_indices) >= 2:
        train_rows[approved_indices[0]]["transaction_status"] = "APPROVED"
        train_rows[approved_indices[1]]["transaction_status"] = "approved "

    # 3 exact duplicates chosen from clean rows untouched above.
    dup_start = max(approved_indices[1] + 1, 5) if len(approved_indices) >= 2 else 0
    for offset in range(3):
        train_rows.append(dict(train_rows[dup_start + offset]))

    base_row = dict(train_rows[dup_start + 3])
    day_str = sample_day.isoformat()
    # 2 unparseable dates
    train_rows.append({**base_row, "transaction_date": "not-a-date", "amount": 111.11})
    train_rows.append({**base_row, "transaction_date": "2026-99-99 25:61:00", "amount": 112.22})
    # 2 negative amounts
    train_rows.append({**base_row, "transaction_date": f"{day_str} 09:01:01", "amount": -150.0})
    train_rows.append({**base_row, "transaction_date": f"{day_str} 09:02:02", "amount": -42.5})
    # 1 missing merchant_id
    train_rows.append(
        {
            **base_row,
            "merchant_id": "",
            "transaction_date": f"{day_str} 09:03:03",
            "amount": 250.0,
        }
    )


def _build_split_rows(
    rng: np.random.Generator,
    merchants: list[str],
    days: list[date],
    categories: dict[str, str],
    card_pools: dict[str, list[str]],
    lambdas: dict[str, float],
    inj_map: dict[tuple[str, date], Injection],
    new_merchant_first_day: dict[str, date],
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for merchant_id in merchants:
        first_day = new_merchant_first_day.get(merchant_id)
        for day in days:
            if first_day is not None and day < first_day:
                continue
            rows.extend(
                _generate_merchant_day_rows(
                    rng=rng,
                    merchant_id=merchant_id,
                    category=categories[merchant_id],
                    card_pool=card_pools[merchant_id],
                    day=day,
                    base_lambda=lambdas[merchant_id],
                    inj=inj_map.get((merchant_id, day)),
                )
            )
    return rows


def make_raw_dataset(
    out_dir: Path,
    n_merchants: int = 6,
    train_days: int = 35,
    test_days: int = 10,
    seed: int = 0,
    injections: list[Injection] | None = None,
) -> Path:
    """Write the four official-format CSV files with synthetic test data into ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)

    train_start = TRAIN_END_DATE - timedelta(days=train_days - 1)
    train_dates = _date_range(train_start, train_days)
    test_dates = _date_range(TEST_START_DATE, test_days)
    active_injections = (
        default_injections(n_merchants=n_merchants, train_days=train_days, test_days=test_days)
        if injections is None
        else injections
    )

    base_merchants = [f"M{i:03d}" for i in range(1, n_merchants + 1)]
    new_merchant_first_day: dict[str, date] = {}
    inj_map: dict[tuple[str, date], Injection] = {}
    for inj in active_injections:
        if inj.kind == "new_merchant":
            first_day = min(inj.days)
            for mid in inj.merchant_ids:
                new_merchant_first_day[mid] = first_day
        for key in inj.keys:
            inj_map[key] = inj

    all_merchants = list(dict.fromkeys([*base_merchants, *new_merchant_first_day.keys()]))
    categories = {m: CATEGORIES[idx % len(CATEGORIES)] for idx, m in enumerate(all_merchants)}
    card_pools = {m: _make_card_pool(rng) for m in all_merchants}
    lambdas = {m: 55.0 + (idx % 3) * 10.0 for idx, m in enumerate(all_merchants)}

    train_rows = _build_split_rows(
        rng, base_merchants, train_dates, categories, card_pools, lambdas, inj_map, {}
    )
    _inject_dirty_train_rows(train_rows, sample_day=train_dates[min(2, len(train_dates) - 1)])

    test_rows = _build_split_rows(
        rng,
        all_merchants,
        test_dates,
        categories,
        card_pools,
        lambdas,
        inj_map,
        new_merchant_first_day,
    )
    # Include one out-of-window row in test so cleaning window enforcement is testable.
    if test_rows:
        before_test = (TEST_START_DATE - timedelta(days=5)).isoformat()
        test_rows.append(
            {**dict(test_rows[0]), "transaction_date": f"{before_test} 12:00:00", "amount": 99.99}
        )

    label_rows = [
        {
            "merchant_id": m,
            "date": d.isoformat(),
            "is_anomaly": 1 if (m, d) in inj_map else 0,
            "anomaly_type": inj_map[(m, d)].kind if (m, d) in inj_map else "",
        }
        for m in base_merchants
        for d in train_dates
    ]

    template_rows = [
        {"merchant_id": m, "date": d.isoformat(), "is_anomaly": "", "anomaly_score": ""}
        for m in all_merchants
        for d in test_dates
        if m not in new_merchant_first_day or d >= new_merchant_first_day[m]
    ]

    pd.DataFrame(train_rows, columns=list(TX_COLUMNS)).to_csv(
        out_dir / "X_train_transactions.csv", index=False, lineterminator="\n"
    )
    pd.DataFrame(test_rows, columns=list(TX_COLUMNS)).to_csv(
        out_dir / "X_test_transactions.csv", index=False, lineterminator="\n"
    )
    pd.DataFrame(label_rows).to_csv(
        out_dir / "y_train_labels.csv", index=False, lineterminator="\n"
    )
    pd.DataFrame(template_rows).to_csv(
        out_dir / "y_pred_template.csv", index=False, lineterminator="\n"
    )
    return out_dir
