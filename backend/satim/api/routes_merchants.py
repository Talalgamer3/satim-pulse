"""Merchants list, merchant detail, and 7-day forecast endpoints."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException

from satim.api.deps import RepoDep

router = APIRouter(prefix="/api", tags=["merchants"])


@router.get("/merchants")
def list_merchants(
    repo: RepoDep,
    status: Literal["healthy", "watch", "at_risk"] | None = None,
    category: str | None = None,
    search: str | None = None,
) -> dict[str, Any]:
    """Return filtered merchant health/profile list sorted by health_score ascending."""
    items = repo.list_merchants(status=status, category=category, search=search)
    return {"total": len(items), "items": items}


@router.get("/merchants/{merchant_id}")
def get_merchant_detail(merchant_id: str, repo: RepoDep) -> dict[str, Any]:
    """Return full profile, health, daily/hourly series, anomalies, and 7-day forecast."""
    detail = repo.get_merchant_detail(merchant_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Merchant '{merchant_id}' not found")
    return detail


@router.get("/forecasts")
def list_forecasts(
    repo: RepoDep,
    merchant_id: str | None = None,
) -> dict[str, Any]:
    """Return 7-day activity forecasts for all merchants or a single merchant."""
    items = repo.get_forecasts(merchant_id=merchant_id)
    return {"total": len(items), "items": items}
