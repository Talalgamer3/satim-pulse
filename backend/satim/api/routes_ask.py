"""Grounded operational Q&A endpoint (POST /api/ask)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field, field_validator

from satim.api.ask_engine import answer_question
from satim.api.deps import RepoDep
from satim.pipeline.privacy import contains_pan
from satim.wording import assert_clean

router = APIRouter(prefix="/api", tags=["assistant"])


class AskRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=300)

    @field_validator("question")
    @classmethod
    def _validate_question(cls, value: str) -> str:
        trimmed = value.strip()
        if len(trimmed) < 2:
            raise ValueError("Question must contain at least 2 non-whitespace characters.")
        return trimmed


@router.post("/ask")
def post_ask(payload: AskRequest, repo: RepoDep) -> dict[str, Any]:
    """Answer an operational question deterministically from live SATIM Pulse artifacts."""
    assert_clean(payload.question)
    if contains_pan(payload.question) or "masked_pan" in payload.question.lower():
        raise ValueError("PAN-like digit pattern blocked from operational assistant.")
    return answer_question(payload.question, repo)
