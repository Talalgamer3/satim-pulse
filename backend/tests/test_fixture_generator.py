from pathlib import Path

import pandas as pd


def test_generator_writes_official_files(tmp_path: Path) -> None:
    from tests.fixtures.synth import make_raw_dataset

    out = make_raw_dataset(tmp_path)
    names = {p.name for p in out.iterdir()}
    assert names == {
        "X_train_transactions.csv",
        "y_train_labels.csv",
        "X_test_transactions.csv",
        "y_pred_template.csv",
    }

    x_train = pd.read_csv(out / "X_train_transactions.csv")
    assert list(x_train.columns) == [
        "merchant_id",
        "masked_pan",
        "transaction_date",
        "amount",
        "payment_channel",
        "transaction_status",
        "merchant_category",
    ]

    tpl = pd.read_csv(out / "y_pred_template.csv")
    assert tpl.duplicated(["merchant_id", "date"]).sum() == 0


def test_generator_injects_dirty_rows_and_all_scenarios(tmp_path: Path) -> None:
    from tests.fixtures.synth import DEFAULT_DUPLICATE_KEYS, make_raw_dataset

    out = make_raw_dataset(tmp_path)
    x_train = pd.read_csv(out / "X_train_transactions.csv", dtype=str, keep_default_na=False)
    x_test = pd.read_csv(out / "X_test_transactions.csv", dtype=str, keep_default_na=False)
    y_train = pd.read_csv(out / "y_train_labels.csv", dtype=str, keep_default_na=False)
    tpl = pd.read_csv(out / "y_pred_template.csv", dtype=str, keep_default_na=False)

    # Dirty rows present in train
    assert x_train.duplicated(subset=list(DEFAULT_DUPLICATE_KEYS)).sum() == 3
    parsed_dates = pd.to_datetime(x_train["transaction_date"], errors="coerce")
    assert int(parsed_dates.isna().sum()) == 2
    amounts = pd.to_numeric(x_train["amount"], errors="coerce")
    assert int((amounts < 0).sum()) == 2
    assert int((x_train["merchant_id"].str.strip() == "").sum()) == 1
    assert "APPROVED" in set(x_train["transaction_status"])
    assert "approved" in set(x_train["transaction_status"])

    # Train labels mark injected anomaly kinds
    anoms = y_train[y_train["is_anomaly"] == "1"]
    assert {"drop", "surge", "reject", "interruption", "cancel"}.issubset(
        set(anoms["anomaly_type"])
    )

    # New merchant appears only in test and in prediction template
    train_merchants = set(x_train["merchant_id"]) - {""}
    test_merchants = set(x_test["merchant_id"]) - {""}
    new_merchants = test_merchants - train_merchants
    assert len(new_merchants) == 1
    new_m = next(iter(new_merchants))
    assert (tpl["merchant_id"] == new_m).any()


def test_generator_is_deterministic(tmp_path: Path) -> None:
    from tests.fixtures.synth import make_raw_dataset

    d1 = make_raw_dataset(tmp_path / "run1", seed=7)
    d2 = make_raw_dataset(tmp_path / "run2", seed=7)
    for fname in (
        "X_train_transactions.csv",
        "y_train_labels.csv",
        "X_test_transactions.csv",
        "y_pred_template.csv",
    ):
        assert (d1 / fname).read_bytes() == (d2 / fname).read_bytes()


def test_conftest_fixtures_point_under_tmp_path(raw_dir: Path, settings, tmp_path: Path) -> None:
    from satim.config import load_config

    assert raw_dir.is_dir()
    assert settings.raw_dir == raw_dir
    assert settings.pan_secret == "test-secret"
    assert tmp_path in settings.db_path.parents
    assert tmp_path in settings.state_db_path.parents
    assert tmp_path in settings.outputs_dir.parents
    assert tmp_path in settings.config_dir.parents
    cleaning_cfg = load_config("cleaning", settings)
    assert cleaning_cfg["status_group"]["approved"] == "approved"
