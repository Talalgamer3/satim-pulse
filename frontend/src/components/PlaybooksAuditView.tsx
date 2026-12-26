import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  BookOpen,
  CheckSquare,
  ClipboardList,
  Clock,
  RefreshCw,
  Search,
  ShieldAlert,
} from "lucide-react";

import { fetchAuditLog, fetchPlaybooks } from "../api/client";
import type { AuditLogEntry, PlaybookEntry } from "../api/types";
import { useGlassyViewMotion } from "../hooks/useGlassyMotion";
import { formatAnomalyLabel } from "../utils/format";
import { LiquidGlassTabs } from "./LiquidGlassTabs";

type PlaybookSeverity = "critical" | "high" | "medium" | "low";
type SeverityFilter = "all" | PlaybookSeverity;

interface EnrichedPlaybook {
  anomalyType: string;
  label: string;
  entry: PlaybookEntry;
  severity: PlaybookSeverity;
  severityRank: number;
  escalationPath: string;
}

const SEVERITY_FILTERS: Array<{ value: SeverityFilter; label: string }> = [
  { value: "all", label: "All" },
  { value: "critical", label: "Critical" },
  { value: "high", label: "High" },
  { value: "medium", label: "Medium" },
  { value: "low", label: "Low" },
];

const SEVERITY_BADGE_STYLES: Record<PlaybookSeverity, string> = {
  critical:
    "bg-[#FFE2E5] text-[#B41827] border-[#F9BEC5] dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-500/30",
  high:
    "bg-[#FFF4DE] text-[#B86100] border-[#FDE2B0] dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/30",
  medium:
    "bg-[#E0ECFF] text-[#1D5ED7] border-[#BBD6FF] dark:bg-sky-500/15 dark:text-sky-300 dark:border-sky-500/30",
  low:
    "bg-[#DCFCE7] text-[#15803D] border-[#BBF7D0] dark:bg-emerald-500/15 dark:text-emerald-300 dark:border-emerald-500/30",
};

const SEVERITY_LABELS: Record<PlaybookSeverity, string> = {
  critical: "Critical",
  high: "High",
  medium: "Medium",
  low: "Low",
};

const STATUS_PILL_STYLES: Record<string, string> = {
  open:
    "bg-[#FFE2E5] text-[#B41827] border-[#F9BEC5] dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-500/30",
  acknowledged:
    "bg-[#E0ECFF] text-[#1D5ED7] border-[#BBD6FF] dark:bg-sky-500/15 dark:text-sky-300 dark:border-sky-500/30",
  in_progress:
    "bg-[#FFF4DE] text-[#B86100] border-[#FDE2B0] dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/30",
  resolved:
    "bg-[#DCFCE7] text-[#15803D] border-[#BBF7D0] dark:bg-emerald-500/15 dark:text-emerald-300 dark:border-emerald-500/30",
  dismissed:
    "bg-[var(--bg-subtle)] text-[var(--text-secondary)] border-[var(--border-hairline)]",
};

function deriveSeverity(slaHours: number): {
  severity: PlaybookSeverity;
  rank: number;
  escalationPath: string;
} {
  if (slaHours > 0 && slaHours <= 2) {
    return {
      severity: "critical",
      rank: 0,
      escalationPath: "SATIM Switch Ops L2 → Acquiring Bank Incident Desk (immediate)",
    };
  }
  if (slaHours > 2 && slaHours <= 4) {
    return {
      severity: "high",
      rank: 1,
      escalationPath: "Acquiring Bank Technical Desk → Merchant Support Lead",
    };
  }
  if (slaHours > 4 && slaHours <= 8) {
    return {
      severity: "medium",
      rank: 2,
      escalationPath: "Merchant Support Desk → Acquirer Gateway Operations",
    };
  }
  return {
    severity: "low",
    rank: slaHours === 0 ? 4 : 3,
    escalationPath:
      slaHours === 0
        ? "Standard automated monitoring — no escalation required"
        : "Merchant Onboarding & Monitoring Desk (next-day review)",
  };
}

function formatTimestamp(iso: string): string {
  if (!iso) return "—";
  const normalized = iso.replace("T", " ").replace(/\.\d+/, "");
  return normalized.endsWith("Z") ? `${normalized.slice(0, -1)} UTC` : normalized;
}

