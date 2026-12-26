from datetime import date
from pathlib import Path

import pytest
import yaml

from satim.pipeline.ingest import RawData, load_raw

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


@pytest.fixture()
def raw(raw_dir: Path) -> RawData:
    return load_raw(raw_dir)


@pytest.fixture()
def rules() -> dict:
    return yaml.safe_load((FIXTURES_DIR / "cleaning_test.yaml").read_text(encoding="utf-8"))


def test_row_accounting(raw: RawData, rules: dict) -> None:
    from satim.pipeline.clean import clean_transactions

    clean, issues = clean_transactions(raw.x_train, "train", rules)
    dropped = int((issues["action"] == "dropped").sum())
    assert len(clean) + dropped == len(raw.x_train)


def test_duplicates_dropped_once(raw: RawData, rules: dict) -> None:
    from satim.pipeline.clean import clean_transactions

    clean, issues = clean_transactions(raw.x_train, "train", rules)
    assert int((issues["issue_type"] == "exact_duplicate").sum()) == 3
    assert int(clean.duplicated(rules["duplicate_keys"]).sum()) == 0


def test_status_normalised(raw: RawData, rules: dict) -> None:
    from satim.pipeline.clean import clean_transactions

    clean, _ = clean_transactions(raw.x_train, "train", rules)
    assert set(clean["status_group"]) <= {"approved", "rejected", "cancelled"}


def test_out_of_window_dropped(raw: RawData, rules: dict) -> None:
    from satim.pipeline.clean import clean_transactions

    clean, issues = clean_transactions(raw.x_test, "test", rules)
    assert clean["day"].min() >= date(2026, 10, 25)
    assert int((issues["issue_type"] == "out_of_window").sum()) >= 1


def test_missing_category_recovered_by_majority(raw: RawData, rules: dict) -> None:
    from satim.pipeline.clean import clean_transactions

    df = raw.x_train.copy()
    target_idx = df.index[df["merchant_id"] == "M001"][0]
    expected_category = df.loc[target_idx, "merchant_category"]
    df.loc[target_idx, "merchant_category"] = ""

    clean, issues = clean_transactions(df, "train", rules)
    recovered = clean[clean["source_row"] == int(df.loc[target_idx, "source_row"])]
    assert len(recovered) == 1
    assert recovered["category"].iloc[0] == expected_category

    cat_issues = issues[
        (issues["source_row"] == int(df.loc[target_idx, "source_row"]))
        & (issues["issue_type"] == "category_conflict")
    ]
    assert len(cat_issues) == 1
    assert cat_issues["action"].iloc[0] == "fixed"
