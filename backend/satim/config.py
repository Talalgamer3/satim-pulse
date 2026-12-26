"""Application settings and YAML configuration loader."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment-driven runtime settings (prefixed with SATIM_)."""

    model_config = SettingsConfigDict(
        env_prefix="SATIM_",
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    raw_dir: Path = Path("data/raw")
    db_path: Path = Path("data/processed/satim.duckdb")
    state_db_path: Path = Path("data/processed/app_state.sqlite")
    outputs_dir: Path = Path("outputs")
    config_dir: Path = Path("config")
    pan_secret: str = Field(..., min_length=1)
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b-instruct"
    assistant_enabled: bool = True
    seed: int = 42


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()


def load_config(name: str, settings: Settings | None = None) -> dict[str, Any]:
    """Load a YAML configuration file from ``<config_dir>/<name>.yaml``."""
    if not name or "/" in name or "\\" in name or ".." in name:
        raise ValueError(f"Invalid config name: {name!r}")

    cfg_settings = settings if settings is not None else get_settings()
    path = cfg_settings.config_dir / f"{name}.yaml"
    if not path.is_file():
        raise FileNotFoundError(f"Config file not found: {path}")

    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)

    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"Config file {path} must define a YAML mapping")
    return data