function formatStatusBadge(status: string | null): string {
  if (!status) return "—";
  return status.replace(/_/g, " ");
}

function PlaybooksSkeleton() {
  return (
    <div className="space-y-6" data-testid="playbooks-loading" aria-busy="true">
      <div className="satim-card animate-pulse p-6">
        <div className="h-5 w-56 rounded-lg bg-[var(--bg-subtle)]" />
        <div className="mt-5 grid grid-cols-1 gap-4 lg:grid-cols-2">
          {[0, 1, 2, 3].map((idx) => (
            <div key={idx} className="h-44 rounded-2xl bg-[var(--bg-subtle)]" />
          ))}
        </div>
      </div>
      <div className="satim-card animate-pulse p-6">
        <div className="h-5 w-48 rounded-lg bg-[var(--bg-subtle)]" />
        <div className="mt-4 space-y-2.5">
          {[0, 1, 2].map((idx) => (
            <div key={idx} className="h-10 rounded-xl bg-[var(--bg-subtle)]" />
          ))}
        </div>
      </div>
    </div>
  );
}

export function PlaybooksAuditView() {
  const containerRef = useRef<HTMLElement | null>(null);
  const [playbooksMap, setPlaybooksMap] = useState<Record<string, PlaybookEntry>>({});
  const [auditEntries, setAuditEntries] = useState<AuditLogEntry[]>([]);
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [severityFilter, setSeverityFilter] = useState<SeverityFilter>("all");
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshingAudit, setRefreshingAudit] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [auditError, setAuditError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    setAuditError(null);
    try {
      const [pbRes, auditRes] = await Promise.all([
        fetchPlaybooks(),
        fetchAuditLog({ limit: 100 }),
      ]);
      setPlaybooksMap(pbRes.items ?? {});
      setAuditEntries(auditRes.items ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load playbooks and audit log");
    } finally {
      setLoading(false);
    }
  }, []);

  const refreshAudit = useCallback(async () => {
    setRefreshingAudit(true);
    setAuditError(null);
    try {
      const auditRes = await fetchAuditLog({ limit: 100 });
      setAuditEntries(auditRes.items ?? []);
    } catch (err) {
      setAuditError(err instanceof Error ? err.message : "Failed to refresh audit log");
    } finally {
      setRefreshingAudit(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const enrichedPlaybooks = useMemo<EnrichedPlaybook[]>(() => {
    return Object.entries(playbooksMap)
      .map(([anomalyType, entry]) => {
        const meta = deriveSeverity(entry.sla_hours);
        return {
          anomalyType,
          label: formatAnomalyLabel(anomalyType),
          entry,
          severity: meta.severity,
          severityRank: meta.rank,
          escalationPath: meta.escalationPath,
        };
      })
      .sort((a, b) => {
        if (a.severityRank !== b.severityRank) return a.severityRank - b.severityRank;
        return a.anomalyType.localeCompare(b.anomalyType);
      });
  }, [playbooksMap]);

  const filteredPlaybooks = useMemo<EnrichedPlaybook[]>(() => {
    const q = searchQuery.trim().toLowerCase();
    return enrichedPlaybooks.filter((pb) => {
      if (severityFilter !== "all" && pb.severity !== severityFilter) return false;
      if (!q) return true;
      const haystack = [
        pb.anomalyType,
        pb.label,
        pb.entry.title,
        pb.entry.recommended_action,
        pb.escalationPath,
        ...pb.entry.checklist,
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [enrichedPlaybooks, searchQuery, severityFilter]);

  useGlassyViewMotion(containerRef, [loading]);

  return (
    <section
      ref={containerRef}
      className="space-y-6"
      aria-label="Playbooks & Audit workspace"
      data-testid="tab-panel-playbooks"
    >
      {loading ? (
        <PlaybooksSkeleton />
      ) : error ? (
        <div
          role="alert"
          className="satim-card flex flex-col items-start justify-between gap-4 border-[#F9BEC5] bg-[#FFE2E5]/70 p-6 dark:border-rose-500/30 dark:bg-rose-500/10 sm:flex-row sm:items-center"
        >
          <div className="flex items-start gap-3">
            <AlertTriangle
              className="mt-0.5 h-5 w-5 shrink-0 text-[var(--brand-crimson)]"
              aria-hidden="true"
            />
            <div>
              <h2 className="text-sm font-bold text-[var(--text-primary)]">
                Unable to load operational playbooks &amp; audit log
              </h2>
              <p className="mt-0.5 text-xs text-[#9E111E] dark:text-rose-300">{error}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => void loadAll()}
            className="satim-btn-primary h-9 gap-1.5 px-4 text-xs font-semibold"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Retry
          </button>
        </div>
      ) : (
        <>
          {/* Operational Playbooks Catalog */}
          <div data-gd-enter className="satim-card p-6">
            <div className="border-b border-[var(--border-hairline)] pb-5">
              <div className="flex items-start gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-[var(--brand-crimson-soft)] text-[var(--brand-crimson)]">
                  <BookOpen className="h-5 w-5" aria-hidden="true" />
                </div>
                <div>
                  <div className="flex items-center gap-2.5">
                    <h2 className="motion-blur-vertical text-lg font-bold tracking-tight text-[var(--text-primary)]">
                      Operational Response Playbooks
                    </h2>
                    <span className="rounded-full bg-[var(--brand-crimson-soft)] px-2.5 py-0.5 text-xs font-bold text-[var(--brand-crimson-soft-text)] tabular-nums">
                      <span data-gd-count={filteredPlaybooks.length}>{filteredPlaybooks.length}</span>{" "}
                      / {enrichedPlaybooks.length}
                    </span>
                  </div>
                  <p className="mt-0.5 text-xs font-medium text-[var(--text-muted)]">
                    Standardized SATIM monitoring desk procedures, SLA targets, and diagnostic
                    checklists by anomaly type.
                  </p>
                </div>
              </div>

              <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
                <div className="relative min-w-[220px] flex-1 sm:max-w-xs">
                  <Search
                    className="pointer-events-none absolute left-3.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--text-muted)]"
                    aria-hidden="true"
                  />
                  <input
                    type="search"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    aria-label="Search playbooks"
                    placeholder="Search playbooks or checks..."
                    className="h-9 w-full rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] pl-9 pr-3.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--brand-crimson)] focus:bg-[var(--bg-surface)] focus:outline-none"
                  />
                </div>

                <LiquidGlassTabs
                  options={SEVERITY_FILTERS}
                  value={severityFilter}
                  onChange={setSeverityFilter}
                  pillShape="full"
                  ariaLabel="Filter playbooks by severity"
                />
              </div>
            </div>

            {filteredPlaybooks.length === 0 ? (
              <div className="mt-5 flex flex-col items-center justify-center rounded-2xl border border-dashed border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-6 py-10 text-center">
                <BookOpen className="h-6 w-6 text-[var(--text-muted)]" aria-hidden="true" />
                <p className="mt-2 text-sm font-bold text-[var(--text-primary)]">
                  No playbooks match the current filter.
                </p>
                <button
                  type="button"
                  onClick={() => {
                    setSearchQuery("");
                    setSeverityFilter("all");
                  }}
                  className="satim-btn-ghost mt-3 h-8 px-3.5 text-xs font-semibold"
                >
                  Clear filters
                </button>
              </div>
            ) : (
              <div
                data-testid="playbooks-grid"
                className="mt-5 grid grid-cols-1 gap-4 lg:grid-cols-2"
              >
                {filteredPlaybooks.map((pb) => (
                  <article
                    key={pb.anomalyType}
                    data-gd-enter
                    data-testid={`playbook-card-${pb.anomalyType}`}
                    className="flex flex-col justify-between rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)]/70 p-5 transition-all duration-200 hover:border-[var(--brand-crimson)]/35 hover:bg-[var(--bg-surface)] hover:shadow-bento"
                  >
                    <div>
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div>
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="text-sm font-bold text-[var(--text-primary)]">
                              {pb.label}
                            </span>
                            <code className="rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-2 py-0.5 font-mono text-[10px] font-semibold text-[var(--text-muted)]">
                              {pb.anomalyType}
                            </code>
                          </div>
                          <p className="mt-0.5 text-xs text-[var(--text-muted)]">
                            {pb.entry.title}
                          </p>
                        </div>

                        <div className="flex items-center gap-1.5">
                          <span
                            className={`inline-flex items-center rounded-lg border px-2.5 py-0.5 text-[11px] font-bold ${
                              SEVERITY_BADGE_STYLES[pb.severity]
                            }`}
                          >
                            {SEVERITY_LABELS[pb.severity]}
                          </span>
                          <span className="inline-flex items-center gap-1 rounded-lg border border-[var(--brand-crimson)]/25 bg-[var(--brand-crimson-soft)] px-2.5 py-0.5 text-[11px] font-bold text-[var(--brand-crimson-soft-text)] tabular-nums">
                            <Clock className="h-3 w-3" aria-hidden="true" />
                            {pb.entry.sla_hours > 0 ? `SLA ${pb.entry.sla_hours}h` : "Standard"}
                          </span>
                        </div>
                      </div>

                      {/* Recommended Action */}
                      <div className="mt-3.5 rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3.5 py-3">
                        <p className="text-[11px] font-bold uppercase tracking-wider text-[var(--text-muted)]">
                          Recommended Operator Action
                        </p>
                        <p className="mt-1 text-xs leading-relaxed text-[var(--text-secondary)]">
                          {pb.entry.recommended_action}
                        </p>
                      </div>

                      {/* Ordered Diagnostic Checklist */}
                      <div className="mt-3.5">
                        <p className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-[var(--text-muted)]">
                          <CheckSquare
                            className="h-3.5 w-3.5 text-[var(--brand-crimson)]"
                            aria-hidden="true"
                          />
                          Diagnostic Checklist
                        </p>
                        <ol className="mt-2 space-y-1.5 text-xs text-[var(--text-secondary)]">
                          {pb.entry.checklist.map((step, idx) => (
                            <li key={idx} className="flex items-start gap-2">
                              <span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-[var(--brand-crimson)] text-[10px] font-bold text-white tabular-nums">
                                {idx + 1}
                              </span>
                              <span className="leading-relaxed">{step}</span>
                            </li>
                          ))}
                        </ol>
                      </div>
                    </div>

                    {/* Escalation Path */}
                    <div className="mt-4 flex items-center gap-2 border-t border-[var(--border-hairline)] pt-3 text-[11px] text-[var(--text-muted)]">
                      <ShieldAlert
                        className="h-3.5 w-3.5 shrink-0 text-[var(--brand-crimson)]"
                        aria-hidden="true"
                      />
                      <span>
                        <strong className="font-bold text-[var(--text-primary)]">Escalation:</strong>{" "}
                        {pb.escalationPath}
                      </span>
                    </div>
                  </article>
                ))}
              </div>
            )}
          </div>

          {/* Global Operator Audit Log */}
          <div data-gd-enter className="satim-card overflow-hidden">
            <div className="flex flex-col gap-3 border-b border-[var(--border-hairline)] p-6 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-start gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-[#E0ECFF] text-[#1D5ED7] dark:bg-sky-500/15 dark:text-sky-300">
                  <ClipboardList className="h-5 w-5" aria-hidden="true" />
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <h2 className="text-lg font-bold tracking-tight text-[var(--text-primary)]">
                      Global Operator Audit Log
                    </h2>
                    <span
                      data-testid="audit-log-count"
                      className="rounded-full bg-[#E0ECFF] px-2.5 py-0.5 text-xs font-bold text-[#1D5ED7] dark:bg-sky-500/15 dark:text-sky-300 tabular-nums"
                    >
                      <span data-gd-count={auditEntries.length}>{auditEntries.length}</span>{" "}
                      {auditEntries.length === 1 ? "entry" : "entries"}
                    </span>
                  </div>
                  <p className="mt-0.5 text-xs font-medium text-[var(--text-muted)]">
                    Immutable SQLite log of every triage acknowledgement, assignment, and
                    resolution note.
                  </p>
                </div>
              </div>

              <button
                type="button"
                onClick={() => void refreshAudit()}
                disabled={refreshingAudit}
                className="satim-btn-ghost h-9 gap-1.5 px-4 text-xs font-semibold disabled:opacity-60"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 text-[var(--brand-crimson)] ${
                    refreshingAudit ? "animate-spin" : ""
                  }`}
                  aria-hidden="true"
                />
                {refreshingAudit ? "Refreshing…" : "Refresh"}
              </button>
            </div>

            {auditError && (
              <div
                role="alert"
                className="mx-6 mt-4 flex items-center justify-between gap-3 rounded-xl border border-[#F9BEC5] bg-[#FFE2E5] px-4 py-2.5 text-xs text-[#9E111E] dark:border-rose-500/30 dark:bg-rose-500/15 dark:text-rose-300"
              >
                <span>{auditError}</span>
                <button
                  type="button"
                  onClick={() => void refreshAudit()}
                  className="font-bold underline"
                >
                  Retry
                </button>
              </div>
            )}

            {auditEntries.length === 0 ? (
              <div
                data-testid="audit-log-empty"
                className="flex flex-col items-center justify-center bg-[var(--bg-subtle)]/60 px-6 py-12 text-center"
              >
                <ClipboardList className="h-7 w-7 text-[var(--text-muted)]" aria-hidden="true" />
                <p className="mt-2.5 text-sm font-bold text-[var(--text-primary)]">
                  No operator actions recorded yet — update an incident in the Triage Queue to log
                  an entry.
                </p>
                <p className="mt-1 text-xs text-[var(--text-muted)]">
                  Every status transition and operator note persists automatically in the local
                  audit store.
                </p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table
                  data-testid="audit-log-table"
                  className="min-w-full divide-y divide-[var(--border-hairline)] text-left text-xs"
                >
                  <thead className="bg-[var(--bg-subtle)]/70 text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                    <tr>
                      <th scope="col" className="px-6 py-3.5">
                        Timestamp
                      </th>
                      <th scope="col" className="px-4 py-3.5">
                        Incident ID
                      </th>
                      <th scope="col" className="px-4 py-3.5">
                        Action
                      </th>
                      <th scope="col" className="px-4 py-3.5">
                        Status Transition
                      </th>
                      <th scope="col" className="px-4 py-3.5">
                        Assignee
                      </th>
                      <th scope="col" className="px-6 py-3.5">
                        Note
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-hairline)] bg-[var(--bg-surface)]">
                    {auditEntries.map((entry) => {
                      const oldStyle =
                        STATUS_PILL_STYLES[entry.old_status ?? ""] ??
                        "bg-[var(--bg-subtle)] text-[var(--text-secondary)] border-[var(--border-hairline)]";
                      const newStyle =
                        STATUS_PILL_STYLES[entry.new_status ?? ""] ??
                        "bg-[var(--bg-subtle)] text-[var(--text-primary)] border-[var(--border-hairline)]";
                      return (
                        <tr key={entry.id} data-gd-row className="hover:bg-[var(--bg-subtle)]/60">
                          <td className="whitespace-nowrap px-6 py-3.5 font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                            {formatTimestamp(entry.created_at)}
                          </td>
                          <td className="whitespace-nowrap px-4 py-3.5 font-mono text-[11px] font-bold text-[var(--brand-crimson)]">
                            {entry.triage_id}
                          </td>
                          <td className="whitespace-nowrap px-4 py-3.5 text-[var(--text-secondary)]">
                            {entry.action.replace(/_/g, " ")}
                          </td>
                          <td className="whitespace-nowrap px-4 py-3.5">
                            <div className="inline-flex items-center gap-1.5">
                              <span
                                className={`inline-flex rounded-lg border px-2 py-0.5 text-[10px] font-bold capitalize ${oldStyle}`}
                              >
                                {formatStatusBadge(entry.old_status)}
                              </span>
                              <ArrowRight
                                className="h-3 w-3 text-[var(--text-muted)]"
                                aria-hidden="true"
                              />
                              <span
                                className={`inline-flex rounded-lg border px-2 py-0.5 text-[10px] font-bold capitalize ${newStyle}`}
                              >
                                {formatStatusBadge(entry.new_status)}
                              </span>
                            </div>
                          </td>
                          <td className="whitespace-nowrap px-4 py-3.5 font-semibold text-[var(--text-primary)]">
                            {entry.assignee || "Unassigned"}
                          </td>
                          <td className="max-w-md px-6 py-3.5 text-[var(--text-secondary)]">
                            {entry.note || "—"}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </section>
  );
}
