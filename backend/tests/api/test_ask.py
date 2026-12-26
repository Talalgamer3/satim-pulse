import shutil
from pathlib import Path

import pytest
import yaml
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
    base = tmp_path_factory.mktemp("api_ask")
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


def test_ask_merchant_lookup_returns_grounded_metrics_and_citations(
    api_client: TestClient,
) -> None:
    merchants = api_client.get("/api/merchants").json()["items"]
    assert len(merchants) > 0
    flagged = [m for m in merchants if int(m.get("anomaly_days_count", 0)) > 0]
    target = flagged[0] if flagged else merchants[0]
    mid = target["merchant_id"]
    detail = api_client.get(f"/api/merchants/{mid}").json()

    resp = api_client.post(
        "/api/ask",
        json={"question": f"Why was {mid} flagged and what is its forecast?"},
    )
    assert resp.status_code == 200
    _assert_clean_body(resp.text)

    body = resp.json()
    assert body["intent"] == "merchant_detail"
    assert body["grounded"] is True
    assert mid in body["answer"]
    assert f"{float(detail['health']['health_score']):.1f}" in body["answer"]
    assert str(detail["health"]["health_status"]) in body["answer"]
    if detail["forecasts"]:
        assert str(detail["forecasts"][0]["forecast_source"]) in body["answer"]
        assert str(detail["forecasts"][0]["date"]) in body["answer"]

    assert isinstance(body["citations"], list) and len(body["citations"]) >= 1
    for cite in body["citations"]:
        assert set(cite) >= {"source", "ref", "label"}
    assert isinstance(body["suggested_followups"], list) and len(body["suggested_followups"]) >= 1
    assert isinstance(body["highlights"], list)


def test_ask_at_risk_and_p1_queries_return_exact_counts(api_client: TestClient) -> None:
    at_risk_items = api_client.get("/api/merchants", params={"status": "at_risk"}).json()["items"]
    resp_risk = api_client.post("/api/ask", json={"question": "Which merchants are at risk?"})
    assert resp_risk.status_code == 200
    _assert_clean_body(resp_risk.text)
    body_risk = resp_risk.json()
    assert body_risk["intent"] == "at_risk_merchants"
    assert body_risk["grounded"] is True
    assert str(len(at_risk_items)) in body_risk["answer"]
    if at_risk_items:
        assert at_risk_items[0]["merchant_id"] in body_risk["answer"]

    p1_open = api_client.get(
        "/api/triage",
        params={"priority_band": "P1", "status": "open"},
    ).json()["items"]
    resp_p1 = api_client.post("/api/ask", json={"question": "Show open P1 incidents"})
    assert resp_p1.status_code == 200
    _assert_clean_body(resp_p1.text)
    body_p1 = resp_p1.json()
    assert body_p1["intent"] == "triage_incidents"
    assert body_p1["grounded"] is True
    assert str(len(p1_open)) in body_p1["answer"]


def test_ask_model_and_overview_queries_return_grounded_answers(api_client: TestClient) -> None:
    comp = api_client.get("/api/model-comparison").json()
    hybrid = next(m for m in comp["models"] if m["model_name"] == "hybrid_engine")

    resp_model = api_client.post(
        "/api/ask",
        json={"question": "Why was hybrid_engine selected over LightGBM?"},
    )
    assert resp_model.status_code == 200
    _assert_clean_body(resp_model.text)
    body_model = resp_model.json()
    assert body_model["intent"] == "model_comparison"
    assert body_model["grounded"] is True
    assert "hybrid_engine" in body_model["answer"]
    assert f"{float(hybrid['episode_f1']) * 100:.1f}%" in body_model["answer"]
    assert f"{float(hybrid['day_f1']) * 100:.1f}%" in body_model["answer"]

    overview = api_client.get("/api/overview").json()
    kpis = overview["network_kpis"]

    resp_ov = api_client.post(
        "/api/ask",
        json={"question": "What is the overall network status?"},
    )
    assert resp_ov.status_code == 200
    _assert_clean_body(resp_ov.text)
    body_ov = resp_ov.json()
    assert body_ov["intent"] == "network_overview"
    assert body_ov["grounded"] is True
    assert str(int(kpis["total_merchants"])) in body_ov["answer"]
    assert f"{int(kpis['total_tx']):,}" in body_ov["answer"]
    assert str(int(kpis["open_p1_incidents"])) in body_ov["answer"]


def test_ask_unknown_or_empty_question_handled_safely(api_client: TestClient) -> None:
    for blank in ("", "   "):
        r_blank = api_client.post("/api/ask", json={"question": blank})
        assert r_blank.status_code == 422
        assert r_blank.headers["content-type"].startswith("application/problem+json")
        _assert_clean_body(r_blank.text)

    r_oos = api_client.post(
        "/api/ask",
        json={"question": "What is the weather in Algiers tomorrow?"},
    )
    assert r_oos.status_code == 200
    _assert_clean_body(r_oos.text)
    body = r_oos.json()
    assert body["intent"] == "fallback"
    assert body["grounded"] is True
    assert len(body["suggested_followups"]) >= 2


def test_ask_rejects_forbidden_wording_and_pan_patterns(api_client: TestClient) -> None:
    wording_path = REPO_ROOT / "config" / "wording.yaml"
    wording_cfg = yaml.safe_load(wording_path.read_text(encoding="utf-8"))
    forbidden_term = str(wording_cfg["forbidden"][0])
    r_word = api_client.post(
        "/api/ask",
        json={"question": f"Is this merchant showing {forbidden_term} behavior?"},
    )
    assert r_word.status_code == 422
    assert r_word.headers["content-type"].startswith("application/problem+json")
    _assert_clean_body(r_word.text)
    assert forbidden_term.lower() not in r_word.text.lower()

    sample_pan = "4532123456789012"
    r_pan = api_client.post(
        "/api/ask",
        json={"question": f"Check card {sample_pan} activity today"},
    )
    assert r_pan.status_code == 422
    assert r_pan.headers["content-type"].startswith("application/problem+json")
    _assert_clean_body(r_pan.text)
    assert sample_pan not in r_pan.text


def test_ask_supports_french_and_darija_keywords(api_client: TestClient) -> None:
    cases = [
        ("Quels marchands sont à risque ?", "at_risk_merchants"),
        ("Chkon les marchands f khatar ?", "at_risk_merchants"),
        ("Wach sra l MER-2729 ?", "merchant_detail"),
        ("Prévision pour MER-6060", "merchant_detail"),
        ("Incidents P1 ouverts", "triage_incidents"),
        ("Pourquoi ce modèle a été sélectionné ?", "model_comparison"),
        ("Wach kayen panne wela chute aujourd'hui ?", "triage_incidents"),
    ]
    for question, expected_intent in cases:
        resp = api_client.post("/api/ask", json={"question": question})
        assert resp.status_code == 200, (question, resp.status_code, resp.text)
        _assert_clean_body(resp.text)
        body = resp.json()
        assert body["intent"] == expected_intent, (question, body["intent"])
        assert body["grounded"] is True
        assert isinstance(body["citations"], list) and len(body["citations"]) >= 1
