import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from satim.api.main import create_app
from satim.pipeline.privacy import contains_pan
from satim.pipeline.run import run_pipeline
from satim.storage.repository import ArtifactRepository
from satim.wording import assert_clean
from tests.fixtures.synth import make_raw_dataset

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


@pytest.fixture(scope="module")
def processed_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base = tmp_path_factory.mktemp("api_triage")
    raw_dir = make_raw_dataset(base / "raw")
    cfg_dir = base / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    for src in (REPO_ROOT / "config").iterdir():
        if src.is_file():
            shutil.copy2(src, cfg_dir / src.name)
    shutil.copy2(FIXTURES_DIR / "cleaning_test.yaml", cfg_dir / "cleaning.yaml")

    proc = base / "processed"
    run_pipeline(
        raw_dir=raw_dir,
        processed_dir=proc,
        outputs_dir=base / "outputs",
        config_dir=cfg_dir,
        pan_secret="test-secret",
    )
    return proc


@pytest.fixture()
def api_client(processed_dir: Path, tmp_path: Path) -> TestClient:
    repo = ArtifactRepository(
        processed_dir=processed_dir,
        state_db_path=tmp_path / "operator_state.db",
    )
    return TestClient(create_app(repository=repo))


def _assert_response_clean(resp_text: str) -> None:
    assert assert_clean(resp_text) == resp_text
    assert not contains_pan(resp_text)
    assert "masked_pan" not in resp_text


def test_list_triage_supports_filters(api_client: TestClient) -> None:
    resp = api_client.get("/api/triage")
    assert resp.status_code == 200
    _assert_response_clean(resp.text)

    body = resp.json()
    items = body["items"]
    assert body["total"] == len(items)
    assert body["total"] > 0
    assert set(body["counts"]) == {"P1", "P2", "P3"}
    assert sum(body["counts"].values()) == body["total"]

    first = items[0]
    r_band = api_client.get("/api/triage", params={"priority_band": first["priority_band"]})
    assert r_band.status_code == 200
    _assert_response_clean(r_band.text)
    assert all(x["priority_band"] == first["priority_band"] for x in r_band.json()["items"])

    r_status = api_client.get("/api/triage", params={"status": "open"})
    assert r_status.status_code == 200
    assert r_status.json()["total"] == body["total"]

    r_type = api_client.get("/api/triage", params={"anomaly_type": first["anomaly_type"]})
    assert r_type.status_code == 200
    assert all(x["anomaly_type"] == first["anomaly_type"] for x in r_type.json()["items"])

    r_split = api_client.get("/api/triage", params={"split": first["split"]})
    assert r_split.status_code == 200
    assert all(x["split"] == first["split"] for x in r_split.json()["items"])

    # Empty filter combination returns 200 OK cleanly
    r_empty = api_client.get("/api/triage", params={"status": "resolved"})
    assert r_empty.status_code == 200
    assert r_empty.json()["total"] == 0
    assert r_empty.json()["items"] == []


def test_patch_triage_updates_status_and_writes_audit_log(api_client: TestClient) -> None:
    items = api_client.get("/api/triage").json()["items"]
    target_id = items[0]["triage_id"]

    patch_resp = api_client.patch(
        f"/api/triage/{target_id}",
        json={
            "status": "acknowledged",
            "assignee": "ops_amina",
            "note": "Verified TPE heartbeat with acquiring bank",
        },
    )
    assert patch_resp.status_code == 200
    _assert_response_clean(patch_resp.text)

    updated = patch_resp.json()
    assert updated["triage_id"] == target_id
    assert updated["status"] == "acknowledged"
    assert updated["assignee"] == "ops_amina"
    assert updated["note"] == "Verified TPE heartbeat with acquiring bank"
    assert updated["updated_at"]

    listed = api_client.get("/api/triage", params={"status": "acknowledged"})
    assert listed.status_code == 200
    _assert_response_clean(listed.text)
    assert [x["triage_id"] for x in listed.json()["items"]] == [target_id]

    audit_resp = api_client.get("/api/audit-log", params={"triage_id": target_id})
    assert audit_resp.status_code == 200
    _assert_response_clean(audit_resp.text)
    audit_body = audit_resp.json()
    assert audit_body["total"] == 1
    assert audit_body["items"][0]["triage_id"] == target_id
    assert audit_body["items"][0]["old_status"] == "open"
    assert audit_body["items"][0]["new_status"] == "acknowledged"
    assert audit_body["items"][0]["assignee"] == "ops_amina"


def test_patch_triage_unknown_id_returns_404(api_client: TestClient) -> None:
    resp = api_client.patch(
        "/api/triage/TRG-UNKNOWN",
        json={"status": "acknowledged", "assignee": "ops_amina"},
    )
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("application/problem+json")
    assert resp.headers.get("X-Request-ID")
    assert "TRG-UNKNOWN" in resp.json()["detail"]
    _assert_response_clean(resp.text)


def test_patch_triage_rejects_invalid_status_or_forbidden_wording(api_client: TestClient) -> None:
    target_id = api_client.get("/api/triage").json()["items"][0]["triage_id"]

    # Invalid status -> 422 application/problem+json
    r_bad_status = api_client.patch(
        f"/api/triage/{target_id}",
        json={"status": "closed"},
    )
    assert r_bad_status.status_code == 422
    assert r_bad_status.headers["content-type"].startswith("application/problem+json")
    _assert_response_clean(r_bad_status.text)

    # Forbidden wording in note -> 422 application/problem+json, never echoed back
    r_bad_word = api_client.patch(
        f"/api/triage/{target_id}",
        json={"status": "acknowledged", "note": "Possible fraude on this terminal"},
    )
    assert r_bad_word.status_code == 422
    assert r_bad_word.headers["content-type"].startswith("application/problem+json")
    _assert_response_clean(r_bad_word.text)

    # PAN-like string in note -> 422 application/problem+json, never echoed back
    r_pan = api_client.patch(
        f"/api/triage/{target_id}",
        json={"status": "in_progress", "note": "Card 4532 12** **** 8910 declined"},
    )
    assert r_pan.status_code == 422
    assert r_pan.headers["content-type"].startswith("application/problem+json")
    _assert_response_clean(r_pan.text)

    # State and audit log must remain untouched
    after = api_client.get("/api/triage", params={"status": "open"}).json()["items"]
    assert any(x["triage_id"] == target_id for x in after)
    assert api_client.get("/api/audit-log", params={"triage_id": target_id}).json()["total"] == 0
