import json
from pathlib import Path

import pytest

from satim.config import Settings
from satim.pipeline.privacy import contains_pan
from satim.pipeline.run import run_pipeline
from satim.wording import WordingViolation, assert_clean


@pytest.fixture()
def synthetic_paths(settings: Settings, raw_dir: Path, tmp_path: Path) -> dict[str, Path]:
    return {
        "raw_dir": raw_dir,
        "config_dir": Path(settings.config_dir),
        "processed_dir": tmp_path / "processed",
        "outputs_dir": tmp_path / "outputs",
        "state_db_path": tmp_path / "processed" / "app_state.sqlite",
    }


def test_state_store_persists_triage_status_and_notes(tmp_path: Path) -> None:
    from satim.storage.state import OperatorStateStore

    db_path = tmp_path / "state.db"
    store = OperatorStateStore(db_path)

    updated = store.update_triage(
        triage_id="TRG-MER-2729-2026-11-05",
        status="acknowledged",
        assignee="ops_amina",
        note="Checked TPE heartbeat; awaiting acquirer response",
    )
    assert updated["triage_id"] == "TRG-MER-2729-2026-11-05"
    assert updated["status"] == "acknowledged"
    assert updated["assignee"] == "ops_amina"
    assert updated["note"] == "Checked TPE heartbeat; awaiting acquirer response"
    assert updated["updated_at"]

    # Re-open in a fresh instance to verify SQLite durability
    reopened = OperatorStateStore(db_path)
    states = reopened.get_all_states()
    assert "TRG-MER-2729-2026-11-05" in states
    saved = states["TRG-MER-2729-2026-11-05"]
    assert saved["status"] == "acknowledged"
    assert saved["assignee"] == "ops_amina"
    assert saved["note"] == "Checked TPE heartbeat; awaiting acquirer response"

    logs = reopened.get_audit_log(triage_id="TRG-MER-2729-2026-11-05")
    assert len(logs) == 1
    assert logs[0]["triage_id"] == "TRG-MER-2729-2026-11-05"
    assert logs[0]["old_status"] == "open"
    assert logs[0]["new_status"] == "acknowledged"
    assert logs[0]["assignee"] == "ops_amina"
    assert logs[0]["note"] == "Checked TPE heartbeat; awaiting acquirer response"


def test_state_store_rejects_invalid_status_and_forbidden_wording(tmp_path: Path) -> None:
    from satim.storage.state import OperatorStateStore

    store = OperatorStateStore(tmp_path / "state.db")

    for bad_status in ("closed", "deleted", "pending", ""):
        with pytest.raises(ValueError):
            store.update_triage("TRG-MER-1000-2026-11-05", status=bad_status)

    with pytest.raises(WordingViolation):
        store.update_triage(
            "TRG-MER-1000-2026-11-05",
            status="acknowledged",
            note="Possible fraude on terminal",
        )

    with pytest.raises(WordingViolation):
        store.update_triage(
            "TRG-MER-1000-2026-11-05",
            status="acknowledged",
            assignee="fraud_team",
        )

    for pan_note in (
        "Investigating card 4532 12** **** 8910",
        "Customer PAN 4532123456789012 declined",
    ):
        with pytest.raises(ValueError):
            store.update_triage(
                "TRG-MER-1000-2026-11-05",
                status="in_progress",
                note=pan_note,
            )

    assert store.get_all_states() == {}
    assert store.get_audit_log() == []


def test_artifact_repository_loads_processed_outputs(synthetic_paths: dict[str, Path]) -> None:
    from satim.storage.repository import ArtifactRepository

    run_pipeline(
        raw_dir=synthetic_paths["raw_dir"],
        processed_dir=synthetic_paths["processed_dir"],
        outputs_dir=synthetic_paths["outputs_dir"],
        config_dir=synthetic_paths["config_dir"],
    )

    repo = ArtifactRepository(
        processed_dir=synthetic_paths["processed_dir"],
        state_db_path=synthetic_paths["state_db_path"],
    )

    run_summary = repo.get_run_summary()
    portfolio = repo.get_portfolio_summary()
    comparison = repo.get_model_comparison()
    merchants = repo.list_merchants()
    triage = repo.list_triage_queue()

    assert run_summary["wording_clean"] is True
    assert portfolio["network_kpis"]["total_merchants"] == len(merchants)
    assert len(merchants) > 0
    assert "models" in comparison and len(comparison["models"]) == 3

    first_mid = merchants[0]["merchant_id"]
    detail = repo.get_merchant_detail(first_mid)
    assert detail is not None
    assert set(detail) >= {
        "profile",
        "health",
        "daily_series",
        "hourly_series",
        "anomalies",
        "forecasts",
    }
    assert repo.get_merchant_detail("MER-NONEXISTENT") is None

    forecasts = repo.get_forecasts(first_mid)
    assert len(forecasts) == 7
    assert all(row["merchant_id"] == first_mid for row in forecasts)

    # Empty filter combinations return empty lists cleanly
    assert repo.list_merchants(category="NonExistentCategory") == []
    assert repo.list_triage_queue(status="resolved") == []

    # Overlay operator state onto triage items
    assert len(triage) > 0
    target_id = triage[0]["triage_id"]
    updated = repo.update_triage_item(
        target_id,
        status="acknowledged",
        assignee="ops_karim",
        note="Verified terminal connectivity with acquiring bank",
    )
    assert updated["status"] == "acknowledged"
    assert updated["assignee"] == "ops_karim"

    acked = repo.list_triage_queue(status="acknowledged")
    assert len(acked) == 1
    assert acked[0]["triage_id"] == target_id
    assert acked[0]["note"] == "Verified terminal connectivity with acquiring bank"

    audit = repo.get_audit_log(triage_id=target_id)
    assert len(audit) == 1
    assert audit[0]["new_status"] == "acknowledged"

    # All returned payloads are JSON-serializable, wording-clean, and PAN-free
    blob = json.dumps(
        {
            "run_summary": run_summary,
            "portfolio": portfolio,
            "comparison": comparison,
            "merchants": merchants,
            "detail": detail,
            "triage": acked,
            "forecasts": forecasts,
            "audit": audit,
        }
    )
    assert assert_clean(blob) == blob
    assert not contains_pan(blob)
    assert "masked_pan" not in blob
