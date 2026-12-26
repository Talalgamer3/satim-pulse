import pytest
from pydantic import ValidationError


def test_load_config_reads_yaml(tmp_path, monkeypatch):
    (tmp_path / "detection.yaml").write_text(
        "threshold:\n  min_episode_precision: 0.6\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("SATIM_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("SATIM_PAN_SECRET", "x")

    from satim.config import Settings, load_config

    assert load_config("detection", Settings())["threshold"]["min_episode_precision"] == 0.6


def test_missing_pan_secret_fails(monkeypatch):
    monkeypatch.delenv("SATIM_PAN_SECRET", raising=False)

    from satim.config import Settings

    with pytest.raises(ValidationError):
        Settings(_env_file=None)
