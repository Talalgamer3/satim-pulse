"""Operational vocabulary guard and label scrubber (FR-E3, FR-E4, NFR-4, B4)."""

from __future__ import annotations

import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

_REPO_WORDING_PATH = Path(__file__).resolve().parents[2] / "config" / "wording.yaml"


class WordingViolation(ValueError):
    """Raised when text contains disallowed non-operational vocabulary."""


def strip_accents(text: str) -> str:
    """Decompose Unicode via NFKD and strip combining diacritical marks."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


@lru_cache(maxsize=8)
def _read_yaml_cached(resolved_path: str, mtime_ns: int) -> dict[str, Any]:
    del mtime_ns  # part of cache key so edits invalidate automatically
    data = yaml.safe_load(Path(resolved_path).read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _resolve_wording_config(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    if cfg is not None:
        return cfg

    candidates: list[Path] = []
    env_dir = os.environ.get("SATIM_CONFIG_DIR")
    if env_dir:
        candidates.append(Path(env_dir) / "wording.yaml")
    candidates.append(Path("config") / "wording.yaml")
    candidates.append(_REPO_WORDING_PATH)

    for candidate in candidates:
        if candidate.is_file():
            resolved = candidate.resolve()
            return _read_yaml_cached(str(resolved), resolved.stat().st_mtime_ns)

    raise FileNotFoundError("Could not locate wording.yaml in config directory")


@lru_cache(maxsize=128)
def _compile_term_pattern(term: str) -> re.Pattern[str]:
    tokens = [re.escape(tok) for tok in strip_accents(term).lower().split() if tok]
    body = r"[\s_-]+".join(tokens)
    return re.compile(rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])", re.IGNORECASE)


def find_forbidden(text: str, cfg: dict[str, Any] | None = None) -> list[str]:
    """Return canonical forbidden terms matched case- and accent-insensitively."""
    if not text:
        return []
    resolved = _resolve_wording_config(cfg)
    normalised = strip_accents(text).lower()
    matched: list[str] = []
    for raw_term in resolved.get("forbidden", []):
        term = str(raw_term)
        if term and term not in matched and _compile_term_pattern(term).search(normalised):
            matched.append(term)
    return matched


def assert_clean(text: str, cfg: dict[str, Any] | None = None) -> str:
    """Raise ``WordingViolation`` if ``text`` contains any forbidden terms; else return ``text``."""
    violations = find_forbidden(text, cfg)
    if violations:
        raise WordingViolation(f"Forbidden vocabulary detected: {', '.join(violations)}")
    return text


def scrub_label(text: str, cfg: dict[str, Any] | None = None) -> str:
    """Scrub forbidden vocabulary from raw label strings into neutral operational wording."""
    if not text:
        return text
    resolved = _resolve_wording_config(cfg)
    if not find_forbidden(text, resolved):
        return text

    # Strip accents before regex scrubbing so accented variants match ASCII patterns cleanly.
    scrubbed = strip_accents(text)
    for pattern, replacement in resolved.get("label_scrub", {}).items():
        scrubbed = re.sub(str(pattern), str(replacement), scrubbed)

    remaining = find_forbidden(scrubbed, resolved)
    for term in remaining:
        scrubbed = _compile_term_pattern(term).sub("irregular activity", scrubbed)

    assert_clean(scrubbed, resolved)
    return scrubbed
