"""Grounded operator explanations and response playbooks (FR-A4, FR-X2)."""

from __future__ import annotations

import json
import math
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from satim.pipeline.privacy import contains_pan
from satim.wording import assert_clean

ANOMALY_TYPES: tuple[str, ...] = (
    "DROP_VOLUME",
    "ATYPICAL_SURGE",
    "SPIKE_DECLINED",
    "INTERRUPTION",
    "SPIKE_AMOUNT",
    "SPIKE_CANCELLED",
    "CHANNEL_SHIFT",
    "MULTIVARIATE_SHIFT",
    "COLD_START_DEVIATION",
    "NORMAL",
)

DRIVER_SIGNALS: tuple[str, ...] = (
    "s1_drop",
    "s2_surge",
    "s3_reject",
    "s4_interruption",
    "s5_atypical",
    "s6_cancel",
    "s7_channel_shift",
    "s8_multivariate",
    "s9_peer_coldstart",
)

ALLOWED_SLA_HOURS: frozenset[int] = frozenset({0, 2, 4, 8, 24})
MIN_DRIVER_SCORE: float = 0.30
MAX_DRIVERS: int = 3
NEUTRAL_SUMMARY: str = "Within normal operating range."
FALLBACK_TYPE: str = "MULTIVARIATE_SHIFT"

# signal -> (metric, observed column, baseline column)
SIGNAL_METRICS: dict[str, tuple[str, str, str | None]] = {
    "s1_drop": ("tx_count", "tx_count", "base_tx_count"),
    "s2_surge": ("tx_count", "tx_count", "base_tx_count"),
    "s3_reject": ("reject_rate", "reject_rate", "base_reject_rate"),
    # No past-only baseline exists for the longest silent stretch, so baseline stays null.
    "s4_interruption": ("max_gap_hours", "max_gap_hours", None),
    "s5_atypical": ("avg_ticket", "avg_ticket", "base_avg_ticket"),
    "s6_cancel": ("cancel_rate", "cancel_rate", "base_cancel_rate"),
    "s7_channel_shift": ("tx_count", "tx_count", "base_tx_count"),
    "s8_multivariate": ("tx_count", "tx_count", "base_tx_count"),
    "s9_peer_coldstart": ("tx_count", "tx_count", "base_tx_count"),
}

PLAYBOOK_COLUMNS: tuple[str, ...] = (
    "explanation_summary",
    "top_drivers_json",
    "playbook_title",
    "recommended_action",
    "sla_hours",
)


def _check_text(text: str, where: str) -> str:
    assert_clean(text)
    if contains_pan(text):
        raise ValueError(f"PAN-like pattern detected in {where}")
    return text


def _iter_strings(node: Any) -> Iterator[str]:
    if isinstance(node, str):
        yield node
    elif isinstance(node, Mapping):
        for key, val in node.items():
            yield str(key)
            yield from _iter_strings(val)
    elif isinstance(node, list | tuple):
        for item in node:
            yield from _iter_strings(item)


def _validate_playbook(name: str, entry: Any) -> dict[str, Any]:
    if not isinstance(entry, Mapping):
        raise ValueError(f"Playbook {name!r} must be a mapping")
    required = ("title", "recommended_action", "checklist", "sla_hours")
    missing = [k for k in required if k not in entry]
    if missing:
        raise ValueError(f"Playbook {name!r} missing field(s): {missing}")
    checklist = [str(item) for item in entry["checklist"] or []]
    if not 2 <= len(checklist) <= 3:
        raise ValueError(f"Playbook {name!r} checklist must have 2-3 steps")
    sla = int(entry["sla_hours"])
    if sla not in ALLOWED_SLA_HOURS:
        raise ValueError(f"Playbook {name!r} sla_hours={sla} not in {sorted(ALLOWED_SLA_HOURS)}")
    return {
        "title": str(entry["title"]),
        "recommended_action": str(entry["recommended_action"]),
        "checklist": checklist,
        "sla_hours": sla,
    }


def load_playbooks(path: Path) -> dict[str, dict[str, Any]]:
    """Load and validate operator playbooks; every string must pass the wording/PAN guards."""
    if not Path(path).is_file():
        raise FileNotFoundError(f"Playbooks file not found: {path}")
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    entries = raw.get("playbooks", raw) if isinstance(raw, Mapping) else {}

    for text in _iter_strings(entries):
        _check_text(text, f"playbooks file {Path(path).name}")

    missing_types = [t for t in ANOMALY_TYPES if t not in entries]
    if missing_types:
        raise ValueError(f"Playbooks missing anomaly type(s): {missing_types}")
    return {name: _validate_playbook(name, entries[name]) for name in ANOMALY_TYPES}


