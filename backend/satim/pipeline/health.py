"""Merchant health scoring and portfolio-level analytics rollups (FR-O1, FR-O2, FR-M1)."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

from satim.pipeline.privacy import contains_pan
from satim.wording import assert_clean

HEALTH_COLUMNS: tuple[str, ...] = (
    "merchant_id",
    "category",
    "value_tier",
    "health_score",
    "health_status",
    "total_tx_30d",
    "total_amount_30d",
    "avg_reject_rate",
    "anomaly_days_count",
    "open_p1_count",
    "last_anomaly_date",
    "last_anomaly_type",
)

SEVERITY_PENALTY: dict[str, float] = {
    "critical": 8.0,
    "high": 5.5,
    "medium": 3.5,
    "low": 2.0,
    "none": 0.0,
}


def _empty_health_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "merchant_id": pd.Series(dtype=str),
            "category": pd.Series(dtype=str),
            "value_tier": pd.Series(dtype=str),
            "health_score": pd.Series(dtype=np.float64),
            "health_status": pd.Series(dtype=str),
            "total_tx_30d": pd.Series(dtype=np.int64),
            "total_amount_30d": pd.Series(dtype=np.float64),
            "avg_reject_rate": pd.Series(dtype=np.float64),
            "anomaly_days_count": pd.Series(dtype=np.int64),
            "open_p1_count": pd.Series(dtype=np.int64),
            "last_anomaly_date": pd.Series(dtype=str),
            "last_anomaly_type": pd.Series(dtype=str),
        },
        columns=list(HEALTH_COLUMNS),
    )


def _normalize_daily(daily_df: pd.DataFrame) -> pd.DataFrame:
    out = daily_df.copy()
    if out.empty:
        return out
    date_col = "day" if "day" in out.columns else "date"
    if date_col not in out.columns:
        raise ValueError("daily_df must contain a 'day' or 'date' column")
    out["merchant_id"] = out["merchant_id"].astype(str).str.strip()
    out["_day"] = pd.to_datetime(out[date_col]).dt.date
    out["tx_count"] = pd.to_numeric(out.get("tx_count", 0), errors="coerce").fillna(0).astype(int)
    out["amount_sum"] = pd.to_numeric(out.get("amount_sum", 0.0), errors="coerce").fillna(0.0)
    out["reject_rate"] = pd.to_numeric(out.get("reject_rate", 0.0), errors="coerce").fillna(0.0)
    out["cancel_rate"] = pd.to_numeric(out.get("cancel_rate", 0.0), errors="coerce").fillna(0.0)
    out["pred_anomaly"] = (
        pd.to_numeric(out.get("pred_anomaly", 0), errors="coerce").fillna(0).astype(int)
    )
    out["severity"] = (
        out["severity"].fillna("none").astype(str).str.lower()
        if "severity" in out.columns
        else "none"
    )
    out["anomaly_type"] = (
        out["anomaly_type"].fillna("NORMAL").astype(str)
        if "anomaly_type" in out.columns
        else "NORMAL"
    )
    return out


def _health_status(score: float) -> str:
    if score >= 80.0:
        return "healthy"
    if score >= 55.0:
        return "watch"
    return "at_risk"


def _weighted_rate(frame: pd.DataFrame, rate_col: str) -> float:
    if frame.empty:
        return 0.0
    tx = frame["tx_count"].to_numpy(dtype=np.float64)
    total_tx = float(tx.sum())
    if total_tx <= 0.0:
        return 0.0
    rates = np.clip(frame[rate_col].to_numpy(dtype=np.float64), 0.0, 1.0)
    return float(np.dot(rates, tx) / total_tx)


def _open_band_counts(triage_df: pd.DataFrame) -> tuple[dict[str, int], dict[str, int]]:
    if triage_df.empty or "merchant_id" not in triage_df.columns:
        return {}, {}
    work = triage_df.copy()
    work["merchant_id"] = work["merchant_id"].astype(str).str.strip()
    if "status" in work.columns:
        work = work[work["status"].astype(str).str.lower() == "open"]
    if work.empty or "priority_band" not in work.columns:
        return {}, {}
    bands = work["priority_band"].astype(str).str.upper()
    p1 = work.loc[bands == "P1"].groupby("merchant_id").size().to_dict()
    p2 = work.loc[bands == "P2"].groupby("merchant_id").size().to_dict()
    return {str(k): int(v) for k, v in p1.items()}, {str(k): int(v) for k, v in p2.items()}


def _compute_merchant_score(
    recent: pd.DataFrame,
    all_rows: pd.DataFrame,
    open_p1: int,
    open_p2: int,
    avg_rej: float,
    avg_can: float,
) -> float:
    recent_anom = recent[recent["pred_anomaly"] == 1]
    older_anom = all_rows[(all_rows["pred_anomaly"] == 1) & (~all_rows.index.isin(recent.index))]

    sev_penalty = sum(
        SEVERITY_PENALTY.get(str(s).lower(), 3.0) for s in recent_anom["severity"].tolist()
    )
    sev_penalty += 0.35 * sum(
        SEVERITY_PENALTY.get(str(s).lower(), 3.0) for s in older_anom["severity"].tolist()
    )
    sev_penalty = min(sev_penalty, 55.0)

    triage_penalty = min(open_p1 * 6.0, 24.0) + min(open_p2 * 3.0, 12.0)
    rej_penalty = min(max(0.0, avg_rej - 0.05) * 80.0, 15.0)
    can_penalty = min(max(0.0, avg_can - 0.05) * 60.0, 10.0)

    raw_score = 100.0 - sev_penalty - triage_penalty - rej_penalty - can_penalty
    return round(float(np.clip(raw_score, 0.0, 100.0)), 2)


def _validate_clean_strings(texts: list[str], context: str) -> None:
    for text in texts:
        assert_clean(text)
        if contains_pan(text) or "masked_pan" in text:
            raise ValueError(f"PAN exposure detected in {context}")


def build_merchant_health(
    daily_df: pd.DataFrame,
    merchants_df: pd.DataFrame,
    triage_df: pd.DataFrame,
) -> pd.DataFrame:
    """Compute per-merchant health score [0, 100] sorted most at-risk first."""
    daily = _normalize_daily(daily_df)
    if merchants_df.empty and daily.empty:
        return _empty_health_frame()

    meta: dict[str, tuple[str, str]] = {}
    if not daily.empty:
        cats = (
            daily["category"].fillna("other").astype(str)
            if "category" in daily.columns
            else pd.Series("other", index=daily.index)
        )
        for mid, cat in zip(daily["merchant_id"], cats, strict=True):
            meta.setdefault(str(mid), (str(cat), "medium"))

    if not merchants_df.empty:
        m_cats = (
            merchants_df["category"].fillna("other").astype(str)
            if "category" in merchants_df.columns
            else pd.Series("other", index=merchants_df.index)
        )
        m_tiers = (
            merchants_df["value_tier"].fillna("medium").astype(str).str.lower()
            if "value_tier" in merchants_df.columns
            else pd.Series("medium", index=merchants_df.index)
        )
        for mid, cat, tier in zip(
            merchants_df["merchant_id"].astype(str).str.strip(), m_cats, m_tiers, strict=True
        ):
            meta[mid] = (str(cat), str(tier))

    max_day: date | None = max(daily["_day"].tolist()) if not daily.empty else None
    cutoff_30d: date | None = (max_day - timedelta(days=29)) if max_day is not None else None
    p1_counts, p2_counts = _open_band_counts(triage_df)

    grouped = {str(mid): grp for mid, grp in daily.groupby("merchant_id", sort=False)}
    rows: list[dict[str, Any]] = []
    for mid in sorted(meta):
        cat, tier = meta[mid]
        m_all = grouped.get(mid, daily.iloc[0:0])
        m_recent = (
            m_all[m_all["_day"] >= cutoff_30d]
            if cutoff_30d is not None and not m_all.empty
            else m_all
        )

        tx_30d = int(m_recent["tx_count"].sum()) if not m_recent.empty else 0
        amt_30d = round(float(m_recent["amount_sum"].sum()), 2) if not m_recent.empty else 0.0
        avg_rej = round(_weighted_rate(m_recent, "reject_rate"), 6)
        avg_can = _weighted_rate(m_recent, "cancel_rate")

        anoms = m_all[m_all["pred_anomaly"] == 1] if not m_all.empty else m_all
        anom_count = int(len(anoms))
        if not anoms.empty:
            latest = anoms.sort_values("_day", kind="mergesort").iloc[-1]
            last_date = latest["_day"].isoformat()
            last_type = str(latest["anomaly_type"])
        else:
            last_date = ""
            last_type = ""

        open_p1 = p1_counts.get(mid, 0)
        open_p2 = p2_counts.get(mid, 0)
        score = _compute_merchant_score(m_recent, m_all, open_p1, open_p2, avg_rej, avg_can)

        rows.append(
            {
                "merchant_id": mid,
                "category": cat,
                "value_tier": tier,
                "health_score": score,
                "health_status": _health_status(score),
                "total_tx_30d": tx_30d,
                "total_amount_30d": amt_30d,
                "avg_reject_rate": avg_rej,
                "anomaly_days_count": anom_count,
                "open_p1_count": open_p1,
                "last_anomaly_date": last_date,
                "last_anomaly_type": last_type,
            }
        )

    out = pd.DataFrame(rows, columns=list(HEALTH_COLUMNS))
    out["total_tx_30d"] = out["total_tx_30d"].astype(np.int64)
    out["anomaly_days_count"] = out["anomaly_days_count"].astype(np.int64)
    out["open_p1_count"] = out["open_p1_count"].astype(np.int64)
    out = out.sort_values(
        by=["health_score", "merchant_id"],
        ascending=[True, True],
        kind="mergesort",
    ).reset_index(drop=True)

    text_vals: list[str] = []
    for col in ("merchant_id", "category", "value_tier", "health_status", "last_anomaly_type"):
        text_vals.extend(pd.unique(out[col].astype(str)).tolist())
    _validate_clean_strings(text_vals, "merchant_health")
    return out


def build_portfolio_summary(
    daily_df: pd.DataFrame,
    health_df: pd.DataFrame,
    triage_df: pd.DataFrame,
) -> dict[str, Any]:
    """Build JSON-serializable network KPIs, daily series, category & anomaly breakdowns."""
    daily = _normalize_daily(daily_df)

    status_counts = (
        health_df["health_status"].astype(str).value_counts().to_dict()
        if not health_df.empty and "health_status" in health_df.columns
        else {}
    )
    total_tx = int(daily["tx_count"].sum()) if not daily.empty else 0
    total_amt = round(float(daily["amount_sum"].sum()), 2) if not daily.empty else 0.0
    net_rej = round(_weighted_rate(daily, "reject_rate"), 6) if not daily.empty else 0.0

    if not daily.empty and "split" in daily.columns:
        test_anom_days = int(daily.loc[daily["split"].astype(str) == "test", "pred_anomaly"].sum())
    elif not daily.empty:
        test_anom_days = int(daily["pred_anomaly"].sum())
    else:
        test_anom_days = 0

    p1_counts, _ = _open_band_counts(triage_df)
    open_p1_total = int(sum(p1_counts.values()))

    network_kpis: dict[str, Any] = {
        "total_merchants": int(len(health_df)),
        "healthy_count": int(status_counts.get("healthy", 0)),
        "watch_count": int(status_counts.get("watch", 0)),
        "at_risk_count": int(status_counts.get("at_risk", 0)),
        "total_tx": total_tx,
        "total_amount_dzd": total_amt,
        "avg_reject_rate": net_rej,
        "test_anomaly_days": test_anom_days,
        "open_p1_incidents": open_p1_total,
    }

    daily_series: list[dict[str, Any]] = []
    if not daily.empty:
        for cur_day, grp in daily.groupby("_day", sort=True):
            daily_series.append(
                {
                    "date": cur_day.isoformat(),
                    "tx_count": int(grp["tx_count"].sum()),
                    "amount_sum": round(float(grp["amount_sum"].sum()), 2),
                    "reject_rate": round(_weighted_rate(grp, "reject_rate"), 6),
                    "anomaly_count": int(grp["pred_anomaly"].sum()),
                }
            )

    cat_map = (
        dict(
            zip(
                health_df["merchant_id"].astype(str),
                health_df["category"].astype(str),
                strict=True,
            )
        )
        if not health_df.empty
        else {}
    )
    if not daily.empty and "category" not in daily.columns:
        daily["category"] = daily["merchant_id"].map(cat_map).fillna("other")
    elif not daily.empty:
        daily["category"] = daily["category"].fillna(daily["merchant_id"].map(cat_map)).fillna(
            "other"
        )

    category_breakdown: list[dict[str, Any]] = []
    if not health_df.empty:
        for cat, h_grp in health_df.groupby("category", sort=True):
            cat_str = str(cat)
            d_grp = daily[daily["category"] == cat_str] if not daily.empty else daily
            category_breakdown.append(
                {
                    "category": cat_str,
                    "merchant_count": int(len(h_grp)),
                    "total_tx": int(d_grp["tx_count"].sum()) if not d_grp.empty else 0,
                    "total_amount_dzd": (
                        round(float(d_grp["amount_sum"].sum()), 2) if not d_grp.empty else 0.0
                    ),
                    "anomaly_days": int(d_grp["pred_anomaly"].sum()) if not d_grp.empty else 0,
                    "avg_health_score": round(float(h_grp["health_score"].mean()), 2),
                }
            )
        category_breakdown.sort(key=lambda item: (-item["merchant_count"], item["category"]))

    anomaly_type_breakdown: list[dict[str, Any]] = []
    if not daily.empty:
        flagged = daily[daily["pred_anomaly"] == 1]
        total_flagged = len(flagged)
        if total_flagged > 0:
            vc = flagged["anomaly_type"].astype(str).value_counts()
            for a_type, cnt in sorted(vc.items(), key=lambda kv: (-int(kv[1]), str(kv[0]))):
                anomaly_type_breakdown.append(
                    {
                        "anomaly_type": str(a_type),
                        "count": int(cnt),
                        "share": round(float(cnt) / float(total_flagged), 4),
                    }
                )

    summary = {
        "network_kpis": network_kpis,
        "daily_network_series": daily_series,
        "category_breakdown": category_breakdown,
        "anomaly_type_breakdown": anomaly_type_breakdown,
    }
    _validate_clean_strings([json.dumps(summary, sort_keys=True)], "portfolio_summary")
    return summary
