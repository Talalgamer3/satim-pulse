import pandas as pd


def test_tokenize_removes_pan() -> None:
    from satim.pipeline.privacy import tokenize_pan

    df = pd.DataFrame({"masked_pan": ["5234********1234"], "amount": [100.0]})
    out = tokenize_pan(df, "s")
    assert "masked_pan" not in out.columns
    assert "masked_pan" in df.columns  # input frame not mutated
    assert len(out["card_ref"].iloc[0]) == 12
    assert tokenize_pan(df, "s")["card_ref"].iloc[0] == out["card_ref"].iloc[0]


def test_contains_pan() -> None:
    from satim.pipeline.privacy import contains_pan

    assert contains_pan("card 5234********1234 failed") is True
    assert contains_pan("card 5234 56** **** 1234 failed") is True
    assert contains_pan("4532123456789012") is True
    assert contains_pan("M012 on 2026-11-03") is False
