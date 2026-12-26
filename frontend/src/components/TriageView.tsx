import type { FormEvent } from "react";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowUpRight,
  CheckCircle2,
  Clock,
  Filter,
  History,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  X,
} from "lucide-react";

import { fetchAuditLog, fetchTriageQueue, patchTriageItem } from "../api/client";
import type {
  AuditLogEntry,
  DataSplit,
  TriageBand,
  TriageItem,
  TriageStatus,
} from "../api/types";
import { useGlassyViewMotion } from "../hooks/useGlassyMotion";
import { formatAnomalyLabel } from "../utils/format";

interface TriageViewProps {
  onTriageUpdated?: () => void;
  onSelectMerchant?: (merchantId: string) => void;
}

const ANOMALY_TYPE_OPTIONS: string[] = [
  "INTERRUPTION",
  "SPIKE_DECLINED",
  "DROP_VOLUME",
  "ATYPICAL_SURGE",
  "SPIKE_AMOUNT",
  "SPIKE_CANCELLED",
  "CHANNEL_SHIFT",
  "MULTIVARIATE_SHIFT",
  "COLD_START_DEVIATION",
];

const STATUS_OPTIONS: TriageStatus[] = [
  "open",
  "acknowledged",
  "in_progress",
  "resolved",
  "dismissed",
];

function bandBadgeClass(band: TriageBand): string {
  if (band === "P1") {
    return "bg-[#FFE2E5] text-[#B41827] border-[#F9BEC5] dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-500/30";
  }
  if (band === "P2") {
    return "bg-[#FFF4DE] text-[#B86100] border-[#FDE2B0] dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/30";
  }
  return "bg-[#F3E8FF] text-[#7B3FE4] border-[#E4CEFF] dark:bg-violet-500/15 dark:text-violet-300 dark:border-violet-500/30";
}

function statusPillClass(status: TriageStatus): string {
  switch (status) {
    case "open":
      return "bg-[#FFE2E5] text-[#B41827] border-[#F9BEC5] dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-500/30";
    case "acknowledged":
      return "bg-[#E0ECFF] text-[#1D5ED7] border-[#BBD6FF] dark:bg-sky-500/15 dark:text-sky-300 dark:border-sky-500/30";
    case "in_progress":
      return "bg-[#FFF4DE] text-[#B86100] border-[#FDE2B0] dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/30";
    case "resolved":
      return "bg-[#DCFCE7] text-[#15803D] border-[#BBF7D0] dark:bg-emerald-500/15 dark:text-emerald-300 dark:border-emerald-500/30";
    case "dismissed":
      return "bg-[var(--bg-subtle)] text-[var(--text-secondary)] border-[var(--border-hairline)]";
  }
}

function formatStatusLabel(status: string): string {
  return status.replace(/_/g, " ");
}

