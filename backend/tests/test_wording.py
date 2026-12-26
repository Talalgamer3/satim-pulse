import pytest


def test_find_forbidden_case_and_accents() -> None:
    from satim.wording import find_forbidden

    assert find_forbidden("Possible FRAUDE détectée") == ["fraude"]
    assert find_forbidden("Activity dropped 93%") == []


def test_assert_clean_raises() -> None:
    from satim.wording import WordingViolation, assert_clean

    with pytest.raises(WordingViolation):
        assert_clean("suspicious merchant")
    assert assert_clean("Declined payments rose to 38% on POS.") == (
        "Declined payments rose to 38% on POS."
    )


def test_label_text_is_scrubbed() -> None:
    """Review Focus 2: forbidden vocabulary in raw labels is scrubbed to neutral wording."""
    from satim.wording import find_forbidden, scrub_label

    scrubbed = scrub_label("fraud_spike")
    assert find_forbidden(scrubbed) == []
    assert scrubbed.strip() != ""
    assert "irregular activity" in scrubbed.lower()


def test_word_boundaries_and_multiword_phrases() -> None:
    from satim.wording import find_forbidden, scrub_label

    # Innocent words sharing prefixes must not false-trigger
    assert find_forbidden("Transaction volume dropped on mobile") == []
    # Multi-word phrases and accented variants must be caught
    assert find_forbidden("Signalement de vol de carte hier") == ["vol de carte"]
    assert find_forbidden("Activité FRAUDULEUSE ou blanchiment") == [
        "frauduleuse",
        "blanchiment",
    ]
    # Clean operational labels stay intact
    assert scrub_label("DROP_VOLUME") == "DROP_VOLUME"
