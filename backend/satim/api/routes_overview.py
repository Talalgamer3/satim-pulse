"""Overview, health, model-comparison, and pipeline run-summary endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from satim.api.deps import RepoDep

router = APIRouter(prefix="/api", tags=["overview"])


@router.get("/health")
def get_health(repo: RepoDep) -> dict[str, Any]:
    """Return service health, artifact counts, and safety guard flags."""
    summary = repo.get_run_summary()
    merchants = repo.list_merchants()
    triage = repo.list_triage_queue()
    return {
        "status": "ok",
        "merchants_count": len(merchants),
        "triage_count": len(triage),
        "threshold": summary.get("threshold"),
        "wording_clean": bool(summary.get("wording_clean", True)),
        "pan_clean": bool(summary.get("pan_clean", True)),
    }


@router.get("/overview")
def get_overview(repo: RepoDep) -> dict[str, Any]:
    """Return portfolio KPIs, daily network series, breakdowns, and triage counts."""
    portfolio = repo.get_portfolio_summary()
    summary = repo.get_run_summary()
    triage = repo.list_triage_queue()

    kpis = dict(portfolio.get("network_kpis", {}))
    open_p1 = sum(
        1
        for item in triage
        if str(item.get("status", "open")).lower() == "open"
        and str(item.get("priority_band", "")).upper() == "P1"
    )
    kpis["open_p1_incidents"] = open_p1

    triage_counts = summary.get("triage_counts") or {
        "P1": sum(1 for x in triage if str(x.get("priority_band", "")).upper() == "P1"),
        "P2": sum(1 for x in triage if str(x.get("priority_band", "")).upper() == "P2"),
        "P3": sum(1 for x in triage if str(x.get("priority_band", "")).upper() == "P3"),
        "total": len(triage),
    }

    return {
        "network_kpis": kpis,
        "daily_network_series": portfolio.get("daily_network_series", []),
        "category_breakdown": portfolio.get("category_breakdown", []),
        "anomaly_type_breakdown": portfolio.get("anomaly_type_breakdown", []),
        "triage_counts": triage_counts,
        "threshold": summary.get("threshold"),
        "test_window": summary.get("test_window", []),
        "forecast_window": summary.get("forecast_window", []),
    }


@router.get("/model-comparison")
def get_model_comparison(repo: RepoDep) -> dict[str, Any]:
    """Return 3-way detector comparison table and selected production model."""
    return repo.get_model_comparison()


@router.get("/run-summary")
def get_run_summary(repo: RepoDep) -> dict[str, Any]:
    """Return latest batch pipeline run metadata and row accounting."""
    return repo.get_run_summary()
