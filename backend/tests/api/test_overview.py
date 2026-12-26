import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from satim.pipeline.privacy import contains_pan
from satim.pipeline.run import run_pipeline
from satim.storage.repository import ArtifactRepository
from satim.wording import assert_clean
from tests.fixtures.synth import make_raw_dataset

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


@pytest.fixture(scope="module")
def api_client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    from satim.api.main import create_app

    base = tmp_path_factory.mktemp("api_overview")
    raw_dir = make_raw_dataset(base / "raw")
    cfg_dir = base / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    for src in (REPO_ROOT / "config").iterdir():
        if src.is_file():
            shutil.copy2(src, cfg_dir / src.name)
    shutil.copy2(FIXTURES_DIR / "cleaning_test.yaml", cfg_dir / "cleaning.yaml")

    processed_dir = base / "processed"
    outputs_dir = base / "outputs"
    run_pipeline(
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        outputs_dir=outputs_dir,
        config_dir=cfg_dir,
        pan_secret="test-secret",
    )
    repo = ArtifactRepository(
        processed_dir=processed_dir,
        state_db_path=processed_dir / "operator_state.db",
    )
    return TestClient(create_app(repository=repo))


def _assert_response_clean(resp_text: str) -> None:
    assert assert_clean(resp_text) == resp_text
    assert not contains_pan(resp_text)
    assert "masked_pan" not in resp_text


def test_health_endpoint_returns_ok_and_counts(api_client: TestClient) -> None:
    resp = api_client.get("/api/health")
    assert resp.status_code == 200
    assert resp.headers.get("X-Request-ID")
    _assert_response_clean(resp.text)

    body = resp.json()
    assert body["status"] == "ok"
    assert int(body["merchants_count"]) > 0
    assert body["wording_clean"] is True
    assert body["pan_clean"] is True


def test_overview_endpoint_returns_kpis_and_series(api_client: TestClient) -> None:
    resp = api_client.get("/api/overview")
    assert resp.status_code == 200
    _assert_response_clean(resp.text)

    body = resp.json()
    for key in (
        "network_kpis",
        "daily_network_series",
        "category_breakdown",
        "anomaly_type_breakdown",
        "triage_counts",
    ):
        assert key in body, key

    assert int(body["network_kpis"]["total_merchants"]) > 0
    assert len(body["daily_network_series"]) > 0
    assert set(body["triage_counts"]) == {"P1", "P2", "P3", "total"}


def test_model_comparison_endpoint_returns_selected_hybrid(api_client: TestClient) -> None:
    resp = api_client.get("/api/model-comparison")
    assert resp.status_code == 200
    _assert_response_clean(resp.text)

    body = resp.json()
    assert body["selected_model"] == "hybrid_engine"
    assert 0.10 < float(body["threshold"]) < 0.95
    assert isinstance(body["models"], list)
    assert {m["model_name"] for m in body["models"]} == {
        "hybrid_engine",
        "unsupervised_iforest_only",
        "supervised_lgbm",
    }


def test_run_summary_endpoint_returns_pipeline_metadata(api_client: TestClient) -> None:
    resp = api_client.get("/api/run-summary")
    assert resp.status_code == 200
    _assert_response_clean(resp.text)

    body = resp.json()
    assert float(body["runtime_sec"]) >= 0.0
    assert isinstance(body["rows"], dict)
    assert len(body["test_window"]) == 2
    assert body["wording_clean"] is True
    assert body["pan_clean"] is True
