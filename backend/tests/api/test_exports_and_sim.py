import csv
import io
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
    base = tmp_path_factory.mktemp("api_ops")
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


def _assert_clean_body(text: str) -> None:
    assert assert_clean(text) == text
    assert not contains_pan(text)
    assert "masked_pan" not in text


def test_get_playbooks_returns_all_anomaly_types(api_client: TestClient) -> None:
    resp = api_client.get("/api/playbooks")
    assert resp.status_code == 200
    _assert_clean_body(resp.text)

    body = resp.json()
    items = body["items"]
    assert body["total"] == len(items)
    for required in ("INTERRUPTION", "SPIKE_DECLINED", "ATYPICAL_SURGE", "DROP_VOLUME", "NORMAL"):
        assert required in items, required
        assert "recommended_action" in items[required]
        assert "sla_hours" in items[required]


def test_export_triage_csv_returns_downloadable_csv(api_client: TestClient) -> None:
    triage_items = api_client.get("/api/triage").json()["items"]

    resp = api_client.get("/api/exports/triage")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in resp.headers.get("content-disposition", "")
    assert "satim_triage_queue.csv" in resp.headers.get("content-disposition", "")
    _assert_clean_body(resp.text)

    rows = list(csv.DictReader(io.StringIO(resp.text)))
    assert len(rows) == len(triage_items)
    assert [r["triage_id"] for r in rows] == [x["triage_id"] for x in triage_items]


def test_export_ypred_csv_returns_valid_submission_format(api_client: TestClient) -> None:
    resp = api_client.get("/api/exports/ypred")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in resp.headers.get("content-disposition", "")
    assert "y_pred_anomalies.csv" in resp.headers.get("content-disposition", "")
    _assert_clean_body(resp.text)

    reader = csv.reader(io.StringIO(resp.text))
    header = next(reader)
    assert header == ["merchant_id", "date", "is_anomaly", "anomaly_score"]
    data_rows = list(reader)
    assert len(data_rows) > 0
    for row in data_rows:
        flag = int(row[2])
        score = float(row[3])
        assert flag in {0, 1}
        assert 0.0 <= score <= 1.0


def test_threshold_simulator_returns_tradeoff_metrics(api_client: TestClient) -> None:
    r_lo = api_client.get("/api/simulator/threshold", params={"threshold": 0.70})
    r_hi = api_client.get("/api/simulator/threshold", params={"threshold": 0.90})

    for resp, expected_tau in ((r_lo, 0.70), (r_hi, 0.90)):
        assert resp.status_code == 200
        _assert_clean_body(resp.text)
        body = resp.json()
        assert body["threshold"] == pytest.approx(expected_tau)
        for key in ("day_precision", "day_recall", "day_f1", "false_alarm_rate", "n_pred_days"):
            assert key in body["train_metrics"], key
        assert "n_pred_days" in body["test_summary"]
        assert "pct_flagged" in body["test_summary"]

    assert (
        r_lo.json()["train_metrics"]["n_pred_days"]
        >= r_hi.json()["train_metrics"]["n_pred_days"]
    )
    assert r_lo.json()["test_summary"]["n_pred_days"] >= r_hi.json()["test_summary"]["n_pred_days"]

    # Invalid thresholds -> 422 application/problem+json
    for bad_tau in (0.01, 0.995):
        r_bad = api_client.get("/api/simulator/threshold", params={"threshold": bad_tau})
        assert r_bad.status_code == 422
        assert r_bad.headers["content-type"].startswith("application/problem+json")
        _assert_clean_body(r_bad.text)
