import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Printer,
  RefreshCw,
  ShieldCheck,
  X,
} from "lucide-react";

import {
  fetchMerchants,
  fetchModelComparison,
  fetchOverview,
  fetchTriageQueue,
} from "../api/client";
import type {
  MerchantSummary,
  ModelComparisonResponse,
  OverviewResponse,
  TriageItem,
} from "../api/types";
import {
  formatAnomalyLabel,
  formatCompactDzd,
  formatDzd,
  formatInt,
  formatPercent,
} from "../utils/format";
import { useGlassyViewMotion } from "../hooks/useGlassyMotion";
import { SatimPulseMark } from "./BrandMarks";

interface ExecutiveBriefModalProps {
  isOpen: boolean;
  onClose: () => void;
}

interface BriefData {
  overview: OverviewResponse;
  atRiskMerchants: MerchantSummary[];
  p1Incidents: TriageItem[];
  modelComparison: ModelComparisonResponse;
}

export function ExecutiveBriefModal({ isOpen, onClose }: ExecutiveBriefModalProps) {
  const briefRef = useRef<HTMLElement | null>(null);
  const [data, setData] = useState<BriefData | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useGlassyViewMotion(briefRef, [isOpen, Boolean(data)]);

  const loadBrief = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [overview, merchantsRes, triageRes, modelComparison] = await Promise.all([
        fetchOverview(),
        fetchMerchants({ status: "at_risk" }),
        fetchTriageQueue({ split: "test", priority_band: "P1" }),
        fetchModelComparison(),
      ]);
      setData({
        overview,
        atRiskMerchants: merchantsRes.items.slice(0, 8),
        p1Incidents: triageRes.items.slice(0, 8),
        modelComparison,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load executive operations brief.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!isOpen) return;
    void loadBrief();
  }, [isOpen, loadBrief]);

  useEffect(() => {
    if (!isOpen) return;
    document.body.classList.add("printing-executive-brief");
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.classList.remove("printing-executive-brief");
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const selectedModel =
    data?.modelComparison.models.find((m) => m.selected) ?? data?.modelComparison.models[0];
  const activeThreshold =
    data?.modelComparison.threshold ?? data?.overview.threshold ?? selectedModel?.threshold ?? 0.82;
  const testWindowLabel =
    data?.overview.test_window.length === 2
      ? `${data.overview.test_window[0]} → ${data.overview.test_window[1]}`
      : "Current test window";
  const forecastWindowLabel =
    data?.overview.forecast_window.length === 2
      ? `${data.overview.forecast_window[0]} → ${data.overview.forecast_window[1]}`
      : "Next 7 days";

  return (
    <div
      className="executive-brief-overlay fixed inset-0 z-50 flex items-center justify-center p-4 sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-label="SATIM Pulse — Executive Operations Brief"
    >
      <div
        className="animate-backdrop-enter fixed inset-0 bg-[#0B0D12]/50 backdrop-blur-sm print:hidden"
        onClick={onClose}
      />

      <div className="executive-brief-sheet animate-modal-enter relative z-10 flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-[24px] border border-[var(--border-hairline)] bg-[var(--bg-surface)] shadow-drawer print:bg-white">
        {/* Interactive Modal Toolbar (hidden in print) */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-6 py-3.5 print:hidden">
          <div className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-[var(--brand-crimson)]" aria-hidden="true" />
            <span className="text-xs font-bold uppercase tracking-wider text-[var(--text-muted)]">
              Print-Ready Operations Report
            </span>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => window.print()}
              disabled={loading || !data}
              className="satim-btn-primary h-8 gap-1.5 px-4 text-xs font-semibold disabled:cursor-not-allowed disabled:opacity-45"
            >
              <Printer className="h-3.5 w-3.5" aria-hidden="true" />
              Print / Save PDF
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close brief"
              className="satim-btn-ghost h-8 gap-1 px-3.5 text-xs font-semibold"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
              Close
            </button>
          </div>
        </div>

        {/* Scrollable Printable Report Content */}
        <div className="flex-1 overflow-y-auto bg-[var(--bg-surface)] px-6 py-6 print:bg-white sm:px-8">
          {loading ? (
            <div className="space-y-4" aria-busy="true">
              <div className="h-8 w-80 animate-pulse rounded-lg bg-[var(--bg-subtle)]" />
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                {[0, 1, 2, 3].map((idx) => (
                  <div key={idx} className="h-20 animate-pulse rounded-2xl bg-[var(--bg-subtle)]" />
                ))}
              </div>
              <div className="h-40 animate-pulse rounded-2xl bg-[var(--bg-subtle)]" />
            </div>
          ) : error ? (
            <div
              role="alert"
              className="flex items-center justify-between rounded-2xl border border-[#F9BEC5] bg-[#FFE2E5] px-5 py-4 dark:border-rose-500/30 dark:bg-rose-500/15"
            >
              <div className="flex items-center gap-2.5 text-xs text-[#9E111E] dark:text-rose-300">
                <AlertTriangle
                  className="h-4 w-4 shrink-0 text-[var(--brand-crimson)]"
                  aria-hidden="true"
                />
                <span>{error}</span>
              </div>
              <button
                type="button"
                onClick={() => void loadBrief()}
                className="satim-btn-primary h-8 gap-1 px-3.5 text-xs font-semibold"
              >
                <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                Retry
              </button>
            </div>
          ) : data ? (
            <article
              ref={briefRef}
              data-testid="executive-brief-content"
              className="space-y-6 bg-[var(--bg-surface)] print:bg-white print:text-[#151D48]"
            >
              {/* Executive Masthead */}
              <header className="border-b border-[var(--border-hairline)] pb-5 print:border-slate-200">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex items-start gap-3">
                    <SatimPulseMark className="mt-0.5 h-10 w-10" />
                    <div>
                      <p className="text-[11px] font-bold uppercase tracking-widest text-[var(--brand-crimson)] print:text-[#D11A2A]">
                        SATIM Payment Network Monitoring
                      </p>
                      <h2 className="motion-blur-diagonal mt-1 text-xl font-extrabold tracking-tight text-[var(--text-primary)] print:text-[#151D48]">
                        SATIM Pulse — Executive Operations Brief
                      </h2>
                      <p className="mt-1 text-xs text-[var(--text-muted)] tabular-nums print:text-slate-600">
                        Test window: {testWindowLabel} · 7-day forecast: {forecastWindowLabel}
                      </p>
                    </div>
                  </div>

                  <span className="inline-flex items-center gap-1.5 rounded-full border border-[#BBF7D0] bg-[#DCFCE7] px-3.5 py-1 text-[11px] font-bold text-[#15803D] dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-300 print:border-[#BBF7D0] print:bg-[#DCFCE7] print:text-[#15803D]">
                    <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                    Zero PAN Exposure · Operational Wording Verified
                  </span>
                </div>
              </header>

              {/* Network KPI Summary (4 Theme-Aware Pastel Tiles) */}
              <section className="brief-section">
                <h3 className="text-xs font-bold uppercase tracking-wider text-[var(--text-muted)] print:text-slate-500">
                  1. Network Operations Summary
                </h3>
                <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <div
                    data-gd-enter
                    className="rounded-2xl border border-[#BBD6FF]/60 bg-[#E0ECFF] p-4 dark:border-sky-500/25 dark:bg-sky-500/15 print:border-slate-200 print:bg-[#F8FAFC]"
                  >
                    <p className="text-[11px] font-semibold text-[var(--text-secondary)] print:text-slate-600">
                      Active Merchants
                    </p>
                    <p
                      data-gd-count={data.overview.network_kpis.total_merchants}
                      className="mt-1 text-xl font-extrabold text-[var(--text-primary)] tabular-nums print:text-[#151D48]"
                    >
                      {formatInt(data.overview.network_kpis.total_merchants)}
                    </p>
                    <p className="mt-1 text-[11px] text-[var(--text-secondary)] tabular-nums print:text-slate-600">
                      {data.overview.network_kpis.healthy_count} healthy ·{" "}
                      {data.overview.network_kpis.watch_count} watch ·{" "}
                      {data.overview.network_kpis.at_risk_count} at risk
                    </p>
                  </div>

                  <div
                    data-gd-enter
                    className="rounded-2xl border border-[#FDE2B0]/70 bg-[#FFF4DE] p-4 dark:border-amber-500/25 dark:bg-amber-500/15 print:border-slate-200 print:bg-[#F8FAFC]"
                  >
                    <p className="text-[11px] font-semibold text-[var(--text-secondary)] print:text-slate-600">
                      Network Volume
                    </p>
                    <p
                      data-gd-count={data.overview.network_kpis.total_tx}
                      data-gd-suffix=" tx"
                      className="mt-1 text-xl font-extrabold text-[var(--text-primary)] tabular-nums print:text-[#151D48]"
                    >
                      {formatInt(data.overview.network_kpis.total_tx)} tx
                    </p>
                    <p
                      data-gd-count={data.overview.network_kpis.total_amount_dzd}
                      data-gd-compact="dzd"
                      className="mt-1 text-[11px] text-[var(--text-secondary)] tabular-nums print:text-slate-600"
                    >
                      {formatCompactDzd(data.overview.network_kpis.total_amount_dzd)}
                    </p>
                  </div>

                  <div
                    data-gd-enter
                    className="rounded-2xl border border-[#F9BEC5]/70 bg-[#FFE2E5] p-4 dark:border-rose-500/25 dark:bg-rose-500/15 print:border-slate-200 print:bg-[#FFF5F5]"
                  >
                    <p className="text-[11px] font-semibold text-[#9E111E] dark:text-rose-300 print:text-[#9E111E]">
                      Open P1 Incidents
                    </p>
                    <p
                      data-gd-count={data.overview.network_kpis.open_p1_incidents}
                      className="mt-1 text-xl font-extrabold text-[var(--text-primary)] tabular-nums print:text-[#151D48]"
                    >
                      {formatInt(data.overview.network_kpis.open_p1_incidents)}
                    </p>
                    <p
                      data-gd-count={data.overview.network_kpis.test_anomaly_days}
                      data-gd-suffix=" flagged test days"
                      className="mt-1 text-[11px] text-[#9E111E] dark:text-rose-300 tabular-nums print:text-[#9E111E]"
                    >
                      {formatInt(data.overview.network_kpis.test_anomaly_days)} flagged test days
                    </p>
                  </div>

                  <div
                    data-gd-enter
                    className="rounded-2xl border border-[#BBF7D0]/70 bg-[#DCFCE7] p-4 dark:border-emerald-500/25 dark:bg-emerald-500/15 print:border-slate-200 print:bg-[#F0FDF4]"
                  >
                    <p className="text-[11px] font-semibold text-[#15803D] dark:text-emerald-300 print:text-[#15803D]">
                      Avg Decline Rate
                    </p>
                    <p
                      data-gd-count={(data.overview.network_kpis.avg_reject_rate * 100).toFixed(2)}
                      data-gd-decimals="2"
                      data-gd-suffix="%"
                      className="mt-1 text-xl font-extrabold text-[var(--text-primary)] tabular-nums print:text-[#151D48]"
                    >
                      {formatPercent(data.overview.network_kpis.avg_reject_rate, 2)}
                    </p>
                    <p className="mt-1 text-[11px] text-[#15803D] dark:text-emerald-300 tabular-nums print:text-[#15803D]">
                      Locked threshold τ = {activeThreshold.toFixed(2)}
                    </p>
                  </div>
                </div>
              </section>

              {/* Top At-Risk Merchants */}
              <section className="brief-section">
                <h3 className="text-xs font-bold uppercase tracking-wider text-[var(--text-muted)] print:text-slate-500">
                  2. Top At-Risk Merchants ({data.atRiskMerchants.length})
                </h3>
                {data.atRiskMerchants.length === 0 ? (
                  <p className="mt-2.5 rounded-xl bg-[var(--bg-subtle)] px-4 py-3 text-xs text-[var(--text-muted)] print:bg-slate-50">
                    No merchants currently classified as at risk.
                  </p>
                ) : (
                  <div className="mt-3 overflow-x-auto rounded-2xl border border-[var(--border-hairline)] print:border-slate-200">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-[var(--bg-subtle)] text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)] print:bg-slate-50 print:text-slate-500">
                        <tr>
                          <th className="px-4 py-2.5">Merchant</th>
                          <th className="px-3 py-2.5">Category</th>
                          <th className="px-3 py-2.5 text-right">Health</th>
                          <th className="px-3 py-2.5 text-right">30d Volume</th>
                          <th className="px-3 py-2.5 text-right">Open P1</th>
                          <th className="px-4 py-2.5">Latest Incident</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[var(--border-hairline)] bg-[var(--bg-surface)] tabular-nums print:divide-slate-200 print:bg-white">
                        {data.atRiskMerchants.map((m) => (
                          <tr key={m.merchant_id}>
                            <td className="px-4 py-2.5 font-bold text-[var(--text-primary)] print:text-[#151D48]">
                              {m.merchant_id}
                            </td>
                            <td className="px-3 py-2.5 text-[var(--text-muted)] print:text-slate-600">
                              {m.category}
                            </td>
                            <td className="px-3 py-2.5 text-right font-bold text-[var(--brand-crimson)] print:text-[#D11A2A]">
                              {m.health_score.toFixed(1)}
                            </td>
                            <td className="px-3 py-2.5 text-right text-[var(--text-secondary)] print:text-slate-700">
                              {formatDzd(m.total_amount_30d)}
                            </td>
                            <td className="px-3 py-2.5 text-right font-bold text-[var(--brand-crimson)] print:text-[#D11A2A]">
                              {m.open_p1_count}
                            </td>
                            <td className="px-4 py-2.5 text-[var(--text-muted)] print:text-slate-600">
                              {m.last_anomaly_date
                                ? `${m.last_anomaly_date} · ${formatAnomalyLabel(m.last_anomaly_type)}`
                                : "None"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>

              {/* Top P1 Test Incidents */}
              <section className="brief-section">
                <h3 className="text-xs font-bold uppercase tracking-wider text-[var(--text-muted)] print:text-slate-500">
                  3. Priority P1 Test Incidents ({data.p1Incidents.length})
                </h3>
                {data.p1Incidents.length === 0 ? (
                  <p className="mt-2.5 rounded-xl bg-[var(--bg-subtle)] px-4 py-3 text-xs text-[var(--text-muted)] print:bg-slate-50">
                    No P1 incidents in the test window.
                  </p>
                ) : (
                  <div className="mt-3 space-y-2.5">
                    {data.p1Incidents.map((inc) => (
                      <div
                        key={inc.triage_id}
                        className="rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-4 py-3 text-xs print:border-slate-200 print:bg-slate-50"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="rounded-md bg-[#FFE2E5] px-2 py-0.5 text-[10px] font-bold text-[#B41827] dark:bg-rose-500/20 dark:text-rose-300 tabular-nums print:bg-[#FFE2E5] print:text-[#B41827]">
                              P1 · {inc.priority_score.toFixed(1)}
                            </span>
                            <span className="font-mono font-bold text-[var(--text-primary)] print:text-[#151D48]">
                              {inc.triage_id}
                            </span>
                            <span className="font-bold text-[var(--brand-crimson)] print:text-[#D11A2A]">
                              {inc.merchant_id}
                            </span>
                            <span className="text-[var(--text-muted)] print:text-slate-600">
                              {formatAnomalyLabel(inc.anomaly_type)}
                            </span>
                          </div>
                          <span className="text-[11px] font-medium text-[var(--text-muted)] tabular-nums print:text-slate-600">
                            {inc.date} · SLA {inc.sla_hours}h · {inc.status.replace(/_/g, " ")}
                          </span>
                        </div>
                        <p className="mt-1.5 text-[var(--text-secondary)] print:text-slate-700">
                          {inc.explanation_summary}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              {/* Model Benchmark Summary */}
              {selectedModel && (
                <section className="brief-section rounded-2xl border border-[var(--brand-crimson)]/25 bg-[var(--brand-crimson-soft)]/55 p-5 print:border-slate-200 print:bg-[#FFF5F5]">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[var(--text-primary)] print:text-[#151D48]">
                      <CheckCircle2
                        className="h-4 w-4 text-[var(--brand-crimson)] print:text-[#D11A2A]"
                        aria-hidden="true"
                      />
                      4. Selected Detection Engine Benchmark
                    </h3>
                    <span className="rounded-full bg-[var(--brand-crimson)] px-3 py-0.5 font-mono text-[11px] font-bold text-white tabular-nums print:bg-[#D11A2A]">
                      {selectedModel.model_name} · τ = {activeThreshold.toFixed(2)}
                    </span>
                  </div>

                  <div className="mt-3.5 grid grid-cols-2 gap-3 text-xs sm:grid-cols-5 tabular-nums">
                    <div>
                      <p className="text-[11px] text-[var(--text-muted)] print:text-slate-600">
                        Episode Precision
                      </p>
                      <p
                        data-gd-count={(selectedModel.episode_precision * 100).toFixed(1)}
                        data-gd-decimals="1"
                        data-gd-suffix="%"
                        className="mt-0.5 text-base font-extrabold text-[var(--text-primary)] print:text-[#151D48]"
                      >
                        {formatPercent(selectedModel.episode_precision, 1)}
                      </p>
                    </div>
                    <div>
                      <p className="text-[11px] text-[var(--text-muted)] print:text-slate-600">
                        Episode F1
                      </p>
                      <p
                        data-gd-count={(selectedModel.episode_f1 * 100).toFixed(1)}
                        data-gd-decimals="1"
                        data-gd-suffix="%"
                        className="mt-0.5 text-base font-extrabold text-[var(--brand-crimson)] print:text-[#D11A2A]"
                      >
                        {formatPercent(selectedModel.episode_f1, 1)}
                      </p>
                    </div>
                    <div>
                      <p className="text-[11px] text-[var(--text-muted)] print:text-slate-600">
                        Day F1
                      </p>
                      <p
                        data-gd-count={(selectedModel.day_f1 * 100).toFixed(1)}
                        data-gd-decimals="1"
                        data-gd-suffix="%"
                        className="mt-0.5 text-base font-extrabold text-[var(--text-primary)] print:text-[#151D48]"
                      >
                        {formatPercent(selectedModel.day_f1, 1)}
                      </p>
                    </div>
                    <div>
                      <p className="text-[11px] text-[var(--text-muted)] print:text-slate-600">
                        PR-AUC
                      </p>
                      <p
                        data-gd-count={selectedModel.pr_auc.toFixed(3)}
                        data-gd-decimals="3"
                        className="mt-0.5 text-base font-extrabold text-[var(--text-primary)] print:text-[#151D48]"
                      >
                        {selectedModel.pr_auc.toFixed(3)}
                      </p>
                    </div>
                    <div>
                      <p className="text-[11px] text-[var(--text-muted)] print:text-slate-600">
                        False Alarm Rate
                      </p>
                      <p
                        data-gd-count={(selectedModel.false_alarm_rate * 100).toFixed(2)}
                        data-gd-decimals="2"
                        data-gd-suffix="%"
                        className="mt-0.5 text-base font-extrabold text-[var(--text-primary)] print:text-[#151D48]"
                      >
                        {formatPercent(selectedModel.false_alarm_rate, 2)}
                      </p>
                    </div>
                  </div>
                </section>
              )}
            </article>
          ) : null}
        </div>
      </div>
    </div>
  );
}