export function TriageView({ onTriageUpdated, onSelectMerchant }: TriageViewProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [bandFilter, setBandFilter] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [typeFilter, setTypeFilter] = useState<string>("");
  const [splitFilter, setSplitFilter] = useState<string>("");

  const [items, setItems] = useState<TriageItem[]>([]);
  const [counts, setCounts] = useState<{ P1: number; P2: number; P3: number }>({
    P1: 0,
    P2: 0,
    P3: 0,
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [selected, setSelected] = useState<TriageItem | null>(null);
  const [formStatus, setFormStatus] = useState<TriageStatus>("open");
  const [formAssignee, setFormAssignee] = useState("");
  const [formNote, setFormNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null);

  const [auditEntries, setAuditEntries] = useState<AuditLogEntry[]>([]);
  const [auditLoading, setAuditLoading] = useState(false);

  const loadQueue = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await fetchTriageQueue({
        priority_band: (bandFilter || undefined) as TriageBand | undefined,
        status: (statusFilter || undefined) as TriageStatus | undefined,
        anomaly_type: typeFilter || undefined,
        split: (splitFilter || undefined) as DataSplit | undefined,
      });
      setItems(response.items);
      setCounts(response.counts);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load triage queue.");
    } finally {
      setLoading(false);
    }
  }, [bandFilter, statusFilter, typeFilter, splitFilter]);

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  const loadAuditFor = useCallback(async (triageId: string) => {
    setAuditLoading(true);
    try {
      const res = await fetchAuditLog({ triage_id: triageId, limit: 25 });
      setAuditEntries(res.items);
    } catch {
      setAuditEntries([]);
    } finally {
      setAuditLoading(false);
    }
  }, []);

  const openDrawer = (item: TriageItem) => {
    setSelected(item);
    setFormStatus(item.status);
    setFormAssignee(item.assignee ?? "");
    setFormNote(item.note ?? "");
    setSaveError(null);
    setSaveSuccess(null);
    void loadAuditFor(item.triage_id);
  };

  const closeDrawer = useCallback(() => {
    setSelected(null);
    setSaveError(null);
    setSaveSuccess(null);
  }, []);

  useEffect(() => {
    if (!selected) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        closeDrawer();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [selected, closeDrawer]);

  const handleResetFilters = () => {
    setBandFilter("");
    setStatusFilter("");
    setTypeFilter("");
    setSplitFilter("");
  };

  const handleSave = async (event: FormEvent) => {
    event.preventDefault();
    if (!selected) return;
    setSaving(true);
    setSaveError(null);
    setSaveSuccess(null);

    try {
      const updated = await patchTriageItem(selected.triage_id, {
        status: formStatus,
        assignee: formAssignee.trim() || null,
        note: formNote.trim() || null,
      });
      setSelected(updated);
      setItems((prev) =>
        prev.map((row) => (row.triage_id === updated.triage_id ? updated : row))
      );
      setSaveSuccess("Incident status and audit trail updated.");
      await loadAuditFor(updated.triage_id);
      onTriageUpdated?.();
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Could not save triage update.");
    } finally {
      setSaving(false);
    }
  };

  const hasActiveFilters = Boolean(bandFilter || statusFilter || typeFilter || splitFilter);

  useGlassyViewMotion(containerRef, [loading, items.length]);

  return (
    <div ref={containerRef} className="space-y-5" data-testid="tab-panel-triage">
      {/* Bento Filter Bar */}
      <section
        data-gd-enter
        className="satim-card p-5"
        aria-label="Triage filters"
      >
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="flex flex-wrap items-end gap-3">
            <div className="flex items-center gap-1.5 self-center pr-1 text-xs font-bold text-[var(--text-primary)]">
              <Filter className="h-3.5 w-3.5 text-[var(--brand-crimson)]" aria-hidden="true" />
              <span>Filters</span>
            </div>

            <label className="flex flex-col gap-1 text-[11px] font-semibold text-[var(--text-muted)]">
              <span>Priority</span>
              <select
                aria-label="Priority band"
                value={bandFilter}
                onChange={(e) => setBandFilter(e.target.value)}
                className="h-9 rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3 text-xs font-semibold text-[var(--text-primary)] transition-colors hover:border-[var(--brand-crimson)]/40 focus:border-[var(--brand-crimson)] focus:bg-[var(--bg-surface)] focus:outline-none"
              >
                <option value="">All priorities</option>
                <option value="P1">P1 — Critical</option>
                <option value="P2">P2 — High</option>
                <option value="P3">P3 — Standard</option>
              </select>
            </label>

            <label className="flex flex-col gap-1 text-[11px] font-semibold text-[var(--text-muted)]">
              <span>Status</span>
              <select
                aria-label="Status filter"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="h-9 rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3 text-xs font-semibold text-[var(--text-primary)] transition-colors hover:border-[var(--brand-crimson)]/40 focus:border-[var(--brand-crimson)] focus:bg-[var(--bg-surface)] focus:outline-none"
              >
                <option value="">All statuses</option>
                {STATUS_OPTIONS.map((st) => (
                  <option key={st} value={st}>
                    {formatStatusLabel(st)}
                  </option>
                ))}
              </select>
            </label>

            <label className="flex flex-col gap-1 text-[11px] font-semibold text-[var(--text-muted)]">
              <span>Anomaly Type</span>
              <select
                aria-label="Anomaly type"
                value={typeFilter}
                onChange={(e) => setTypeFilter(e.target.value)}
                className="h-9 rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3 text-xs font-semibold text-[var(--text-primary)] transition-colors hover:border-[var(--brand-crimson)]/40 focus:border-[var(--brand-crimson)] focus:bg-[var(--bg-surface)] focus:outline-none"
              >
                <option value="">All types</option>
                {ANOMALY_TYPE_OPTIONS.map((code) => (
                  <option key={code} value={code}>
                    {formatAnomalyLabel(code)}
                  </option>
                ))}
              </select>
            </label>

            <label className="flex flex-col gap-1 text-[11px] font-semibold text-[var(--text-muted)]">
              <span>Split</span>
              <select
                aria-label="Data split"
                value={splitFilter}
                onChange={(e) => setSplitFilter(e.target.value)}
                className="h-9 rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3 text-xs font-semibold text-[var(--text-primary)] transition-colors hover:border-[var(--brand-crimson)]/40 focus:border-[var(--brand-crimson)] focus:bg-[var(--bg-surface)] focus:outline-none"
              >
                <option value="">All splits</option>
                <option value="test">Test window</option>
                <option value="train">Training history</option>
              </select>
            </label>

            {hasActiveFilters ? (
              <button
                type="button"
                onClick={handleResetFilters}
                className="satim-btn-ghost h-9 gap-1 px-3.5 text-xs font-semibold"
              >
                <RotateCcw className="h-3 w-3" aria-hidden="true" />
                Reset
              </button>
            ) : null}
          </div>

          <div className="flex items-center gap-2 text-xs font-bold tabular-nums">
            <span
              data-gd-count={counts.P1}
              data-gd-prefix="P1: "
              className="rounded-xl border border-[#F9BEC5] bg-[#FFE2E5] px-3 py-1.5 text-[#B41827] dark:border-rose-500/30 dark:bg-rose-500/15 dark:text-rose-300"
            >
              P1: {counts.P1}
            </span>
            <span
              data-gd-count={counts.P2}
              data-gd-prefix="P2: "
              className="rounded-xl border border-[#FDE2B0] bg-[#FFF4DE] px-3 py-1.5 text-[#B86100] dark:border-amber-500/30 dark:bg-amber-500/15 dark:text-amber-300"
            >
              P2: {counts.P2}
            </span>
            <span
              data-gd-count={counts.P3}
              data-gd-prefix="P3: "
              className="rounded-xl border border-[#E4CEFF] bg-[#F3E8FF] px-3 py-1.5 text-[#7B3FE4] dark:border-violet-500/30 dark:bg-violet-500/15 dark:text-violet-300"
            >
              P3: {counts.P3}
            </span>
          </div>
        </div>
      </section>

      {/* Queue Body */}
      {loading ? (
        <div className="satim-card space-y-3 p-6" aria-busy="true">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="h-11 animate-pulse rounded-xl bg-[var(--bg-subtle)]" />
          ))}
        </div>
      ) : error ? (
        <div
          className="satim-card flex items-center justify-between border-[#F9BEC5] bg-[#FFE2E5]/70 p-5 dark:border-rose-500/30 dark:bg-rose-500/10"
          role="alert"
        >
          <p className="text-sm font-medium text-[#9E111E] dark:text-rose-300">{error}</p>
          <button
            type="button"
            onClick={() => void loadQueue()}
            className="satim-btn-primary h-9 gap-1.5 px-4 text-xs font-semibold"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Retry
          </button>
        </div>
      ) : items.length === 0 ? (
        <div className="satim-card px-6 py-14 text-center">
          <p className="text-sm font-bold text-[var(--text-primary)]">
            No triage items match the selected filters.
          </p>
          <p className="mt-1 text-xs text-[var(--text-muted)]">
            Adjust or reset the filters above to inspect other operational incidents.
          </p>
        </div>
      ) : (
        <section
          data-gd-enter
          className="satim-card overflow-hidden"
          aria-label="Prioritized triage queue"
        >
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-[var(--border-hairline)] bg-[var(--bg-subtle)]/70 text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                  <th className="py-3.5 pl-5 pr-3">Priority</th>
                  <th className="px-3 py-3.5">Merchant</th>
                  <th className="px-3 py-3.5">Date</th>
                  <th className="px-3 py-3.5">Incident Type</th>
                  <th className="px-3 py-3.5 text-right">Episode</th>
                  <th className="px-3 py-3.5 text-right">SLA</th>
                  <th className="px-3 py-3.5">Status</th>
                  <th className="px-3 py-3.5">Assignee</th>
                  <th className="py-3.5 pl-3 pr-5">Summary</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-hairline)] tabular-nums">
                {items.map((item) => (
                  <tr
                    key={item.triage_id}
                    data-gd-row
                    onClick={() => openDrawer(item)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        openDrawer(item);
                      }
                    }}
                    tabIndex={0}
                    className="cursor-pointer transition-colors duration-150 hover:bg-[var(--bg-subtle)]/65 focus:bg-[var(--brand-crimson-soft)]/50 focus:outline-none"
                  >
                    <td className="whitespace-nowrap py-3.5 pl-5 pr-3">
                      <span
                        className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-0.5 text-[11px] font-bold ${bandBadgeClass(
                          item.priority_band
                        )}`}
                      >
                        <span>{item.priority_band}</span>
                        <span data-gd-count={item.priority_score.toFixed(1)} data-gd-decimals="1">
                          {item.priority_score.toFixed(1)}
                        </span>
                      </span>
                    </td>
                    <td className="whitespace-nowrap px-3 py-3.5">
                      {onSelectMerchant ? (
                        <button
                          type="button"
                          aria-label={`Inspect merchant ${item.merchant_id}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            onSelectMerchant(item.merchant_id);
                          }}
                          className="inline-flex items-center gap-1 font-bold text-[var(--brand-crimson)] hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--brand-crimson)]/40"
                        >
                          <span>{item.merchant_id}</span>
                          <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                        </button>
                      ) : (
                        <p className="font-bold text-[var(--text-primary)]">{item.merchant_id}</p>
                      )}
                      <p className="text-[11px] text-[var(--text-muted)]">{item.category}</p>
                    </td>
                    <td className="whitespace-nowrap px-3 py-3.5 text-[var(--text-secondary)]">
                      {item.date}
                    </td>
                    <td className="whitespace-nowrap px-3 py-3.5">
                      <span className="font-semibold text-[var(--text-primary)]">
                        {formatAnomalyLabel(item.anomaly_type)}
                      </span>
                    </td>
                    <td
                      data-gd-count={item.episode_length}
                      data-gd-suffix="d"
                      className="whitespace-nowrap px-3 py-3.5 text-right text-[var(--text-muted)]"
                    >
                      {item.episode_length}d
                    </td>
                    <td
                      data-gd-count={item.sla_hours}
                      data-gd-suffix="h"
                      className="whitespace-nowrap px-3 py-3.5 text-right font-bold text-[var(--text-primary)]"
                    >
                      {item.sla_hours}h
                    </td>
                    <td className="whitespace-nowrap px-3 py-3.5">
                      <span
                        className={`inline-block rounded-lg border px-2.5 py-0.5 text-[11px] font-semibold capitalize ${statusPillClass(
                          item.status
                        )}`}
                      >
                        {formatStatusLabel(item.status)}
                      </span>
                    </td>
                    <td className="whitespace-nowrap px-3 py-3.5 text-[var(--text-secondary)]">
                      {item.assignee ?? "—"}
                    </td>
                    <td className="max-w-xs truncate py-3.5 pl-3 pr-5 text-[var(--text-secondary)]">
                      {item.explanation_summary}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Slide-over Operator Action Drawer */}
      {selected ? (
        <div
          className="fixed inset-0 z-50 flex justify-end"
          role="dialog"
          aria-modal="true"
          aria-label="Operator Action Drawer"
        >
          <div
            className="animate-backdrop-enter fixed inset-0 bg-[#0B0D12]/45 backdrop-blur-sm"
            onClick={closeDrawer}
          />
          <div className="animate-drawer-enter relative z-10 flex h-full w-full max-w-lg flex-col rounded-l-[24px] border-l border-[var(--border-hairline)] bg-[var(--bg-surface)] shadow-drawer">
            <div className="flex items-start justify-between border-b border-[var(--border-hairline)] px-6 py-5">
              <div>
                <div className="flex items-center gap-2">
                  <span
                    className={`rounded-lg border px-2.5 py-0.5 text-[11px] font-bold tabular-nums ${bandBadgeClass(
                      selected.priority_band
                    )}`}
                  >
                    {selected.priority_band} · {selected.priority_score.toFixed(1)}
                  </span>
                  <span className="font-mono text-xs text-[var(--text-muted)]">
                    {selected.triage_id}
                  </span>
                </div>
                <h2 className="motion-blur-diagonal mt-2 text-lg font-bold tracking-tight text-[var(--text-primary)]">
                  {selected.merchant_id} — {formatAnomalyLabel(selected.anomaly_type)}
                </h2>
                <p className="mt-1 text-xs text-[var(--text-muted)] tabular-nums">
                  {selected.date} · Episode {selected.episode_id} ({selected.episode_length}d) ·
                  Score {selected.anomaly_score.toFixed(3)} · SLA {selected.sla_hours}h
                </p>
              </div>
              <button
                type="button"
                onClick={closeDrawer}
                aria-label="Close drawer"
                className="satim-btn-ghost h-8 w-8"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5">
              {onSelectMerchant ? (
                <button
                  type="button"
                  onClick={() => {
                    const targetId = selected.merchant_id;
                    closeDrawer();
                    onSelectMerchant(targetId);
                  }}
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl border border-[var(--brand-crimson)]/25 bg-[var(--brand-crimson-soft)] px-4 py-2.5 text-xs font-bold text-[var(--brand-crimson-soft-text)] transition hover:opacity-90"
                >
                  <span>Inspect Merchant &amp; 7-Day Forecast</span>
                  <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              ) : null}

              {/* Grounded Explanation */}
              <div className="rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] p-4">
                <p className="text-[11px] font-bold uppercase tracking-wider text-[var(--text-muted)]">
                  Grounded Signal Summary
                </p>
                <p className="mt-1.5 text-sm leading-relaxed text-[var(--text-primary)]">
                  {selected.explanation_summary}
                </p>
              </div>

              {/* Recommended SATIM Action */}
              <div className="rounded-2xl border border-[var(--brand-crimson)]/25 bg-[var(--brand-crimson-soft)]/70 p-4">
                <div className="flex items-center justify-between gap-2">
                  <p className="inline-flex items-center gap-1.5 text-xs font-bold text-[var(--text-primary)]">
                    <ShieldCheck
                      className="h-4 w-4 text-[var(--brand-crimson)]"
                      aria-hidden="true"
                    />
                    Recommended Action — {selected.playbook_title}
                  </p>
                  <span className="inline-flex items-center gap-1 text-[11px] font-bold text-[var(--brand-crimson)] tabular-nums">
                    <Clock className="h-3 w-3" aria-hidden="true" />
                    SLA {selected.sla_hours}h
                  </span>
                </div>
                <p className="mt-1.5 text-sm leading-relaxed text-[var(--text-secondary)]">
                  {selected.recommended_action}
                </p>
              </div>

              {/* Operator Update Form */}
              <form onSubmit={(e) => void handleSave(e)} className="space-y-4">
                <h3 className="text-[11px] font-bold uppercase tracking-wider text-[var(--text-muted)]">
                  Operator Action
                </h3>

                {saveError ? (
                  <div
                    role="alert"
                    className="rounded-xl border border-[#F9BEC5] bg-[#FFE2E5] px-4 py-3 text-xs font-semibold text-[#9E111E] dark:border-rose-500/30 dark:bg-rose-500/15 dark:text-rose-300"
                  >
                    {saveError}
                  </div>
                ) : null}

                {saveSuccess ? (
                  <div className="flex items-center gap-1.5 rounded-xl border border-[#BBF7D0] bg-[#DCFCE7] px-4 py-3 text-xs font-semibold text-[#15803D] dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-300">
                    <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>{saveSuccess}</span>
                  </div>
                ) : null}

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <label
                      htmlFor="triage-status"
                      className="block text-xs font-semibold text-[var(--text-secondary)]"
                    >
                      Status
                    </label>
                    <select
                      id="triage-status"
                      value={formStatus}
                      onChange={(e) => setFormStatus(e.target.value as TriageStatus)}
                      className="mt-1.5 h-9 w-full rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3 text-xs font-semibold text-[var(--text-primary)] focus:border-[var(--brand-crimson)] focus:bg-[var(--bg-surface)] focus:outline-none"
                    >
                      {STATUS_OPTIONS.map((st) => (
                        <option key={st} value={st}>
                          {formatStatusLabel(st)}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label
                      htmlFor="triage-assignee"
                      className="block text-xs font-semibold text-[var(--text-secondary)]"
                    >
                      Assignee
                    </label>
                    <input
                      id="triage-assignee"
                      type="text"
                      value={formAssignee}
                      onChange={(e) => setFormAssignee(e.target.value)}
                      placeholder="e.g. ops_amina"
                      className="mt-1.5 h-9 w-full rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--brand-crimson)] focus:bg-[var(--bg-surface)] focus:outline-none"
                    />
                  </div>
                </div>

                <div>
                  <label
                    htmlFor="triage-note"
                    className="block text-xs font-semibold text-[var(--text-secondary)]"
                  >
                    Operator note
                  </label>
                  <textarea
                    id="triage-note"
                    rows={3}
                    value={formNote}
                    onChange={(e) => setFormNote(e.target.value)}
                    placeholder="Record operational checks (TPE heartbeat, acquirer response, merchant contact)..."
                    className="mt-1.5 w-full rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3 py-2 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--brand-crimson)] focus:bg-[var(--bg-surface)] focus:outline-none"
                  />
                </div>

                <div className="flex items-center justify-end gap-2 pt-1">
                  <button
                    type="button"
                    onClick={closeDrawer}
                    className="satim-btn-ghost h-9 px-4 text-xs font-semibold"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={saving}
                    className="satim-btn-primary h-9 px-5 text-xs font-semibold disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {saving ? "Saving…" : "Save update"}
                  </button>
                </div>
              </form>

              {/* Audit History */}
              <div className="border-t border-[var(--border-hairline)] pt-4">
                <h3 className="inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-[var(--text-muted)]">
                  <History className="h-3.5 w-3.5" aria-hidden="true" />
                  Audit History
                </h3>
                {auditLoading ? (
                  <p className="mt-2 text-xs text-[var(--text-muted)]">Loading audit entries…</p>
                ) : auditEntries.length === 0 ? (
                  <p className="mt-2 text-xs text-[var(--text-muted)]">
                    No operator updates recorded for this incident yet.
                  </p>
                ) : (
                  <ol className="mt-3 space-y-2.5">
                    {auditEntries.map((entry) => (
                      <li
                        key={entry.id}
                        className="rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3.5 py-3 text-xs"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-bold text-[var(--text-primary)]">
                            {entry.old_status ?? "open"} → {entry.new_status ?? "open"}
                          </span>
                          <span className="font-mono text-[10px] text-[var(--text-muted)]">
                            {entry.created_at}
                          </span>
                        </div>
                        {entry.assignee ? (
                          <p className="mt-0.5 text-[11px] text-[var(--text-muted)]">
                            Assignee:{" "}
                            <span className="font-semibold text-[var(--text-primary)]">
                              {entry.assignee}
                            </span>
                          </p>
                        ) : null}
                        {entry.note ? (
                          <p className="mt-1 text-[var(--text-secondary)]">{entry.note}</p>
                        ) : null}
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
