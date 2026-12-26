import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from satim.config import Settings
from satim.pipeline.privacy import contains_pan
from satim.wording import assert_clean, find_forbidden

SIGNALS = (
    "s1_drop",
    "s2_surge",
    "s3_reject",
    "s4_interruption",
    "s5_atypical",
    "s6_cancel",
    "s7_channel_shift",
    "s8_multivariate",
    "s9_peer_coldstart",
)

PLAYBOOK_TEXT_FIELDS = ("playbook_title", "recommended_action")


def _row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "merchant_id": "M001",
        "category": "Supermarket & Grocery",
        "day": date(2026, 10, 15),
        "is_holiday": False,
        "holiday_name": "",
        "baseline_source": "own",
        "has_activity": True,
        "tx_count": 60,
        "base_tx_count": 60.0,
        "amount_sum": 60000.0,
        "base_amount_sum": 60000.0,
        "avg_ticket": 1000.0,
        "base_avg_ticket": 1000.0,
        "reject_rate": 0.02,
        "base_reject_rate": 0.02,
        "cancel_rate": 0.01,
        "base_cancel_rate": 0.01,
        "max_gap_hours": 1,
        "base_active_hours": 13.0,
        "anomaly_score": 0.05,
        "pred_anomaly": 0,
        "primary_signal": "none",
        "anomaly_type": "NORMAL",
        "severity": "none",
    }
    for sig in SIGNALS:
        row[sig] = 0.0
    row.update(overrides)
    return row


def _anomalous_rows() -> list[dict[str, object]]:
    return [
        _row(
            day=date(2026, 10, 11),
            has_activity=False,
            tx_count=0,
            base_tx_count=40.0,
            amount_sum=0.0,
            avg_ticket=0.0,
            reject_rate=0.0,
            cancel_rate=0.0,
            max_gap_hours=15,
            s4_interruption=1.0,
            s1_drop=0.82,
            s8_multivariate=0.88,
            anomaly_score=0.94,
            pred_anomaly=1,
            primary_signal="s4_interruption",
            anomaly_type="INTERRUPTION",
            severity="critical",
        ),
        _row(
            day=date(2026, 10, 13),
            tx_count=30,
            reject_rate=0.55,
            base_reject_rate=0.02,
            s3_reject=0.99,
            s8_multivariate=0.85,
            anomaly_score=0.91,
            pred_anomaly=1,
            primary_signal="s3_reject",
            anomaly_type="SPIKE_DECLINED",
            severity="critical",
        ),
        _row(
            day=date(2026, 10, 12),
            tx_count=11,
            amount_sum=11000.0,
            s1_drop=0.93,
            s8_multivariate=0.72,
            anomaly_score=0.86,
            pred_anomaly=1,
            primary_signal="s1_drop",
            anomaly_type="DROP_VOLUME",
            severity="high",
        ),
        _row(
            day=date(2026, 10, 14),
            tx_count=192,
            amount_sum=192000.0,
            s2_surge=0.99,
            s6_cancel=0.40,
            s8_multivariate=0.80,
            anomaly_score=0.93,
            pred_anomaly=1,
            primary_signal="s2_surge",
            anomaly_type="ATYPICAL_SURGE",
            severity="critical",
        ),
    ]


@pytest.fixture()
def playbooks(settings: Settings) -> dict:
    from satim.pipeline.explain import load_playbooks

    return load_playbooks(Path(settings.config_dir) / "playbooks.yaml")


def test_explanation_is_grounded_and_wording_clean(playbooks: dict) -> None:
    from satim.pipeline.explain import explain_row

    expected_numbers = {
        "INTERRUPTION": ("0 transactions", "40"),
        "SPIKE_DECLINED": ("55.0%", "2.0%"),
        "DROP_VOLUME": ("11", "60"),
        "ATYPICAL_SURGE": ("192", "60"),
    }
    for row in _anomalous_rows():
        res = explain_row(row, playbooks)
        summary = res["explanation_summary"]
        observed_txt, baseline_txt = expected_numbers[str(row["anomaly_type"])]
        assert observed_txt in summary, (row["anomaly_type"], summary)
        assert baseline_txt in summary, (row["anomaly_type"], summary)
        assert assert_clean(summary) == summary
        assert assert_clean(res["recommended_action"]) == res["recommended_action"]
        assert not contains_pan(summary)
        assert not contains_pan(res["recommended_action"])