def _num(row: Mapping[str, Any], col: str | None) -> float | None:
    if col is None or col not in row:
        return None
    try:
        val = float(row[col])
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) else None


def _flag(row: Mapping[str, Any], col: str) -> bool:
    val = row.get(col, False)
    try:
        return bool(val) and not (isinstance(val, float) and math.isnan(val))
    except (TypeError, ValueError):
        return False


def _is_flagged(row: Mapping[str, Any]) -> bool:
    if "pred_anomaly" in row:
        val = _num(row, "pred_anomaly")
        return bool(val and val > 0)
    return str(row.get("anomaly_type", "NORMAL")) != "NORMAL"


def _select_drivers(row: Mapping[str, Any]) -> list[dict[str, Any]]:
    scored = [(sig, _num(row, sig) or 0.0) for sig in DRIVER_SIGNALS]
    primary = str(row.get("primary_signal", "none"))
    rank = sorted(
        range(len(scored)),
        key=lambda i: (scored[i][0] != primary, -scored[i][1], i),
    )
    active = [scored[i] for i in rank if scored[i][1] >= MIN_DRIVER_SCORE]
    if not active:
        best = max(range(len(scored)), key=lambda i: (scored[i][1], -i))
        active = [scored[best]]

    drivers: list[dict[str, Any]] = []
    for sig, score in active[:MAX_DRIVERS]:
        metric, obs_col, base_col = SIGNAL_METRICS[sig]
        if sig == "s4_interruption" and not _flag(row, "has_activity"):
            metric, obs_col, base_col = "tx_count", "tx_count", "base_tx_count"
        obs = _num(row, obs_col)
        base = _num(row, base_col)
        drivers.append(
            {
                "signal": sig,
                "score": round(min(max(score, 0.0), 1.0), 4),
                "metric": metric,
                "observed": None if obs is None else round(obs, 4),
                "baseline": None if base is None else round(base, 4),
            }
        )
    return drivers


def _fmt_count(val: float | None) -> str:
    if val is None:
        return "n/a"
    return f"{val:.0f}" if abs(val - round(val)) < 0.05 else f"{val:.1f}"


def _fmt_rate(val: float | None) -> str:
    return "n/a" if val is None else f"{100.0 * val:.1f}%"


def _fmt_money(val: float | None) -> str:
    return "n/a" if val is None else f"{val:,.0f} DZD"


def _pct_change(obs: float | None, base: float | None) -> str:
    if obs is None or base is None or base <= 0.0:
        return ""
    return f" ({100.0 * (obs - base) / base:+.0f}%)"


def _primary_phrase(drv: dict[str, Any], row: Mapping[str, Any], peer: bool) -> str:
    sig, obs, base = drv["signal"], drv["observed"], drv["baseline"]
    ref = "the peer category benchmark of" if peer else "a usual"
    tx = _num(row, "tx_count")
    base_tx = _num(row, "base_tx_count")
    if sig == "s4_interruption" and drv["metric"] == "tx_count":
        return f"0 transactions recorded against {ref} {_fmt_count(base)} per day"
    if sig == "s4_interruption":
        return (
            f"activity stopped for {_fmt_count(obs)} consecutive hours inside the usual "
            f"trading window ({_fmt_count(tx)} transactions against {ref} {_fmt_count(base_tx)})"
        )
    if sig == "s1_drop":
        return f"transactions fell to {_fmt_count(obs)} against {ref} {_fmt_count(base)}" + (
            _pct_change(obs, base)
        )
    if sig == "s2_surge":
        return f"transactions rose to {_fmt_count(obs)} against {ref} {_fmt_count(base)}" + (
            _pct_change(obs, base)
        )
    if sig == "s3_reject":
        return (
            f"declined rate reached {_fmt_rate(obs)} against {ref} {_fmt_rate(base)} "
            f"on {_fmt_count(tx)} transactions"
        )
    if sig == "s6_cancel":
        return (
            f"cancelled and refunded rate reached {_fmt_rate(obs)} against {ref} "
            f"{_fmt_rate(base)} on {_fmt_count(tx)} transactions"
        )
    if sig == "s5_atypical":
        return f"average ticket was {_fmt_money(obs)} against {ref} {_fmt_money(base)}"
    if sig == "s7_channel_shift":
        return (
            f"the payment channel mix shifted sharply ({_fmt_count(obs)} transactions "
            f"against {ref} {_fmt_count(base)})"
        )
    if sig == "s9_peer_coldstart":
        return (
            f"activity deviates from the peer category benchmark: {_fmt_count(obs)} "
            f"transactions against a peer level of {_fmt_count(base)}"
        )
    return (
        f"several indicators moved together (combined score {drv['score']:.2f}; "
        f"{_fmt_count(obs)} transactions against {ref} {_fmt_count(base)})"
    )


