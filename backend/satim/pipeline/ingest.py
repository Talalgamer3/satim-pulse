"""Official CSV ingestion, SHA-256 input hashing, and schema validation (FR-D1, FR-P2)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

TX_COLUMNS: tuple[str, ...] = (
    "merchant_id",
    "masked_pan",
    "transaction_date",
    "amount",
    "payment_channel",
    "transaction_status",
    "merchant_category",
)
LABEL_COLUMNS: tuple[str, ...] = ("merchant_id", "date", "is_anomaly", "anomaly_type")
TEMPLATE_COLUMNS: tuple[str, ...] = ("merchant_id", "date")

_REQUIRED_SCHEMAS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("X_train_transactions.csv", TX_COLUMNS),
    ("y_train_labels.csv", LABEL_COLUMNS),
    ("X_test_transactions.csv", TX_COLUMNS),
    ("y_pred_template.csv", TEMPLATE_COLUMNS),
)


class SchemaError(ValueError):
    """Raised when an official input CSV is missing, unreadable, or fails schema validation."""


@dataclass
class RawData:
    """Untyped raw CSV tables (all string cells) paired with SHA-256 input hashes."""

    x_train: pd.DataFrame
    x_test: pd.DataFrame
    y_train: pd.DataFrame
    template: pd.DataFrame
    input_hashes: dict[str, str]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_and_validate_csv(path: Path, required_columns: tuple[str, ...]) -> pd.DataFrame:
    try:
        frame = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8")
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError) as exc:
        raise SchemaError(
            f"Invalid or unreadable CSV {path.name}; expected columns {list(required_columns)}"
        ) from exc

    missing_cols = [col for col in required_columns if col not in frame.columns]
    if missing_cols:
        raise SchemaError(
            f"Missing required column(s) {missing_cols} in {path.name}; "
            f"expected {list(required_columns)}"
        )
    return frame


def _attach_source_provenance(frame: pd.DataFrame, filename: str) -> pd.DataFrame:
    out = frame.copy()
    out["source_row"] = np.arange(len(out), dtype=np.int64)
    out["source_file"] = filename
    return out


def load_raw(raw_dir: Path) -> RawData:
    """Load and validate the four official CSVs from ``raw_dir`` as raw strings."""
    missing_files = [name for name, _ in _REQUIRED_SCHEMAS if not (raw_dir / name).is_file()]
    if missing_files:
        raise SchemaError(
            f"Missing official input file(s) in {raw_dir}: {', '.join(missing_files)}"
        )

    input_hashes: dict[str, str] = {}
    frames: dict[str, pd.DataFrame] = {}
    for filename, required_columns in _REQUIRED_SCHEMAS:
        file_path = raw_dir / filename
        input_hashes[filename] = _sha256_file(file_path)
        frames[filename] = _read_and_validate_csv(file_path, required_columns)

    return RawData(
        x_train=_attach_source_provenance(
            frames["X_train_transactions.csv"], "X_train_transactions.csv"
        ),
        x_test=_attach_source_provenance(
            frames["X_test_transactions.csv"], "X_test_transactions.csv"
        ),
        y_train=frames["y_train_labels.csv"],
        template=frames["y_pred_template.csv"],
        input_hashes=input_hashes,
    )
