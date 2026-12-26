"""Deterministic, 100% grounded operational Q&A engine for SATIM Pulse (/api/ask)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from satim.api.deps import REPO_ROOT
from satim.pipeline.explain import load_playbooks
from satim.pipeline.privacy import contains_pan
from satim.storage.repository import ArtifactRepository
from satim.wording import assert_clean, strip_accents

MERCHANT_ID_RE = re.compile(r"\bMER-[A-Za-z0-9_]+\b", re.IGNORECASE)

ANOMALY_KEYWORD_MAP: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "INTERRUPTION",
        ("interruption", "outage", "silent", "offline", "downtime", "panne", "coupure"),
    ),
    (
        "SPIKE_DECLINED",
        ("spike_declined", "decline", "declined", "reject", "rejection", "rejet", "refus"),
    ),
    ("DROP_VOLUME", ("drop_volume", "volume drop", "activity drop", "chute", "baisse")),
    ("ATYPICAL_SURGE", ("atypical_surge", "surge", "spike in volume", "hausse")),
    ("SPIKE_AMOUNT", ("spike_amount", "ticket amount", "high amount", "montant eleve")),
    (
        "SPIKE_CANCELLED",
        ("spike_cancelled", "cancel", "cancelled", "cancellation", "refund", "annulation"),
    ),
    ("CHANNEL_SHIFT", ("channel_shift", "channel shift", "channel mix", "canal")),
    ("MULTIVARIATE_SHIFT", ("multivariate_shift", "multivariate")),
    ("COLD_START_DEVIATION", ("cold_start_deviation", "cold start", "cold-start", "new merchant")),
)

MODEL_KEYWORDS: tuple[str, ...] = (
    "hybrid_engine",
    "hybrid",
    "hybride",
    "lightgbm",
    "lgbm",
    "isolation forest",
    "isolation_forest",
    "iforest",
    "model",
    "modele",
    "benchmark",
    "selected",
    "selectionne",
    "threshold",
    "seuil",
    "guardrail",
    "pr-auc",
    "pr_auc",
    "precision",
    "recall",
    "false alarm",
)

PLAYBOOK_KEYWORDS: tuple[str, ...] = (
    "playbook",
    "sla",
    "procedure",
    "checklist",
    "escalat",
    "recommended action",
    "action recommandee",
    "what action",
    "how should",
    "how to handle",
    "consigne",
)

AT_RISK_KEYWORDS: tuple[str, ...] = (
    "at risk",
    "at-risk",
    "at_risk",
    "a risque",
    "risque",
    "khatar",
    "chkon",
    "watch merchant",
    "watch list",
    "lowest health",
    "health score",
    "merchant health",
    "sante marchand",
    "risk merchants",
)

TRIAGE_KEYWORDS: tuple[str, ...] = (
    "p1",
    "p2",
    "p3",
    "triage",
    "incident",
    "incidents",
    "queue",
    "alert",
    "alerte",
    "alertes",
    "flagged",
    "anomal",
    "panne",
    "chute",
)

OVERVIEW_KEYWORDS: tuple[str, ...] = (
    "overview",
    "network",
    "reseau",
    "overall",
    "summary",
    "resume",
    "bilan",
    "portfolio",
    "kpi",
    "status",
    "statut",
    "total",
    "volume",
    "dashboard",
    "prevision",
    "tawa9o3",
    "marchand",
    "wach",
)


def _resolve_playbooks_path() -> Path:
    env_dir = os.environ.get("SATIM_CONFIG_DIR", "").strip()
    if env_dir:
        candidate = Path(env_dir) / "playbooks.yaml"
        if candidate.is_file():
            return candidate
    return REPO_ROOT / "config" / "playbooks.yaml"


def _fmt_pct(ratio: float, digits: int = 1) -> str:
    return f"{float(ratio) * 100.0:.{digits}f}%"


def _fmt_dzd(amount: float) -> str:
    return f"{float(amount):,.0f} DZD"


def _sample_merchant_id(repo: ArtifactRepository) -> str:
    at_risk = repo.list_merchants(status="at_risk")
    if at_risk:
        return str(at_risk[0]["merchant_id"])
    all_merchants = repo.list_merchants()
    if all_merchants:
        return str(all_merchants[0]["merchant_id"])
    return "MER-2729"


def _extract_anomaly_type(lower_q: str) -> str | None:
    for code, aliases in ANOMALY_KEYWORD_MAP:
        if any(alias in lower_q for alias in aliases):
            return code
    return None


def _find_merchant_id(cleaned_q: str, repo: ArtifactRepository) -> str | None:
    known_ids = sorted(
        {str(m["merchant_id"]) for m in repo.list_merchants() if m.get("merchant_id")},
        key=len,
        reverse=True,
    )
    for mid in known_ids:
        if re.search(rf"(?<![A-Za-z0-9_-]){re.escape(mid)}(?![A-Za-z0-9_-])", cleaned_q, re.I):
            return mid
    mer_match = MERCHANT_ID_RE.search(cleaned_q)
    return mer_match.group(0).upper() if mer_match else None


def _answer_merchant_detail(
    question: str,
    merchant_id: str,
    repo: ArtifactRepository,
) -> dict[str, Any]:
    detail = repo.get_merchant_detail(merchant_id)
    if detail is None:
        total_merchants = len(repo.list_merchants())
        sample_mid = _sample_merchant_id(repo)
        return {
            "question": question,
            "intent": "merchant_detail",
            "answer": (
                f"Merchant {merchant_id} was not found in the monitored SATIM portfolio "
                f"({total_merchants} active merchants). Check Merchants for valid IDs."
            ),
            "highlights": [
                {"label": "Requested Merchant", "value": merchant_id},
                {"label": "Monitored Portfolio", "value": f"{total_merchants} merchants"},
            ],
            "citations": [
                {
                    "source": "merchants",
                    "ref": "/api/merchants",
                    "label": "SATIM Merchant Directory",
                }
            ],
            "suggested_followups": [
                "Which merchants are at risk?",
                f"Why was {sample_mid} flagged and what is its forecast?",
                "What is the overall network status?",
            ],
            "grounded": True,
        }

    health = detail["health"]
    anomalies = detail["anomalies"]
    forecasts = detail["forecasts"]

    score = float(health.get("health_score", 0.0))
    status = str(health.get("health_status", "unknown"))
    category = str(health.get("category", "Unknown"))
    tier = str(health.get("value_tier", "standard"))
    tx_30d = int(health.get("total_tx_30d", 0))
    amt_30d = float(health.get("total_amount_30d", 0.0))
    reject_rate = float(health.get("avg_reject_rate", 0.0))
    open_p1 = int(health.get("open_p1_count", 0))

    parts: list[str] = [
        (
            f"{merchant_id} ({category}, {tier} tier) currently has a health score of "
            f"{score:.1f}/100 ({status}) across {tx_30d:,} transactions "
            f"({_fmt_dzd(amt_30d)}) in the last 30 days, with a {_fmt_pct(reject_rate, 2)} "
            f"average decline rate and {open_p1} open P1 incident(s)."
        )
    ]

    if anomalies:
        anom_types = sorted({str(a.get("anomaly_type", "NORMAL")) for a in anomalies})
        latest = anomalies[-1]
        latest_day = str(latest.get("day", ""))
        latest_type = str(latest.get("anomaly_type", ""))
        latest_score = float(latest.get("anomaly_score", 0.0))
        latest_summary = str(latest.get("explanation_summary", "")).strip()
        summary_clause = f" Latest signal: {latest_summary}" if latest_summary else ""
        parts.append(
            f"Flagged on {len(anomalies)} day(s) ({', '.join(anom_types)}); most recent on "
            f"{latest_day} as {latest_type} (score {latest_score:.3f}).{summary_clause}"
        )
    else:
        parts.append("No operational anomalies were flagged for this merchant in the dataset.")

    highlights: list[dict[str, str]] = [
        {"label": "Health Score", "value": f"{score:.1f} ({status})"},
        {"label": "30d Activity", "value": f"{tx_30d:,} tx · {_fmt_dzd(amt_30d)}"},
        {"label": "Flagged Days", "value": str(len(anomalies))},
    ]

    if forecasts:
        fc_start = str(forecasts[0].get("date", ""))
        fc_end = str(forecasts[-1].get("date", ""))
        fc_source = str(forecasts[0].get("forecast_source", "own_history"))
        avg_tx = sum(float(f.get("expected_tx_count", 0.0)) for f in forecasts) / len(forecasts)
        total_fc_amt = sum(float(f.get("expected_amount_sum", 0.0)) for f in forecasts)
        source_note = (
            "cold-start category peer_blend (insufficient own history)"
            if fc_source == "peer_blend"
            else "own_history seasonal baseline"
        )
        parts.append(
            f"7-day forecast ({fc_start} to {fc_end}) uses {source_note}, projecting "
            f"{avg_tx:.1f} expected transactions/day and {_fmt_dzd(total_fc_amt)} total volume."
        )
        highlights.append(
            {"label": "7d Forecast Source", "value": f"{fc_source} ({avg_tx:.1f} tx/day)"}
        )

    citations = [
        {
            "source": "merchant_detail",
            "ref": f"/api/merchants/{merchant_id}",
            "label": f"Merchant {merchant_id} health & anomaly profile",
        },
        {
            "source": "forecasts",
            "ref": f"/api/forecasts?merchant_id={merchant_id}",
            "label": f"7-day forecast for {merchant_id}",
        },
    ]
    return {
        "question": question,
        "intent": "merchant_detail",
        "answer": " ".join(parts),
        "highlights": highlights,
        "citations": citations,
        "suggested_followups": [
            "Show open P1 incidents",
            "Which merchants are at risk?",
            "Why was hybrid_engine selected over LightGBM?",
        ],
        "grounded": True,
    }


def _answer_at_risk(question: str, lower_q: str, repo: ArtifactRepository) -> dict[str, Any]:
    want_watch = "watch" in lower_q and "at risk" not in lower_q and "at_risk" not in lower_q
    target_status = "watch" if want_watch else "at_risk"
    merchants = sorted(
        repo.list_merchants(status=target_status),
        key=lambda m: (float(m.get("health_score", 100.0)), str(m.get("merchant_id", ""))),
    )
    watch_count = len(repo.list_merchants(status="watch"))
    at_risk_count = len(repo.list_merchants(status="at_risk"))

    if not merchants:
        answer = (
            f"There are currently 0 merchants classified as {target_status} "
            f"(at_risk: {at_risk_count}, watch: {watch_count})."
        )
        followups = ["What is the overall network status?", "Show open P1 incidents"]
    else:
        top = merchants[:5]
        entries = [
            (
                f"{m['merchant_id']} (health {float(m['health_score']):.1f}, "
                f"{int(m['anomaly_days_count'])} anomaly day(s), "
                f"latest: {m.get('last_anomaly_type') or 'NORMAL'})"
            )
            for m in top
        ]
        answer = (
            f"There are {len(merchants)} merchant(s) in '{target_status}' status "
            f"(at_risk: {at_risk_count}, watch: {watch_count}). "
            f"Lowest health scores: {'; '.join(entries)}."
        )
        followups = [
            f"Why was {top[0]['merchant_id']} flagged and what is its forecast?",
            "Show open P1 incidents",
            "What is the overall network status?",
        ]

    highlights = [
        {"label": "At-Risk Merchants", "value": str(at_risk_count)},
        {"label": "Watch Merchants", "value": str(watch_count)},
    ]
    if merchants:
        top_m = merchants[0]
        highlights.append(
            {
                "label": "Lowest Health",
                "value": f"{top_m['merchant_id']} ({float(top_m['health_score']):.1f})",
            }
        )

    return {
        "question": question,
        "intent": "at_risk_merchants",
        "answer": answer,
        "highlights": highlights,
        "citations": [
            {
                "source": "merchants",
                "ref": f"/api/merchants?status={target_status}",
                "label": f"Merchants filtered by status={target_status}",
            }
        ],
        "suggested_followups": followups,
        "grounded": True,
    }


def _answer_triage(question: str, lower_q: str, repo: ArtifactRepository) -> dict[str, Any]:
    band: str | None = None
    for candidate in ("p1", "p2", "p3"):
        if re.search(rf"\b{candidate}\b", lower_q):
            band = candidate.upper()
            break

    status: str | None = None
    status_aliases: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("open", ("open", "ouvert", "ouverts", "maftouh")),
        ("acknowledged", ("acknowledged", "acquitte", "pris en charge")),
        ("in_progress", ("in progress", "in_progress", "en cours")),
        ("resolved", ("resolved", "resolu", "resolus")),
        ("dismissed", ("dismissed", "ignore", "ecarte")),
    )
    for canonical, aliases in status_aliases:
        if any(alias in lower_q for alias in aliases):
            status = canonical
            break

    split: str | None = None
    if re.search(r"\btest\b", lower_q):
        split = "test"
    elif re.search(r"\btrain\b", lower_q):
        split = "train"

    anomaly_type = _extract_anomaly_type(lower_q)
    items = repo.list_triage_queue(
        priority_band=band,
        status=status,
        anomaly_type=anomaly_type,
        split=split,
    )

    filter_parts = [
        f"{k}={v}"
        for k, v in (
            ("priority_band", band),
            ("status", status),
            ("anomaly_type", anomaly_type),
            ("split", split),
        )
        if v is not None
    ]
    filter_desc = f" ({', '.join(filter_parts)})" if filter_parts else ""
    qs = f"?{'&'.join(filter_parts)}" if filter_parts else ""

    if not items:
        answer = f"Found 0 triage incidents matching your query{filter_desc}."
        followups = ["Which merchants are at risk?", "What is the overall network status?"]
    else:
        top = items[:4]
        summaries = [
            (
                f"{it['triage_id']} ({it['merchant_id']}, {it['date']}, "
                f"{it['priority_band']} score {float(it['priority_score']):.1f}, "
                f"{it['anomaly_type']}, SLA {int(it['sla_hours'])}h, status {it['status']})"
            )
            for it in top
        ]
        answer = (
            f"Found {len(items)} triage incident(s){filter_desc}. "
            f"Highest priority items: {'; '.join(summaries)}."
        )
        followups = [
            f"Why was {top[0]['merchant_id']} flagged and what is its forecast?",
            "What are the operator playbooks and SLAs?",
            "Which merchants are at risk?",
        ]

    p1_n = sum(1 for x in items if str(x.get("priority_band")).upper() == "P1")
    p2_n = sum(1 for x in items if str(x.get("priority_band")).upper() == "P2")
    highlights = [
        {"label": "Matching Incidents", "value": str(len(items))},
        {"label": "P1 / P2 Breakdown", "value": f"P1: {p1_n} · P2: {p2_n}"},
    ]
    return {
        "question": question,
        "intent": "triage_incidents",
        "answer": answer,
        "highlights": highlights,
        "citations": [
            {
                "source": "triage",
                "ref": f"/api/triage{qs}",
                "label": f"Live triage queue{filter_desc}",
            }
        ],
        "suggested_followups": followups,
        "grounded": True,
    }


def _answer_model_comparison(question: str, repo: ArtifactRepository) -> dict[str, Any]:
    comp = repo.get_model_comparison()
    models = comp.get("models", [])
    selected_name = str(comp.get("selected_model", "hybrid_engine"))
    threshold = comp.get("threshold")

    selected_row = next(
        (m for m in models if m.get("model_name") == selected_name or m.get("selected")),
        models[0] if models else None,
    )
    if selected_row is None:
        return {
            "question": question,
            "intent": "model_comparison",
            "answer": "Model benchmark records are not available in the current repository.",
            "highlights": [],
            "citations": [
                {
                    "source": "model_comparison",
                    "ref": "/api/model-comparison",
                    "label": "Model benchmark report",
                }
            ],
            "suggested_followups": ["What is the overall network status?"],
            "grounded": True,
        }

    tau = float(threshold if threshold is not None else selected_row.get("threshold", 0.82))
    ep_prec = float(selected_row.get("episode_precision", 0.0))
    ep_rec = float(selected_row.get("episode_recall", 0.0))
    ep_f1 = float(selected_row.get("episode_f1", 0.0))
    day_prec = float(selected_row.get("day_precision", 0.0))
    day_rec = float(selected_row.get("day_recall", 0.0))
    day_f1 = float(selected_row.get("day_f1", 0.0))
    pr_auc = float(selected_row.get("pr_auc", 0.0))
    far = float(selected_row.get("false_alarm_rate", 0.0))

    others = [m for m in models if m.get("model_name") != selected_row.get("model_name")]
    other_bits = [
        (
            f"{m['model_name']} (episode F1 {_fmt_pct(m.get('episode_f1', 0.0))}, "
            f"day F1 {_fmt_pct(m.get('day_f1', 0.0))}, "
            f"episode precision {_fmt_pct(m.get('episode_precision', 0.0))})"
        )
        for m in others
    ]
    comp_clause = f" Competing baselines: {'; '.join(other_bits)}." if other_bits else ""

    answer = (
        f"{selected_row['model_name']} was selected at threshold τ = {tau:.2f} because it "
        f"delivers episode precision {_fmt_pct(ep_prec)}, episode recall {_fmt_pct(ep_rec)}, "
        f"episode F1 {_fmt_pct(ep_f1)}, day precision {_fmt_pct(day_prec)}, day recall "
        f"{_fmt_pct(day_rec)}, day F1 {_fmt_pct(day_f1)}, PR-AUC {pr_auc:.3f}, and a "
        f"{_fmt_pct(far, 2)} false alarm rate while generalizing to cold-start merchants."
        f"{comp_clause}"
    )

    return {
        "question": question,
        "intent": "model_comparison",
        "answer": answer,
        "highlights": [
            {"label": "Selected Model", "value": f"{selected_row['model_name']} (τ={tau:.2f})"},
            {
                "label": "Episode Precision / F1",
                "value": f"{_fmt_pct(ep_prec)} / {_fmt_pct(ep_f1)}",
            },
            {"label": "Day F1 / PR-AUC", "value": f"{_fmt_pct(day_f1)} / {pr_auc:.3f}"},
            {"label": "False Alarm Rate", "value": _fmt_pct(far, 2)},
        ],
        "citations": [
            {
                "source": "model_comparison",
                "ref": "/api/model-comparison",
                "label": "3-way detector benchmark comparison",
            }
        ],
        "suggested_followups": [
            "What is the overall network status?",
            "Show open P1 incidents",
            "Which merchants are at risk?",
        ],
        "grounded": True,
    }


def _answer_playbooks(question: str, lower_q: str) -> dict[str, Any]:
    playbooks = load_playbooks(_resolve_playbooks_path())
    specific = _extract_anomaly_type(lower_q)

    if specific and specific in playbooks:
        pb = playbooks[specific]
        sla = int(pb["sla_hours"])
        steps = "; ".join(pb["checklist"])
        answer = (
            f"Playbook for {specific} ({pb['title']}, SLA {sla}h): {pb['recommended_action']} "
            f"Diagnostic checklist: {steps}"
        )
        highlights = [
            {"label": "Anomaly Type", "value": specific},
            {"label": "Target SLA", "value": f"{sla}h" if sla > 0 else "Standard"},
        ]
    else:
        critical = [k for k, v in playbooks.items() if int(v["sla_hours"]) == 2]
        high = [k for k, v in playbooks.items() if int(v["sla_hours"]) == 4]
        medium = [k for k, v in playbooks.items() if int(v["sla_hours"]) == 8]
        answer = (
            f"SATIM Pulse defines {len(playbooks)} operational playbooks. "
            f"2h critical SLA: {', '.join(sorted(critical))}; "
            f"4h high SLA: {', '.join(sorted(high))}; "
            f"8h medium SLA: {', '.join(sorted(medium))}. "
            "Ask about any specific anomaly type for its full checklist."
        )
        highlights = [
            {"label": "Total Playbooks", "value": str(len(playbooks))},
            {"label": "Critical 2h SLA", "value": ", ".join(sorted(critical))},
        ]

    return {
        "question": question,
        "intent": "playbooks",
        "answer": answer,
        "highlights": highlights,
        "citations": [
            {
                "source": "playbooks",
                "ref": "/api/playbooks",
                "label": "SATIM Operational Playbooks (config/playbooks.yaml)",
            }
        ],
        "suggested_followups": [
            "Show open P1 incidents",
            "Which merchants are at risk?",
            "What is the overall network status?",
        ],
        "grounded": True,
    }


def _answer_overview(question: str, repo: ArtifactRepository) -> dict[str, Any]:
    portfolio = repo.get_portfolio_summary()
    run_sum = repo.get_run_summary()
    kpis = portfolio.get("network_kpis", {})

    total_merchants = int(kpis.get("total_merchants", 0))
    healthy = int(kpis.get("healthy_count", 0))
    watch = int(kpis.get("watch_count", 0))
    at_risk = int(kpis.get("at_risk_count", 0))
    total_tx = int(kpis.get("total_tx", 0))
    total_amt = float(kpis.get("total_amount_dzd", 0.0))
    reject_rate = float(kpis.get("avg_reject_rate", 0.0))
    test_anoms = int(kpis.get("test_anomaly_days", 0))
    open_p1 = int(kpis.get("open_p1_incidents", 0))
    tau = run_sum.get("threshold")
    tau_clause = f" at locked threshold τ = {float(tau):.2f}" if tau is not None else ""

    answer = (
        f"SATIM network status{tau_clause}: {total_merchants} active merchants "
        f"({healthy} healthy, {watch} watch, {at_risk} at risk), {total_tx:,} total transactions "
        f"worth {_fmt_dzd(total_amt)}, {_fmt_pct(reject_rate, 2)} average decline rate, "
        f"{test_anoms} flagged test anomaly day(s), and {open_p1} open P1 incident(s)."
    )

    sample_mid = _sample_merchant_id(repo)
    return {
        "question": question,
        "intent": "network_overview",
        "answer": answer,
        "highlights": [
            {"label": "Merchants", "value": f"{total_merchants} ({at_risk} at risk)"},
            {"label": "Volume", "value": f"{total_tx:,} tx · {_fmt_dzd(total_amt)}"},
            {"label": "Open P1 Incidents", "value": str(open_p1)},
            {"label": "Avg Decline Rate", "value": _fmt_pct(reject_rate, 2)},
        ],
        "citations": [
            {
                "source": "overview",
                "ref": "/api/overview",
                "label": "Portfolio KPIs & daily network summary",
            }
        ],
        "suggested_followups": [
            "Which merchants are at risk?",
            "Show open P1 incidents",
            f"Why was {sample_mid} flagged and what is its forecast?",
        ],
        "grounded": True,
    }


def _answer_fallback(question: str, repo: ArtifactRepository) -> dict[str, Any]:
    sample_mid = _sample_merchant_id(repo)
    return {
        "question": question,
        "intent": "fallback",
        "answer": (
            "I can only answer operational questions grounded in live SATIM Pulse telemetry: "
            "merchant health and 7-day forecasts, at-risk merchants, P1/P2/P3 triage incidents, "
            "detector benchmarks, operational playbooks, and network KPIs."
        ),
        "highlights": [],
        "citations": [
            {
                "source": "overview",
                "ref": "/api/overview",
                "label": "SATIM Pulse Operational Telemetry",
            }
        ],
        "suggested_followups": [
            "What is the overall network status?",
            "Which merchants are at risk?",
            "Show open P1 incidents",
            f"Why was {sample_mid} flagged and what is its forecast?",
        ],
        "grounded": True,
    }


def _verify_payload_clean(payload: dict[str, Any]) -> dict[str, Any]:
    serialized = json.dumps(payload, ensure_ascii=False)
    assert_clean(serialized)
    if contains_pan(serialized) or "masked_pan" in serialized:
        raise ValueError("PAN pattern blocked from operational assistant response.")
    return payload


def answer_question(question: str, repo: ArtifactRepository) -> dict[str, Any]:
    """Answer an operational question strictly from ``repo`` artifacts with zero LLM calls."""
    cleaned_q = question.strip()
    if len(cleaned_q) < 2:
        raise ValueError("Question must contain at least 2 non-whitespace characters.")

    assert_clean(cleaned_q)
    if contains_pan(cleaned_q) or "masked_pan" in cleaned_q.lower():
        raise ValueError("PAN-like digit pattern blocked from operational assistant.")

    lower_q = strip_accents(cleaned_q).lower()
    matched_mid = _find_merchant_id(cleaned_q, repo)
    if matched_mid:
        result = _answer_merchant_detail(cleaned_q, matched_mid, repo)
    elif any(kw in lower_q for kw in MODEL_KEYWORDS):
        result = _answer_model_comparison(cleaned_q, repo)
    elif any(kw in lower_q for kw in PLAYBOOK_KEYWORDS):
        result = _answer_playbooks(cleaned_q, lower_q)
    elif any(kw in lower_q for kw in AT_RISK_KEYWORDS):
        result = _answer_at_risk(cleaned_q, lower_q, repo)
    elif any(kw in lower_q for kw in TRIAGE_KEYWORDS) or _extract_anomaly_type(lower_q) is not None:
        result = _answer_triage(cleaned_q, lower_q, repo)
    elif any(kw in lower_q for kw in OVERVIEW_KEYWORDS):
        result = _answer_overview(cleaned_q, repo)
    else:
        result = _answer_fallback(cleaned_q, repo)

    return _verify_payload_clean(result)
