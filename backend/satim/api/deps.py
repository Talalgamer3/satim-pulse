"""FastAPI dependency providers for the cached ArtifactRepository."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Depends

from satim.storage.repository import ArtifactRepository

REPO_ROOT = Path(__file__).resolve().parents[3]


def _resolve_processed_dir() -> Path:
    raw = os.environ.get("SATIM_PROCESSED_DIR", "").strip()
    if raw:
        candidate = Path(raw)
        return candidate if candidate.is_absolute() else candidate.resolve()
    return REPO_ROOT / "data" / "processed"


def _resolve_state_db(processed_dir: Path) -> Path:
    raw = os.environ.get("SATIM_STATE_DB", "").strip()
    if raw:
        candidate = Path(raw)
        return candidate if candidate.is_absolute() else candidate.resolve()
    return processed_dir / "operator_state.db"


@lru_cache(maxsize=4)
def _build_cached_repository(processed_dir_str: str, state_db_str: str) -> ArtifactRepository:
    return ArtifactRepository(
        processed_dir=Path(processed_dir_str),
        state_db_path=Path(state_db_str),
    )


def get_repository() -> ArtifactRepository:
    """Return a cached ArtifactRepository configured from environment or repo defaults."""
    processed_dir = _resolve_processed_dir()
    state_db = _resolve_state_db(processed_dir)
    return _build_cached_repository(str(processed_dir), str(state_db))


def clear_repository_cache() -> None:
    """Clear the cached repository instance (used by tests or after pipeline reload)."""
    _build_cached_repository.cache_clear()


RepoDep = Annotated[ArtifactRepository, Depends(get_repository)]
