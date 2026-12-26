"""Operational playbooks, CSV exports, and read-only threshold simulator endpoints."""

from __future__ import annotations

import csv
import io
import os
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response

from satim.api.deps import REPO_ROOT, RepoDep
from satim.pipeline.explain import load_playbooks
from satim.pipeline.privacy import contains_pan
from satim.wording import assert_clean

router = APIRouter(prefix="/api", tags=["operations"])

TRIAGE_EXPORT_COLUMNS: tuple[str, ...] = (
    "triage_id",
    "priority_band",
    "priority_score",
    "status",
    "assignee",
    "note",
    "updated_at",
    "sla_hours",
    "episode_id",
    "episode_length",
    "merchant_id",
    "date",
    "split",
    "category",
    "value_tier",
    "anomaly_type",
    "severity",
    "anomaly_score",
    "primary_signal",
    "playbook_title",
    "explanation_summary",
    "recommended_action",
)


def _resolve_playbooks_path() -> Path:
    env_dir = os.environ.get("SATIM_CONFIG_DIR", "").strip()
    if env_dir:
        candidate = Path(env_dir) / "playbooks.yaml"
        if candidate.is_file():
            return candidate
    return REPO_ROOT / "config" / "playbooks.yaml"


def _assert_csv_clean(content: str, label: str) -> str:
    assert_clean(content)
    if contains_pan(content) or "masked_pan" in content:
        raise ValueError(f"PAN pattern blocked from export {label}")
    return content


@router.get("/playbooks")
def get_playbooks() -> dict[str, Any]:
    """Return validated operational playbooks keyed by anomaly_type."""
    playbooks = load_playbooks(_resolve_playbooks_path())
    return {"total": len(playbooks), "items": playbooks}


@router.get("/exports/triage")
def export_triage_csv(repo: RepoDep) -> Response:
    """Export live triage queue (including SQLite operator updates) as downloadable CSV."""
    items = repo.list_triage_queue()
    buf = io.StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=list(TRIAGE_EXPORT_COLUMNS),
        extrasaction="ignore",
        lineterminator="\n",
    )
    writer.writeheader()
    for row in items:
        writer.writerow({k: ("" if row.get(k) is None else row.get(k)) for k in writer.fieldnames})

    csv_text = _assert_csv_clean(buf.getvalue(), "satim_triage_queue.csv")
    return Response(
        content=csv_text.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="satim_triage_queue.csv"'},
    )


@router.get("/exports/ypred")
def export_ypred_csv(repo: RepoDep) -> Response:
    """Export test submission CSV aligned to y_pred_anomalies.csv format."""
    csv_text = _assert_csv_clean(repo.get_ypred_csv(), "y_pred_anomalies.csv")
    return Response(
        content=csv_text.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="y_pred_anomalies.csv"'},
    )


@router.get("/simulator/threshold")
def simulate_threshold(
    repo: RepoDep,
    threshold: Annotated[float, Query(ge=0.05, le=0.99)] = 0.82,
) -> dict[str, Any]:
    """Simulate train precision/recall/F1 and test alert volume at a candidate threshold."""
    return repo.simulate_threshold(threshold)