def test_explanation_returns_structured_drivers_and_playbook(playbooks: dict) -> None:
    from satim.pipeline.explain import attach_explanations

    df = pd.DataFrame([_row(), *_anomalous_rows()])
    out = attach_explanations(df, playbooks)

    for col in (
        "explanation_summary",
        "top_drivers_json",
        "recommended_action",
        "playbook_title",
        "sla_hours",
    ):
        assert col in out.columns, col
    assert len(out) == len(df)
    assert "explanation_summary" not in df.columns  # input is not mutated

    flagged = out[out["pred_anomaly"] == 1]
    for _, rec in flagged.iterrows():
        drivers = json.loads(rec["top_drivers_json"])
        assert isinstance(drivers, list)
        assert 1 <= len(drivers) <= 3
        for drv in drivers:
            assert set(drv) >= {"signal", "score", "metric", "observed", "baseline"}
            assert drv["signal"] in SIGNALS
            assert 0.0 <= float(drv["score"]) <= 1.0
        assert int(rec["sla_hours"]) in {2, 4, 8, 24}
        for field in PLAYBOOK_TEXT_FIELDS:
            assert find_forbidden(str(rec[field])) == []
            assert not contains_pan(str(rec[field]))

    by_type = dict(zip(flagged["anomaly_type"], flagged["sla_hours"], strict=True))
    assert by_type["INTERRUPTION"] <= by_type["DROP_VOLUME"]

    for _, pb in playbooks.items():
        texts = [pb["title"], pb["recommended_action"], *pb["checklist"]]
        assert 2 <= len(pb["checklist"]) <= 3
        for text in texts:
            assert find_forbidden(text) == []

    # Deterministic output
    again = attach_explanations(df, playbooks)
    assert out["explanation_summary"].tolist() == again["explanation_summary"].tolist()
    assert out["top_drivers_json"].tolist() == again["top_drivers_json"].tolist()


def test_normal_day_gets_neutral_summary(playbooks: dict) -> None:
    from satim.pipeline.explain import attach_explanations

    df = pd.DataFrame(
        [
            _row(),
            # Elevated signal but below the decision threshold -> still neutral
            _row(day=date(2026, 10, 16), s4_interruption=0.55, anomaly_score=0.40),
        ]
    )
    out = attach_explanations(df, playbooks)
    assert out["explanation_summary"].tolist() == ["Within normal operating range."] * 2
    assert out["recommended_action"].tolist() == ["No action required."] * 2
    assert out["sla_hours"].tolist() == [0, 0]
    assert out["top_drivers_json"].tolist() == ["[]", "[]"]


def test_cold_start_explanation_mentions_peer_benchmark(playbooks: dict) -> None:
    from satim.pipeline.explain import explain_row

    row = _row(
        merchant_id="M-NEW",
        day=date(2026, 11, 4),
        baseline_source="peer",
        tx_count=3,
        base_tx_count=14.0,
        s9_peer_coldstart=0.86,
        s8_multivariate=0.40,
        anomaly_score=0.84,
        pred_anomaly=1,
        primary_signal="s9_peer_coldstart",
        anomaly_type="COLD_START_DEVIATION",
        severity="high",
    )
    summary = explain_row(row, playbooks)["explanation_summary"]
    assert "peer" in summary.lower() or "category benchmark" in summary.lower()
    assert "3" in summary and "14" in summary
    assert find_forbidden(summary) == []

    holiday_row = {**_anomalous_rows()[0], "is_holiday": True, "holiday_name": "Revolution Day"}
    holiday_summary = explain_row(holiday_row, playbooks)["explanation_summary"]
    assert "holiday context" in holiday_summary.lower()
