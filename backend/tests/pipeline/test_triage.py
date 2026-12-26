from datetime import date

import numpy as np
import pandas as pd
import pytest

from satim.config import Settings, load_config
from satim.pipeline.privacy import contains_pan
from satim.wording import assert_clean

REQUIRED_COLUMNS = {
    "triage_id",
    "priority_score",
    "priority_band",
    "sla_hours",
    "status",
    "episode_id",
    "episode_length",
    "merchant_id",
    "date",
    "anomaly_type",
    "severity",
    "anomaly_score",
    "explanation_summary",
    "recommended_action",
}


def _merchants_df() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"merchant_id": "MER-HIGH", "category": "Supermarket & Grocery", "value_tier": "high"},
            {"merchant_id": "MER-MED", "category": "Fuel", "value_tier": "medium"},
            {"merchant_id": "MER-LOW", "category": "Pharmacy", "value_tier": "low"},
        ]
    )


def _scored_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "merchant_id": "MER-HIGH",
        "day": date(2026, 11, 3),
        "split": "test",
        "category": "Supermarket & Grocery",
        "pred_anomaly": 1,
        "anomaly_score": 0.94,
        "anomaly_type": "INTERRUPTION",
        "severity": "critical",
        "primary_signal": "s4_interruption",
        "sla_hours": 2,
        "playbook_title": "Service interruption",
        "explanation_summary": "0 transactions recorded against a usual 25 per day.",
        "recommended_action": "Check TPE terminal and gateway connectivity for this merchant.",
        "top_drivers_json": "[]",
    }
    row.update(overrides)
    return row


@pytest.fixture()
def cfg(settings: Settings) -> dict:
    return load_config("detection", settings)


def test_triage_ranks_critical_high_value_interruption_first(cfg: dict) -> None:
    from satim.pipeline.triage import build_triage_queue

    df = pd.DataFrame(
        [
            # High-value critical interruption
            _scored_row(
                merchant_id="MER-HIGH",
                day=date(2026, 11, 3),
                pred_anomaly=1,
                anomaly_score=0.94,
                anomaly_type="INTERRUPTION",
                severity="critical",
                sla_hours=2,
            ),
            # Low-value lower-severity volume drop
            _scored_row(
                merchant_id="MER-LOW",
                day=date(2026, 11, 4),
                category="Pharmacy",
                pred_anomaly=1,
                anomaly_score=0.65,
                anomaly_type="DROP_VOLUME",
                severity="low",
                primary_signal="s1_drop",
                sla_hours=8,
                playbook_title="Merchant activity drop",
                explanation_summary="Transactions fell to 4 against a usual 15 (-73%).",
                recommended_action="Contact merchant support to confirm terminal availability.",
            ),
            # Normal day -> must be excluded from triage queue
            _scored_row(
                merchant_id="MER-MED",
                day=date(2026, 11, 5),
                category="Fuel",
                pred_anomaly=0,
                anomaly_score=0.12,
                anomaly_type="NORMAL",
                severity="none",
                primary_signal="none",
                sla_hours=0,
                playbook_title="Normal operation",
                explanation_summary="Within normal operating range.",
                recommended_action="No action required.",
            ),
        ]
    )

    queue = build_triage_queue(df, _merchants_df(), cfg)

    assert len(queue) == 2
    assert REQUIRED_COLUMNS.issubset(queue.columns)
    assert "MER-MED" not in set(queue["merchant_id"])

    scores = queue["priority_score"].to_numpy(dtype=float)
    assert np.isfinite(scores).all()
    assert ((scores >= 0.0) & (scores <= 100.0)).all()
    assert set(queue["priority_band"]).issubset({"P1", "P2", "P3"})
    assert (queue["status"] == "open").all()

    # High-value critical INTERRUPTION must rank strictly first above low-value DROP_VOLUME
    assert queue.iloc[0]["merchant_id"] == "MER-HIGH"
    assert queue.iloc[0]["anomaly_type"] == "INTERRUPTION"
    assert queue.iloc[0]["priority_band"] == "P1"
    assert queue.iloc[1]["merchant_id"] == "MER-LOW"
    assert float(queue.iloc[0]["priority_score"]) > float(queue.iloc[1]["priority_score"])


def test_triage_groups_consecutive_days_into_episodes(cfg: dict) -> None:
    from satim.pipeline.triage import build_triage_queue

    df = pd.DataFrame(
        [
            _scored_row(merchant_id="MER-HIGH", day=date(2026, 11, 2)),
            _scored_row(merchant_id="MER-HIGH", day=date(2026, 11, 3)),
            _scored_row(merchant_id="MER-HIGH", day=date(2026, 11, 4)),
            # Separate episode after a 2-day gap
            _scored_row(merchant_id="MER-HIGH", day=date(2026, 11, 7)),
        ]
    )

    queue = build_triage_queue(df, _merchants_df(), cfg)

    first_ep = queue[queue["date"].isin(["2026-11-02", "2026-11-03", "2026-11-04"])]
    second_ep = queue[queue["date"] == "2026-11-07"]

    assert len(first_ep) == 3
    assert first_ep["episode_id"].nunique() == 1
    assert first_ep["episode_id"].iloc[0] == "EP-MER-HIGH-2026-11-02"
    assert (first_ep["episode_length"] == 3).all()

    assert len(second_ep) == 1
    assert second_ep["episode_id"].iloc[0] == "EP-MER-HIGH-2026-11-07"
    assert int(second_ep["episode_length"].iloc[0]) == 1


def test_triage_is_deterministic_and_clean(cfg: dict) -> None:
    from satim.pipeline.triage import build_triage_queue

    df = pd.DataFrame(
        [
            _scored_row(merchant_id="MER-HIGH", day=date(2026, 11, 2), anomaly_score=0.92),
            _scored_row(merchant_id="MER-HIGH", day=date(2026, 11, 3), anomaly_score=0.92),
            _scored_row(
                merchant_id="MER-LOW",
                day=date(2026, 11, 3),
                category="Pharmacy",
                anomaly_score=0.84,
                anomaly_type="SPIKE_DECLINED",
                severity="high",
                sla_hours=2,
                explanation_summary="Declined rate reached 55.0% against a usual 2.0%.",
                recommended_action="Inspect acquirer and switch decline codes.",
            ),
        ]
    )

    q1 = build_triage_queue(df, _merchants_df(), cfg)
    q2 = build_triage_queue(df, _merchants_df(), cfg)

    pd.testing.assert_frame_equal(q1, q2)
    assert "masked_pan" not in q1.columns

    for col in (
        "triage_id",
        "episode_id",
        "merchant_id",
        "anomaly_type",
        "severity",
        "priority_band",
        "status",
        "explanation_summary",
        "recommended_action",
    ):
        for val in q1[col].astype(str).tolist():
            assert assert_clean(val) == val
            assert not contains_pan(val)