SECONDARY_LABELS: dict[str, str] = {
    "s1_drop": "volume drop",
    "s2_surge": "volume or amount surge",
    "s3_reject": "declined rate",
    "s4_interruption": "activity gap",
    "s5_atypical": "atypical ticket or card mix",
    "s6_cancel": "cancellation rate",
    "s7_channel_shift": "channel mix shift",
    "s8_multivariate": "combined indicator pattern",
    "s9_peer_coldstart": "peer benchmark deviation",
}


def _build_summary(drivers: list[dict[str, Any]], row: Mapping[str, Any]) -> str:
    peer = str(row.get("baseline_source", "own")) == "peer"
    first = _primary_phrase(drivers[0], row, peer)
    sentence_1 = first[0].upper() + first[1:] + "."

    clauses: list[str] = []
    if len(drivers) > 1:
        extra = ", ".join(
            f"{SECONDARY_LABELS[d['signal']]} ({d['score']:.2f})" for d in drivers[1:]
        )
        clauses.append(f"corroborated by {extra}")
    if peer:
        clauses.append("baseline taken from the peer category benchmark (new merchant)")
    if _flag(row, "is_holiday"):
        name = str(row.get("holiday_name") or "").strip()
        clauses.append(f"holiday context ({name})" if name else "holiday context")
    if not clauses:
        return sentence_1
    sentence_2 = "; ".join(clauses)
    return f"{sentence_1} {sentence_2[0].upper() + sentence_2[1:]}."


def _resolve_playbook(row: Mapping[str, Any], playbooks: Mapping[str, Any]) -> dict[str, Any]:
    a_type = str(row.get("anomaly_type", FALLBACK_TYPE))
    if a_type == "NORMAL" or a_type not in playbooks:
        a_type = FALLBACK_TYPE
    return dict(playbooks[a_type])


def explain_row(row: Mapping[str, Any], playbooks: dict[str, Any]) -> dict[str, Any]:
    """Build a grounded explanation, top drivers, and playbook for a single merchant-day."""
    if not _is_flagged(row):
        normal = playbooks["NORMAL"]
        return {
            "explanation_summary": NEUTRAL_SUMMARY,
            "top_drivers": [],
            "top_drivers_json": "[]",
            "playbook_title": str(normal["title"]),
            "recommended_action": str(normal["recommended_action"]),
            "checklist": list(normal["checklist"]),
            "sla_hours": 0,
        }

    drivers = _select_drivers(row)
    playbook = _resolve_playbook(row, playbooks)
    summary = _check_text(_build_summary(drivers, row), "explanation_summary")
    action = _check_text(str(playbook["recommended_action"]), "recommended_action")
    drivers_json = _check_text(
        json.dumps(drivers, ensure_ascii=False, separators=(",", ":")),
        "top_drivers_json",
    )
    return {
        "explanation_summary": summary,
        "top_drivers": drivers,
        "top_drivers_json": drivers_json,
        "playbook_title": _check_text(str(playbook["title"]), "playbook_title"),
        "recommended_action": action,
        "checklist": list(playbook["checklist"]),
        "sla_hours": int(playbook["sla_hours"]),
    }


def attach_explanations(df: pd.DataFrame, playbooks: dict[str, Any]) -> pd.DataFrame:
    """Return a copy of ``df`` with explanation, drivers JSON, and playbook columns."""
    out = df.copy()
    if out.empty:
        for col in PLAYBOOK_COLUMNS:
            out[col] = pd.Series(dtype="int64" if col == "sla_hours" else object)
        return out

    results = [explain_row(rec, playbooks) for rec in out.to_dict(orient="records")]
    for col in PLAYBOOK_COLUMNS:
        out[col] = [res[col] for res in results]
    out["sla_hours"] = out["sla_hours"].astype("int64")
    return out
