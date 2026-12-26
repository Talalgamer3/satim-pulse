from pathlib import Path

import numpy as np
import pandas as pd
import pytest


def test_load_raw_reads_all_files(raw_dir: Path) -> None:
    from satim.pipeline.ingest import load_raw

    raw = load_raw(raw_dir)
    assert len(raw.template) > 0
    assert set(raw.input_hashes) == {
        "X_train_transactions.csv",
        "y_train_labels.csv",
        "X_test_transactions.csv",
        "y_pred_template.csv",
    }
    assert all(len(digest) == 64 for digest in raw.input_hashes.values())
    assert raw.x_train["source_row"].iloc[0] == 0
    assert raw.x_train["source_row"].dtype == np.int64
    assert raw.x_train["source_file"].iloc[0] == "X_train_transactions.csv"
    assert raw.x_test["source_row"].iloc[0] == 0
    assert raw.x_test["source_row"].dtype == np.int64
    assert raw.x_test["source_file"].iloc[0] == "X_test_transactions.csv"


def test_missing_column_raises(raw_dir: Path) -> None:
    from satim.pipeline.ingest import SchemaError, load_raw

    path = raw_dir / "X_test_transactions.csv"
    pd.read_csv(path).drop(columns=["amount"]).to_csv(path, index=False)
    with pytest.raises(SchemaError, match="amount"):
        load_raw(raw_dir)


def test_missing_file_raises(raw_dir: Path) -> None:
    from satim.pipeline.ingest import SchemaError, load_raw

    (raw_dir / "y_pred_template.csv").unlink()
    with pytest.raises(SchemaError, match=r"y_pred_template\.csv"):
        load_raw(raw_dir)


def test_load_raw_keeps_strings_without_na_coercion(raw_dir: Path) -> None:
    from satim.pipeline.ingest import load_raw

    raw = load_raw(raw_dir)
    assert not raw.x_train.isna().any().any()
    assert not raw.x_test.isna().any().any()
    assert "" in set(raw.x_train["merchant_id"])
