"""Keyed HMAC-SHA256 PAN tokenisation and PAN leak detection (FR-D3, NFR-3).

``masked_pan`` MUST NEVER leave this module into DuckDB, SQLite, API responses,
CSV exports, logs, or assistant prompts.
"""

from __future__ import annotations

import hashlib
import hmac
import re

import pandas as pd

PAN_PATTERN: re.Pattern[str] = re.compile(
    r"\b\d{4,6}[*Xx•]{4,}\d{2,4}\b"
    r"|\b\d{4}[\s-]?\d{2}[*Xx•]{2}[\s-]?[*Xx•]{4}[\s-]?\d{4}\b"
    r"|\b\d{4}[\s-][*Xx•]{4}[\s-][*Xx•]{4}[\s-]\d{4}\b"
    r"|\b\d{13,19}\b"
    r"|\b(?:\d{4}[\s-]){3}\d{4}\b"
)


def contains_pan(text: str) -> bool:
    """Return True if ``text`` contains any masked or unmasked PAN-like pattern."""
    return bool(PAN_PATTERN.search(text))


def _hmac_token(secret_bytes: bytes, pan_value: str) -> str:
    return hmac.new(secret_bytes, pan_value.encode("utf-8"), hashlib.sha256).hexdigest()[:12]


def tokenize_pan(df: pd.DataFrame, secret: str) -> pd.DataFrame:
    """Replace ``masked_pan`` with 12-hex-char ``card_ref`` HMAC token and drop ``masked_pan``."""
    if not secret:
        raise ValueError("PAN tokenisation secret must be non-empty")
    if "masked_pan" not in df.columns:
        raise ValueError("Input DataFrame is missing required 'masked_pan' column")

    secret_bytes = secret.encode("utf-8")
    unique_pans = df["masked_pan"].astype(str).unique()
    token_map = {pan: _hmac_token(secret_bytes, pan) for pan in unique_pans}

    out = df.copy()
    pan_idx = list(out.columns).index("masked_pan")
    card_refs = out["masked_pan"].astype(str).map(token_map)
    out = out.drop(columns=["masked_pan"])
    out.insert(pan_idx, "card_ref", card_refs)
    return out
