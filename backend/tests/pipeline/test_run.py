import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from satim.config import Settings
from satim.pipeline.privacy import contains_pan
from satim.wording import find_forbidden

EXPECTED_PROCESSED = (
    "merchants.parquet",
    "daily_features.parquet",
    "hourly_features.parquet",
    "anomalies_train.parquet",
    "anomalies_test.parquet",
    "triage_queue.parquet",
    "forecasts.parquet",
    "merchant_health.parquet",
    "portfolio_summary.json",
    "model_comparison.json",
    "run_summary.json",
)
YPRED_COLUMNS = ["merchant_id", "date", "is_anomaly", "anomaly_score"]


@pytest.fixture()
def synthetic_paths(settings: Settings, raw_dir: Path, tmp_path: Path) -> dict[str, Path]:
    return {
        "raw_dir": raw_dir,
        "config_dir": Path(settings.config_dir),
        "processed_dir": tmp_path / "processed",
        "outputs_dir": tmp_path / "outputs",
    }


def _string_cells(frame: pd.DataFrame) -> list[str]:
    cells: list[str] = []
    for col in frame.columns:
        if frame[col].dtype == object or pd.api.types.is_string_dtype(frame[col]):
            cells.extend(str(v) for v in frame[col].dropna().tolist())
    return cells


def _assert_text_clean(texts: list[str], where: str) -> None:
    for text in texts:
        assert "masked_pan" not in text, where
        assert find_forbidden(text) == [], (where, text)
        assert not contains_pan(text), (where, text)


def test_run_pipeline_writes_artifacts_and_valid_ypred(synthetic_paths: dict[str, Path]) -> None:
    from satim.pipeline.run import run_pipeline

    summary = run_pipeline(
        raw_dir=synthetic_paths["raw_dir"],
        processed_dir=synthetic_paths["processed_dir"],
        outputs_dir=synthetic_paths["outputs_dir"],
        config_dir=synthetic_paths["config_dir"],
    )

    processed = synthetic_paths["processed_dir"]
    for name in EXPECTED_PROCESSED:
        assert (processed / name).is_file(), name
    ypred_path = synthetic_paths["outputs_dir"] / "y_pred_anomalies.csv"
    assert ypred_path.is_file()

    template = pd.read_csv(
        synthetic_paths["raw_dir"] / "y_pred_template.csv", dtype=str, keep_default_na=False
    )
    ypred = pd.read_csv(ypred_path, dtype={"merchant_id": str, "date": str})
    assert list(ypred.columns) == YPRED_COLUMNS
    assert len(ypred) == len(template)
    assert ypred["merchant_id"].tolist() == template["merchant_id"].tolist()
    assert ypred["date"].tolist() == template["date"].tolist()
    assert set(ypred["is_anomaly"].unique()).issubset({0, 1})
    scores = ypred["anomaly_score"].to_numpy(dtype=float)
    assert np.isfinite(scores).all()
    assert ((scores >= 0.0) & (scores <= 1.0)).all()

    for name in EXPECTED_PROCESSED:
        path = processed / name
        if path.suffix == ".parquet":
            frame = pd.read_parquet(path)
            assert "masked_pan" not in frame.columns, name
            _assert_text_clean(_string_cells(frame), name)
        else:
            _assert_text_clean([path.read_text(encoding="utf-8")], name)
    _assert_text_clean([ypred_path.read_text(encoding="utf-8")], "y_pred_anomalies.csv")

    on_disk = json.loads((processed / "run_summary.json").read_text(encoding="utf-8"))
    assert on_disk["wording_clean"] is True
    assert on_disk["pan_clean"] is True
    assert on_disk["ypred_rows"] == len(template)
    assert set(on_disk["triage_counts"]) == {"P1", "P2", "P3", "total"}
    assert on_disk["forecast_rows"] == 7 * on_disk["rows"]["merchants"]
    assert len(on_disk["forecast_window"]) == 2
    assert 0.10 < float(on_disk["threshold"]) < 0.95
    assert summary["ypred_rows"] == len(template)

    comparison = json.loads((processed / "model_comparison.json").read_text(encoding="utf-8"))
    assert {row["model_name"] for row in comparison} == {
        "hybrid_engine",
        "unsupervised_iforest_only",
        "supervised_lgbm",
    }
    portfolio = json.loads((processed / "portfolio_summary.json").read_text(encoding="utf-8"))
    assert portfolio["network_kpis"]["total_merchants"] == on_disk["rows"]["merchants"]


def test_run_pipeline_is_deterministic(synthetic_paths: dict[str, Path], tmp_path: Path) -> None:
    from satim.pipeline.run import run_pipeline

    outputs: list[bytes] = []
    for run_idx in (1, 2):
        out_dir = tmp_path / f"run_{run_idx}"
        run_pipeline(
            raw_dir=synthetic_paths["raw_dir"],
            processed_dir=out_dir / "processed",
            outputs_dir=out_dir / "outputs",
            config_dir=synthetic_paths["config_dir"],
        )
        outputs.append((out_dir / "outputs" / "y_pred_anomalies.csv").read_bytes())
    assert outputs[0] == outputs[1]
