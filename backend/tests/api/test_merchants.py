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
def api_client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    base = tmp_path_factory.mktemp("api_merchants")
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


def test_list_merchants_supports_filters(api_client: TestClient) -> None:
    resp = api_client.get("/api/merchants")
    assert resp.status_code == 200
    _assert_response_clean(resp.text)

    body = resp.json()
    items = body["items"]
    assert body["total"] == len(items)
    assert body["total"] > 0

    scores = [float(item["health_score"]) for item in items]
    assert scores == sorted(scores)

    # Filter by status
    first_status = items[0]["health_status"]
    r_status = api_client.get(f"/api/merchants?status={first_status}")
    assert r_status.status_code == 200
    _assert_response_clean(r_status.text)
    status_items = r_status.json()["items"]
    assert len(status_items) > 0
    assert all(item["health_status"] == first_status for item in status_items)

    # Filter by category
    first_cat = items[0]["category"]
    r_cat = api_client.get("/api/merchants", params={"category": first_cat})
    assert r_cat.status_code == 200
    _assert_response_clean(r_cat.text)
    assert all(item["category"] == first_cat for item in r_cat.json()["items"])

    # Filter by search substring
    first_mid = items[0]["merchant_id"]
    r_search = api_client.get("/api/merchants", params={"search": first_mid.lower()})
    assert r_search.status_code == 200
    _assert_response_clean(r_search.text)
    assert [item["merchant_id"] for item in r_search.json()["items"]] == [first_mid]

    # Empty filter combination returns 200 OK with empty items
    r_empty = api_client.get("/api/merchants", params={"category": "NonExistentCategory"})
    assert r_empty.status_code == 200
    assert r_empty.json() == {"total": 0, "items": []}


def test_get_merchant_detail_returns_profile_series_and_forecast(api_client: TestClient) -> None:
    merchants = api_client.get("/api/merchants").json()["items"]
    mid = merchants[0]["merchant_id"]

    resp = api_client.get(f"/api/merchants/{mid}")
    assert resp.status_code == 200
    _assert_response_clean(resp.text)

    body = resp.json()
    for key in ("profile", "health", "daily_series", "hourly_series", "anomalies", "forecasts"):
        assert key in body, key

    assert body["profile"]["merchant_id"] == mid
    assert body["health"]["merchant_id"] == mid
    assert len(body["daily_series"]) > 0
    assert len(body["forecasts"]) == 7


def test_get_merchant_detail_unknown_returns_404_problem_json(api_client: TestClient) -> None:
    resp = api_client.get("/api/merchants/MER-UNKNOWN")
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("application/problem+json")
    assert resp.headers.get("X-Request-ID")
    _assert_response_clean(resp.text)
    assert "Traceback" not in resp.text

    body = resp.json()
    assert body["status"] == 404
    assert "MER-UNKNOWN" in body["detail"]


def test_get_forecasts_endpoint_returns_all_or_filtered(api_client: TestClient) -> None:
    merchants = api_client.get("/api/merchants").json()["items"]
    n_merchants = len(merchants)

    r_all = api_client.get("/api/forecasts")
    assert r_all.status_code == 200
    _assert_response_clean(r_all.text)
    all_body = r_all.json()
    assert all_body["total"] == 7 * n_merchants
    assert len(all_body["items"]) == 7 * n_merchants

    mid = merchants[0]["merchant_id"]
    r_one = api_client.get("/api/forecasts", params={"merchant_id": mid})
    assert r_one.status_code == 200
    _assert_response_clean(r_one.text)
    one_body = r_one.json()
    assert one_body["total"] == 7
    assert all(row["merchant_id"] == mid for row in one_body["items"])
