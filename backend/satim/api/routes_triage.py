"""Triage queue, operator status/note updates, and audit log endpoints (FR-X1, FR-X2)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from satim.api.deps import RepoDep

TriageStatus = Literal["open", "acknowledged", "in_progress", "resolved", "dismissed"]

router = APIRouter(prefix="/api", tags=["triage"])


class TriageUpdateRequest(BaseModel):
    """Validated payload for operator triage state updates."""

    status: TriageStatus
    assignee: str | None = None
    note: str | None = None


@router.get("/triage")
def list_triage_queue(
    repo: RepoDep,
    priority_band: Literal["P1", "P2", "P3"] | None = None,
    status: TriageStatus | None = None,
    anomaly_type: str | None = None,
    split: Literal["train", "test"] | None = None,
) -> dict[str, Any]:
    """Return filtered triage queue items with live SQLite state and band counts."""
    items = repo.list_triage_queue(
        priority_band=priority_band,
        status=status,
        anomaly_type=anomaly_type,
        split=split,
    )
    counts = {
        "P1": sum(1 for x in items if str(x.get("priority_band", "")).upper() == "P1"),
        "P2": sum(1 for x in items if str(x.get("priority_band", "")).upper() == "P2"),
        "P3": sum(1 for x in items if str(x.get("priority_band", "")).upper() == "P3"),
    }
    return {"total": len(items), "counts": counts, "items": items}


@router.patch("/triage/{triage_id}")
def patch_triage_item(
    triage_id: str,
    payload: TriageUpdateRequest,
    repo: RepoDep,
) -> dict[str, Any]:
    """Update operator status/assignee/note for an existing triage item and log audit trail."""
    try:
        return repo.update_triage_item(
            triage_id=triage_id,
            status=payload.status,
            assignee=payload.assignee,
            note=payload.note,
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Triage item '{triage_id}' not found",
        ) from exc


@router.get("/audit-log")
def get_audit_log(
    repo: RepoDep,
    triage_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    """Return newest-first operator audit entries."""
    items = repo.get_audit_log(triage_id=triage_id, limit=limit)
    return {"total": len(items), "items": items}
