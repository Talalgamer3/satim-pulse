from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from satim.config import Settings, load_config
from satim.pipeline.clean import clean_transactions
from satim.pipeline.ingest import load_raw
from satim.pipeline.privacy import tokenize_pan

REPO_ROOT = Path(__file__).resolve().parents[3]
HOLIDAYS_PATH = REPO_ROOT / "config" / "holidays_dz_2026.csv"
TEST_START = date(2026, 10, 25)
TEST_END = date(2026, 11, 3)


@pytest.fixture()
def clean_tx(raw_dir: Path, settings: Settings) -> pd.DataFrame:
    raw = load_raw(raw_dir)
    rules = load_config("cleaning", settings)
    tr, _ = clean_transactions(raw.x_train, "train", rules)
    te, _ = clean_transactions(raw.x_test, "test", rules)
    combined = pd.concat([tr, te], ignore_index=True)
    return tokenize_pan(combined, settings.pan_secret)


@pytest.fixture()
def template(raw_dir: Path) -> pd.DataFrame:
    return load_raw(raw_dir).template


@pytest.fixture()
def merchants(clean_tx: pd.DataFrame) -> pd.DataFrame:
    from satim.pipeline.features import build_merchants

    return build_merchants(clean_tx, TEST_START)


def test_weekend_is_fri_sat() -> None:
    from satim.pipeline.calendar import add_calendar, load_holidays

    hol = load_holidays(HOLIDAYS_PATH)
    df = add_calendar(pd.DataFrame({"day": [date(2026, 11, 6), date(2026, 11, 8)]}), hol)
    assert df["dow"].tolist() == [4, 6]
    assert df["is_weekend"].tolist() == [True, False]


def test_nov_first_is_holiday() -> None:
    from satim.pipeline.calendar import add_calendar, load_holidays

    first_line = HOLIDAYS_PATH.read_text(encoding="utf-8").splitlines()[0]
    assert first_line.startswith("# Source:")

    hol = load_holidays(HOLIDAYS_PATH)
    df = add_calendar(
        pd.DataFrame({"day": [date(2026, 11, 1), date(2026, 11, 2)]}),
        hol,
    )
    assert df["is_holiday"].tolist() == [True, False]
    assert df["holiday_name"].iloc[0] is not None
    assert "Revolution" in str(df["holiday_name"].iloc[0])
    assert df["holiday_name"].iloc[1] is None


def test_grid_includes_silent_days(
    clean_tx: pd.DataFrame,
    merchants: pd.DataFrame,
    template: pd.DataFrame,
) -> None:
    from satim.pipeline.features import build_grid

    silent = clean_tx[
        ~((clean_tx["merchant_id"] == "M001") & (clean_tx["day"] == date(2026, 10, 1)))
    ]
    grid = build_grid(silent, merchants, template, TEST_END, TEST_START)
    assert ((grid["merchant_id"] == "M001") & (grid["day"] == date(2026, 10, 1))).any()


def test_grid_contains_every_template_pair(
    clean_tx: pd.DataFrame,
    merchants: pd.DataFrame,
    template: pd.DataFrame,
) -> None:
    """Review Focus 1: every (merchant_id, date) pair in template exists in grid."""
    from satim.pipeline.features import build_grid

    # Drop all transactions for one merchant on a test day and add a zero-tx merchant in template.
    sparse_tx = clean_tx[
        ~((clean_tx["merchant_id"] == "M002") & (clean_tx["day"] == date(2026, 10, 27)))
    ]
    extra_tpl = pd.concat(
        [
            template,
            pd.DataFrame(
                [
                    {
                        "merchant_id": "M999",
                        "date": "2026-10-29",
                        "is_anomaly": "",
                        "anomaly_score": "",
                    }
                ]
            ),
        ],
        ignore_index=True,
    )
    grid = build_grid(sparse_tx, merchants, extra_tpl, TEST_END, TEST_START)

    tpl_check = extra_tpl[["merchant_id", "date"]].copy()
    tpl_check["day"] = pd.to_datetime(tpl_check["date"]).dt.date
    merged = tpl_check.merge(grid, on=["merchant_id", "day"], how="left", indicator=True)
    assert merged["_merge"].eq("both").all()
    assert int(grid.duplicated(["merchant_id", "day"]).sum()) == 0


def test_build_merchants_flags_new_test_merchant_and_value_tiers(
    merchants: pd.DataFrame,
) -> None:
    assert list(merchants.columns) == [
        "merchant_id",
        "category",
        "first_seen",
        "last_seen",
        "history_days_at_test_start",
        "is_new_in_test",
        "value_tier",
    ]
    new_rows = merchants[merchants["is_new_in_test"]]
    assert len(new_rows) == 1
    assert new_rows["merchant_id"].iloc[0] == "M007"
    assert int(new_rows["history_days_at_test_start"].iloc[0]) == 0
    assert set(merchants["value_tier"]) <= {"high", "medium", "low"}
