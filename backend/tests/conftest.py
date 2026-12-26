"""Shared pytest fixtures for backend unit and integration tests."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from satim.config import Settings, get_settings
from tests.fixtures.synth import make_raw_dataset

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture()
def raw_dir(tmp_path: Path) -> Path:
    """Create a synthetic official-format dataset under ``tmp_path / 'raw'``."""
    return make_raw_dataset(tmp_path / "raw")


@pytest.fixture()
def settings(
    raw_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Settings:
    """Provide isolated Settings with all paths under ``tmp_path`` and test secret."""
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)

    repo_config = REPO_ROOT / "config"
    if repo_config.is_dir():
        for src in repo_config.iterdir():
            if src.is_file():
                shutil.copy2(src, cfg_dir / src.name)
    shutil.copy2(FIXTURES_DIR / "cleaning_test.yaml", cfg_dir / "cleaning.yaml")

    processed_dir = tmp_path / "processed"
    outputs_dir = tmp_path / "outputs"
    db_path = processed_dir / "satim.duckdb"
    state_db_path = processed_dir / "app_state.sqlite"

    monkeypatch.setenv("SATIM_RAW_DIR", str(raw_dir))
    monkeypatch.setenv("SATIM_DB_PATH", str(db_path))
    monkeypatch.setenv("SATIM_STATE_DB_PATH", str(state_db_path))
    monkeypatch.setenv("SATIM_OUTPUTS_DIR", str(outputs_dir))
    monkeypatch.setenv("SATIM_CONFIG_DIR", str(cfg_dir))
    monkeypatch.setenv("SATIM_PAN_SECRET", "test-secret")
    monkeypatch.setenv("SATIM_ASSISTANT_ENABLED", "false")
    get_settings.cache_clear()

    return Settings(_env_file=None)
