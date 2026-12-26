import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowLeft,
  CalendarClock,
  Printer,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Store,
  TrendingUp,
} from "lucide-react";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { fetchMerchantDetail, fetchMerchants } from "../api/client";
import type {
  HealthStatus,
  MerchantDetailResponse,
  MerchantSummary,
} from "../api/types";
import { useTheme } from "../context/ThemeContext";
import { shouldSkipMotion, useGlassyViewMotion } from "../hooks/useGlassyMotion";
import {
  formatAnomalyLabel,
  formatCompactDzd,
  formatDzd,
  formatInt,
  formatPercent,
} from "../utils/format";
import { LiquidGlassTabs } from "./LiquidGlassTabs";

type ForecastMetric = "tx" | "amount";

interface CombinedChartPoint {
  date: string;
  actual: number | null;
  baseline: number | null;
  expected: number | null;
  bandBase: number | null;
  bandSpan: number | null;
  lower: number | null;
  upper: number | null;
  isAnomaly: boolean;
  isForecast: boolean;
}

const STATUS_TABS: Array<{ value: "" | HealthStatus; label: string }> = [
  { value: "", label: "All" },
  { value: "at_risk", label: "At Risk" },
  { value: "watch", label: "Watch" },
  { value: "healthy", label: "Healthy" },
];

const METRIC_TABS: Array<{ value: ForecastMetric; label: string }> = [
  { value: "tx", label: "Transactions" },
  { value: "amount", label: "Amount (DZD)" },
];

function healthBadgeClass(status: HealthStatus): string {
  if (status === "healthy") {
    return "bg-[#DCFCE7] text-[#15803D] border-[#BBF7D0] dark:bg-emerald-500/15 dark:text-emerald-300 dark:border-emerald-500/30";
  }
  if (status === "watch") {
    return "bg-[#FFF4DE] text-[#B86100] border-[#FDE2B0] dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/30";
  }
  return "bg-[#FFE2E5] text-[#B41827] border-[#F9BEC5] dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-500/30";
}

function formatHealthStatus(status: HealthStatus): string {
  if (status === "at_risk") return "At Risk";
  if (status === "watch") return "Watch";
  return "Healthy";
}

function severityPillClass(severity: string): string {
  switch (severity.toLowerCase()) {
    case "critical":
      return "bg-[#FFE2E5] text-[#B41827] border-[#F9BEC5] dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-500/30";
    case "high":
      return "bg-[#FFF4DE] text-[#B86100] border-[#FDE2B0] dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/30";
    case "medium":
      return "bg-[#E0ECFF] text-[#1D5ED7] border-[#BBD6FF] dark:bg-sky-500/15 dark:text-sky-300 dark:border-sky-500/30";
    default:
      return "bg-[var(--bg-subtle)] text-[var(--text-secondary)] border-[var(--border-hairline)]";
  }
}

interface ForecastTooltipProps {
  active?: boolean;
  payload?: Array<{ payload: CombinedChartPoint }>;
  metric: ForecastMetric;
}

function ForecastTooltip({ active, payload, metric }: ForecastTooltipProps) {
  if (!active || !payload || payload.length === 0) return null;
  const pt = payload[0].payload;
  const fmt = (val: number | null) =>
    val === null ? "—" : metric === "tx" ? val.toFixed(1) : formatDzd(val);

  return (
    <div className="rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-surface)]/95 px-4 py-3 text-xs shadow-bentoHover backdrop-blur-md">
      <p className="font-bold text-[var(--text-primary)] tabular-nums">
        {pt.date}{" "}
        <span className="ml-1 font-normal text-[var(--text-muted)]">
          {pt.isForecast ? "(7-day forecast)" : pt.isAnomaly ? "(flagged)" : "(history)"}
        </span>
      </p>
      <div className="mt-2 space-y-1 text-[var(--text-secondary)] tabular-nums">
        {!pt.isForecast ? (
          <>
            <p className="flex items-center justify-between gap-4">
              <span>Observed</span>
              <span className="font-bold text-[var(--text-primary)]">{fmt(pt.actual)}</span>
            </p>
            <p className="flex items-center justify-between gap-4">
              <span>Baseline</span>
              <span className="font-semibold text-[var(--text-secondary)]">{fmt(pt.baseline)}</span>
            </p>
          </>
        ) : (
          <>
            <p className="flex items-center justify-between gap-4">
              <span>Expected</span>
              <span className="font-bold text-[var(--brand-crimson)]">{fmt(pt.expected)}</span>
            </p>
            <p className="flex items-center justify-between gap-4">
              <span>Prediction band</span>
              <span className="font-semibold text-[var(--text-primary)]">
                {fmt(pt.lower)} – {fmt(pt.upper)}
              </span>
            </p>
          </>
        )}
      </div>
    </div>
  );
}

interface MerchantsViewProps {
  initialMerchantId?: string | null;
  onClearInitialMerchant?: () => void;
}

export function MerchantsView({
  initialMerchantId = null,
  onClearInitialMerchant,
}: MerchantsViewProps = {}) {
  const { isDark } = useTheme();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [statusFilter, setStatusFilter] = useState<"" | HealthStatus>("");
  const [categoryFilter, setCategoryFilter] = useState<string>("");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [knownCategories, setKnownCategories] = useState<string[]>([]);

  const [merchants, setMerchants] = useState<MerchantSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<MerchantDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [chartMetric, setChartMetric] = useState<ForecastMetric>("tx");

  const gridColor = isDark ? "rgba(255, 255, 255, 0.08)" : "#F1F5F9";
  const axisColor = isDark ? "#A6B0C3" : "#737791";
  const crimsonAccent = isDark ? "#EF3B4A" : "#D11A2A";
  const observedBlue = isDark ? "#38BDF8" : "#0095FF";
  const baselineStroke = isDark ? "#64748B" : "#94A3B8";

  const loadMerchants = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await fetchMerchants({
        status: statusFilter || undefined,
        category: categoryFilter || undefined,
        search: searchQuery.trim() || undefined,
      });
      setMerchants(response.items);
      setKnownCategories((prev) => {
        const merged = new Set(prev);
        for (const item of response.items) {
          if (item.category) merged.add(item.category);
        }
        return Array.from(merged).sort();
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load merchants.");
    } finally {
      setLoading(false);
    }
  }, [statusFilter, categoryFilter, searchQuery]);

  useEffect(() => {
    void loadMerchants();
  }, [loadMerchants]);

  const loadDetail = useCallback(async (merchantId: string) => {
    setSelectedId(merchantId);
    setDetail(null);
    setDetailLoading(true);
    setDetailError(null);
    try {
      const res = await fetchMerchantDetail(merchantId);
      setDetail(res);
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : "Could not load merchant details.");
    } finally {
      setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    if (initialMerchantId) {
      void loadDetail(initialMerchantId);
    }
  }, [initialMerchantId, loadDetail]);

  const chartSeries = useMemo<CombinedChartPoint[]>(() => {
    if (!detail) return [];
    const recentHistory = detail.daily_series.slice(-30).map<CombinedChartPoint>((row) => ({
      date: row.day,
      actual: chartMetric === "tx" ? row.tx_count : row.amount_sum,
      baseline: chartMetric === "tx" ? row.base_tx_count : row.base_amount_sum,
      expected: null,
      bandBase: null,
      bandSpan: null,
      lower: null,
      upper: null,
      isAnomaly: row.pred_anomaly === 1,
      isForecast: false,
    }));

    const fcPoints = detail.forecasts.map<CombinedChartPoint>((fc) => {
      const expected = chartMetric === "tx" ? fc.expected_tx_count : fc.expected_amount_sum;
      const lower = chartMetric === "tx" ? fc.tx_lower : fc.amount_lower;
      const upper = chartMetric === "tx" ? fc.tx_upper : fc.amount_upper;
      return {
        date: fc.date,
        actual: null,
        baseline: null,
        expected,
        bandBase: lower,
        bandSpan: Math.max(0, upper - lower),
        lower,
        upper,
        isAnomaly: false,
        isForecast: true,
      };
    });

    return [...recentHistory, ...fcPoints];
  }, [detail, chartMetric]);

  useGlassyViewMotion(containerRef, [selectedId, loading, detailLoading]);
  const chartsAnimate = !shouldSkipMotion();

  // ------------------------------------------------------------------------- Detail View
  if (selectedId) {
    const forecastSource = detail?.forecasts[0]?.forecast_source ?? "own_history";
    const isPeerBlend = forecastSource === "peer_blend";

    return (
      <div ref={containerRef} className="space-y-6" data-testid="merchant-detail-view">
        {/* Print-only Merchant Health Brief Masthead */}
        {detail ? (
          <div className="hidden items-start justify-between border-b border-slate-200 pb-3 print:flex">
            <div>
              <p className="text-[10px] font-bold uppercase tracking-widest text-[#D11A2A]">
                SATIM Payment Network Monitoring
              </p>
              <h2 className="mt-0.5 text-lg font-bold text-[#151D48]">
                SATIM Pulse — Merchant Health Brief ({detail.health.merchant_id})
              </h2>
              <p className="text-xs text-[#737791]">
                {detail.health.category} · {detail.health.value_tier} tier
              </p>
            </div>
            <span className="inline-flex items-center gap-1 rounded-full border border-[#BBF7D0] bg-[#DCFCE7] px-2.5 py-0.5 text-[10px] font-bold text-[#15803D]">
              <ShieldCheck className="h-3 w-3" aria-hidden="true" />
              Zero PAN Exposure · Operational Wording Verified
            </span>
          </div>
        ) : null}

        <div className="flex flex-wrap items-center justify-between gap-3 print:hidden">
          <button
            type="button"
            onClick={() => {
              setSelectedId(null);
              setDetail(null);
              setDetailError(null);
              onClearInitialMerchant?.();
            }}
            className="satim-btn-ghost h-9 gap-1.5 px-3.5 text-xs font-semibold"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            Back to Merchants
          </button>

          {detail ? (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 py-1.5 font-semibold capitalize text-[var(--text-secondary)]">
                Value tier: {detail.health.value_tier}
              </span>
              <span
                className={`rounded-xl border px-3 py-1.5 font-bold tabular-nums ${healthBadgeClass(
                  detail.health.health_status
                )}`}
              >
                {formatHealthStatus(detail.health.health_status)} ·{" "}
                {detail.health.health_score.toFixed(1)}
              </span>
              <button
                type="button"
                onClick={() => window.print()}
                className="satim-btn-primary h-9 gap-1.5 px-4 text-xs font-semibold print:hidden"
              >
                <Printer className="h-3.5 w-3.5" aria-hidden="true" />
                Print Merchant Brief
              </button>
            </div>
          ) : null}
        </div>

        {detailLoading ? (
          <div className="satim-card space-y-4 p-6" aria-busy="true">
            <div className="h-6 w-56 animate-pulse rounded-lg bg-[var(--bg-subtle)]" />
            <div className="h-64 animate-pulse rounded-2xl bg-[var(--bg-subtle)]" />
          </div>
        ) : detailError ? (
          <div
            className="satim-card flex items-center justify-between border-[#F9BEC5] bg-[#FFE2E5]/70 p-5 dark:border-rose-500/30 dark:bg-rose-500/10"
            role="alert"
          >
            <p className="text-sm font-medium text-[#9E111E] dark:text-rose-300">{detailError}</p>
            <button
              type="button"
              onClick={() => void loadDetail(selectedId)}
              className="satim-btn-primary h-9 gap-1.5 px-4 text-xs font-semibold"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              Retry
            </button>
          </div>
        ) : detail ? (
          <>
            {/* 4 Theme-Aware Bento KPI Tiles */}
            <div className="brief-section grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
              <article
                data-gd-enter
                className="rounded-[20px] border border-[#BBD6FF]/60 bg-[#E0ECFF]/90 p-5 backdrop-blur-md dark:border-sky-500/25 dark:bg-sky-500/15 print:border-slate-200 print:bg-[#F8FAFC]"
              >
                <div className="flex h-9 w-9 items-center justify-center rounded-full bg-[#0095FF] text-white">
                  <Store className="h-4 w-4" aria-hidden="true" />
                </div>
                <p className="mt-3 text-xl font-extrabold text-[var(--text-primary)]">
                  {detail.health.merchant_id}
                </p>
                <p className="mt-0.5 text-xs font-semibold text-[var(--text-secondary)]">
                  {detail.health.category}
                </p>
              </article>

              <article
                data-gd-enter
                className="rounded-[20px] border border-[#FDE2B0]/70 bg-[#FFF4DE]/90 p-5 backdrop-blur-md dark:border-amber-500/25 dark:bg-amber-500/15 print:border-slate-200 print:bg-[#F8FAFC]"
              >
                <div className="flex h-9 w-9 items-center justify-center rounded-full bg-[#FF947A] text-white">
                  <Activity className="h-4 w-4" aria-hidden="true" />
                </div>
                <p
                  data-gd-count={detail.health.total_tx_30d}
                  data-gd-suffix=" tx"
                  className="mt-3 text-xl font-extrabold text-[var(--text-primary)] tabular-nums"
                >
                  {formatInt(detail.health.total_tx_30d)} tx
                </p>
                <p
                  data-gd-count={Math.round(detail.health.total_amount_30d)}
                  data-gd-suffix=" DZD"
                  className="mt-0.5 text-xs font-semibold text-[var(--text-secondary)] tabular-nums"
                >
                  {formatDzd(detail.health.total_amount_30d)}
                </p>
              </article>

              <article
                data-gd-enter
                className="rounded-[20px] border border-[#BBF7D0]/70 bg-[#DCFCE7]/90 p-5 backdrop-blur-md dark:border-emerald-500/25 dark:bg-emerald-500/15 print:border-slate-200 print:bg-[#F8FAFC]"
              >
                <div className="flex h-9 w-9 items-center justify-center rounded-full bg-[#22C55E] text-white">
                  <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                </div>
                <p
                  data-gd-count={(detail.health.avg_reject_rate * 100).toFixed(2)}
                  data-gd-decimals="2"
                  data-gd-suffix="%"
                  className="mt-3 text-xl font-extrabold text-[var(--text-primary)] tabular-nums"
                >
                  {formatPercent(detail.health.avg_reject_rate)}
                </p>
                <p
                  data-gd-count={detail.health.open_p1_count}
                  data-gd-prefix="Open P1 incidents: "
                  className="mt-0.5 text-xs font-semibold text-[var(--text-secondary)]"
                >
                  Open P1 incidents: {detail.health.open_p1_count}
                </p>
              </article>

              <article
                data-gd-enter
                className="rounded-[20px] border border-[#F9BEC5]/70 bg-[#FFE2E5]/90 p-5 backdrop-blur-md dark:border-rose-500/25 dark:bg-rose-500/15 print:border-slate-200 print:bg-[#F8FAFC]"
              >
                <div className="flex h-9 w-9 items-center justify-center rounded-full bg-[#D11A2A] text-white dark:bg-[#EF3B4A]">
                  <ShieldAlert className="h-4 w-4" aria-hidden="true" />
                </div>
                <p
                  data-gd-count={detail.health.anomaly_days_count}
                  className="mt-3 text-xl font-extrabold text-[var(--text-primary)] tabular-nums"
                >
                  {formatInt(detail.health.anomaly_days_count)}
                </p>
                <p className="mt-0.5 text-xs font-semibold text-[var(--text-secondary)]">
                  {detail.health.last_anomaly_date
                    ? `Latest: ${detail.health.last_anomaly_date}`
                    : "No flagged days"}
                </p>
              </article>
            </div>

            {/* Daily History & 7-Day Forecast Band Chart */}
            <section
              data-gd-enter
              className="brief-section satim-card p-6"
              aria-label="Merchant daily history and forecast"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="inline-flex items-center gap-2 text-lg font-bold tracking-tight text-[var(--text-primary)]">
                      <TrendingUp
                        className="h-4 w-4 text-[var(--brand-crimson)]"
                        aria-hidden="true"
                      />
                      Daily History &amp; 7-Day Activity Forecast
                    </h2>
                    <span
                      className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${
                        isPeerBlend
                          ? "border-[#BBD6FF] bg-[#E0ECFF] text-[#1D5ED7] dark:border-sky-500/30 dark:bg-sky-500/15 dark:text-sky-300"
                          : "border-[#BBF7D0] bg-[#DCFCE7] text-[#15803D] dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-300"
                      }`}
                    >
                      <Sparkles className="h-3 w-3" aria-hidden="true" />
                      {isPeerBlend ? "Cold-Start Peer Blend" : "Own History Forecast"}
                    </span>
                  </div>
                  <p className="mt-1 text-xs font-medium text-[var(--text-muted)]">
                    Recent 30-day observed history paired with 7-day expected trajectory and
                    prediction band.
                  </p>
                </div>

                {/* Liquid-Glass Gliding Metric Toggle */}
                <div className="print:hidden">
                  <LiquidGlassTabs
                    options={METRIC_TABS}
                    value={chartMetric}
                    onChange={setChartMetric}
                    ariaLabel="Forecast metric"
                  />
                </div>
              </div>

              <div data-gd-chart className="mt-5 h-72 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart
                    data={chartSeries}
                    margin={{ top: 8, right: 12, left: 0, bottom: 0 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke={gridColor} vertical={false} />
                    <XAxis
                      dataKey="date"
                      tick={{ fontSize: 11, fill: axisColor }}
                      tickLine={false}
                      axisLine={false}
                      minTickGap={20}
                    />
                    <YAxis
                      tick={{ fontSize: 11, fill: axisColor }}
                      tickLine={false}
                      axisLine={false}
                      width={52}
                    />
                    <Tooltip content={<ForecastTooltip metric={chartMetric} />} />
                    <Area
                      type="monotone"
                      dataKey="bandBase"
                      stackId="fcBand"
                      stroke="none"
                      fill="transparent"
                      isAnimationActive={chartsAnimate}
                      animationDuration={750}
                    />
                    <Area
                      type="monotone"
                      dataKey="bandSpan"
                      stackId="fcBand"
                      stroke="none"
                      fill={crimsonAccent}
                      fillOpacity={isDark ? 0.24 : 0.16}
                      name="Prediction Band"
                      isAnimationActive={chartsAnimate}
                      animationDuration={800}
                    />
                    <Line
                      type="monotone"
                      dataKey="baseline"
                      stroke={baselineStroke}
                      strokeWidth={1.5}
                      strokeDasharray="4 4"
                      dot={false}
                      name="Baseline"
                      isAnimationActive={chartsAnimate}
                      animationDuration={750}
                    />
                    <Line
                      type="monotone"
                      dataKey="actual"
                      stroke={observedBlue}
                      strokeWidth={2.5}
                      dot={{ r: 2.5, fill: observedBlue }}
                      name="Observed"
                      isAnimationActive={chartsAnimate}
                      animationDuration={850}
                    />
                    <Line
                      type="monotone"
                      dataKey="expected"
                      stroke={crimsonAccent}
                      strokeWidth={2.75}
                      strokeDasharray="5 3"
                      dot={{ r: 3.5, fill: crimsonAccent }}
                      name="7-Day Forecast"
                      isAnimationActive={chartsAnimate}
                      animationDuration={950}
                    />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>

              {/* 7-Day Forecast Table */}
              {detail.forecasts.length > 0 ? (
                <div className="mt-6 overflow-x-auto border-t border-[var(--border-hairline)] pt-5">
                  <p className="mb-3 inline-flex items-center gap-1.5 text-xs font-bold text-[var(--text-primary)]">
                    <CalendarClock
                      className="h-3.5 w-3.5 text-[var(--brand-crimson)]"
                      aria-hidden="true"
                    />
                    7-Day Expected Operating Window
                  </p>
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-[var(--border-hairline)] text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                        <th className="pb-2.5 pr-3">Date</th>
                        <th className="px-2 pb-2.5">Calendar</th>
                        <th className="px-2 pb-2.5 text-right">Expected Tx</th>
                        <th className="px-2 pb-2.5 text-right">Tx Band</th>
                        <th className="px-2 pb-2.5 text-right">Expected Volume</th>
                        <th className="pl-2 pb-2.5 text-right">Volume Band</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-hairline)] tabular-nums">
                      {detail.forecasts.map((fc) => (
                        <tr key={fc.date} data-gd-row className="hover:bg-[var(--bg-subtle)]/60">
                          <td className="py-2.5 pr-3 font-semibold text-[var(--text-primary)]">
                            {fc.date}
                          </td>
                          <td className="px-2 py-2.5 text-[var(--text-muted)]">
                            {fc.is_holiday
                              ? "Public holiday"
                              : fc.is_weekend
                                ? "Weekend (Fri/Sat)"
                                : "Workday"}
                          </td>
                          <td
                            data-gd-count={fc.expected_tx_count.toFixed(1)}
                            data-gd-decimals="1"
                            className="px-2 py-2.5 text-right font-bold text-[var(--brand-crimson)]"
                          >
                            {fc.expected_tx_count.toFixed(1)}
                          </td>
                          <td className="px-2 py-2.5 text-right text-[var(--text-muted)]">
                            {fc.tx_lower.toFixed(1)} – {fc.tx_upper.toFixed(1)}
                          </td>
                          <td
                            data-gd-count={Math.round(fc.expected_amount_sum)}
                            data-gd-suffix=" DZD"
                            className="px-2 py-2.5 text-right font-bold text-[var(--text-primary)]"
                          >
                            {formatDzd(fc.expected_amount_sum)}
                          </td>
                          <td className="pl-2 py-2.5 text-right text-[var(--text-muted)]">
                            {formatCompactDzd(fc.amount_lower)} –{" "}
                            {formatCompactDzd(fc.amount_upper)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : null}
            </section>

            {/* Flagged Anomalies List */}
            <section
              className="brief-section satim-card p-6"
              aria-label="Merchant flagged anomalies"
            >
              <div>
                <h2 className="inline-flex items-center gap-2 text-lg font-bold tracking-tight text-[var(--text-primary)]">
                  <AlertTriangle
                    className="h-4 w-4 text-[var(--brand-crimson)]"
                    aria-hidden="true"
                  />
                  Flagged Operational Anomalies ({detail.anomalies.length})
                </h2>
                <p className="text-xs font-medium text-[var(--text-muted)]">
                  Grounded signal drivers and recommended SATIM actions for this merchant
                </p>
              </div>

              {detail.anomalies.length === 0 ? (
                <p className="mt-4 rounded-xl border border-[#BBF7D0] bg-[#DCFCE7]/70 px-4 py-3 text-xs font-semibold text-[#15803D] dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-300">
                  No flagged operational anomalies recorded for this merchant.
                </p>
              ) : (
                <div className="mt-4 space-y-3">
                  {detail.anomalies.map((anom) => (
                    <article
                      key={`${anom.merchant_id}-${anom.day}`}
                      className="rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] p-4"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="font-bold text-[var(--text-primary)] tabular-nums">
                            {anom.day}
                          </span>
                          <span className="rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-2.5 py-0.5 text-xs font-semibold text-[var(--text-primary)]">
                            {formatAnomalyLabel(anom.anomaly_type)}
                          </span>
                          <span
                            className={`rounded-lg border px-2.5 py-0.5 text-[11px] font-bold capitalize ${severityPillClass(
                              anom.severity
                            )}`}
                          >
                            {anom.severity}
                          </span>
                        </div>
                        <span className="text-xs font-bold text-[var(--text-primary)] tabular-nums">
                          Score {anom.anomaly_score.toFixed(3)}
                        </span>
                      </div>
                      {anom.explanation_summary ? (
                        <p className="mt-2 text-xs leading-relaxed text-[var(--text-secondary)]">
                          {anom.explanation_summary}
                        </p>
                      ) : null}
                      {anom.recommended_action ? (
                        <p className="mt-1.5 text-xs font-semibold text-[var(--brand-crimson)]">
                          Action: {anom.recommended_action}
                        </p>
                      ) : null}
                    </article>
                  ))}
                </div>
              )}
            </section>
          </>
        ) : null}
      </div>
    );
  }

  // ------------------------------------------------------------------------- Directory View
  return (
    <div ref={containerRef} className="space-y-5" data-testid="tab-panel-merchants">
      {/* Liquid-Glass Filter Bar */}
      <section
        data-gd-enter
        className="satim-card p-5"
        aria-label="Merchant filters"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <LiquidGlassTabs
            options={STATUS_TABS}
            value={statusFilter}
            onChange={setStatusFilter}
            ariaLabel="Filter merchants by health status"
          />

          <div className="flex flex-wrap items-center gap-2.5">
            <select
              aria-label="Category filter"
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              className="h-9 rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3.5 text-xs font-semibold text-[var(--text-primary)] focus:border-[var(--brand-crimson)] focus:bg-[var(--bg-surface)] focus:outline-none"
            >
              <option value="">All categories</option>
              {knownCategories.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </select>

            <div className="relative">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--text-muted)]"
                aria-hidden="true"
              />
              <input
                type="search"
                aria-label="Search merchants"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search merchant or category…"
                className="h-9 w-60 rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] pl-8 pr-3.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--brand-crimson)] focus:bg-[var(--bg-surface)] focus:outline-none"
              />
            </div>
          </div>
        </div>
      </section>

      {/* Directory Table */}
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
            onClick={() => void loadMerchants()}
            className="satim-btn-primary h-9 gap-1.5 px-4 text-xs font-semibold"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Retry
          </button>
        </div>
      ) : merchants.length === 0 ? (
        <div className="satim-card px-6 py-14 text-center">
          <p className="text-sm font-bold text-[var(--text-primary)]">
            No merchants match the current filter selection.
          </p>
        </div>
      ) : (
        <section
          data-gd-enter
          className="satim-card overflow-hidden"
          aria-label="Merchants directory"
        >
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-[var(--border-hairline)] bg-[var(--bg-subtle)]/70 text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                  <th className="py-3.5 pl-5 pr-3">Merchant</th>
                  <th className="px-3 py-3.5">Category</th>
                  <th className="px-3 py-3.5">Tier</th>
                  <th className="px-3 py-3.5">Health</th>
                  <th className="px-3 py-3.5 text-right">30d Tx</th>
                  <th className="px-3 py-3.5 text-right">30d Volume</th>
                  <th className="px-3 py-3.5 text-right">Decline Rate</th>
                  <th className="px-3 py-3.5 text-right">Open P1</th>
                  <th className="py-3.5 pl-3 pr-5">Latest Incident</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-hairline)] tabular-nums">
                {merchants.map((m) => (
                  <tr
                    key={m.merchant_id}
                    data-gd-row
                    onClick={() => void loadDetail(m.merchant_id)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        void loadDetail(m.merchant_id);
                      }
                    }}
                    tabIndex={0}
                    className="cursor-pointer transition-colors duration-150 hover:bg-[var(--bg-subtle)]/65 focus:bg-[var(--brand-crimson-soft)]/50 focus:outline-none"
                  >
                    <td className="whitespace-nowrap py-3.5 pl-5 pr-3">
                      <span className="font-bold text-[var(--text-primary)]">{m.merchant_id}</span>
                      {m.is_new_in_test ? (
                        <span className="ml-2 rounded-full bg-[var(--brand-crimson-soft)] px-2 py-0.5 text-[10px] font-bold text-[var(--brand-crimson-soft-text)]">
                          New
                        </span>
                      ) : null}
                    </td>
                    <td className="whitespace-nowrap px-3 py-3.5 text-[var(--text-secondary)]">
                      {m.category}
                    </td>
                    <td className="whitespace-nowrap px-3 py-3.5 capitalize text-[var(--text-muted)]">
                      {m.value_tier}
                    </td>
                    <td className="whitespace-nowrap px-3 py-3.5">
                      <span
                        className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-0.5 text-[11px] font-bold ${healthBadgeClass(
                          m.health_status
                        )}`}
                      >
                        <span>{formatHealthStatus(m.health_status)}</span>
                        <span data-gd-count={m.health_score.toFixed(1)} data-gd-decimals="1">
                          {m.health_score.toFixed(1)}
                        </span>
                      </span>
                    </td>
                    <td
                      data-gd-count={m.total_tx_30d}
                      className="whitespace-nowrap px-3 py-3.5 text-right text-[var(--text-secondary)]"
                    >
                      {formatInt(m.total_tx_30d)}
                    </td>
                    <td
                      data-gd-count={m.total_amount_30d}
                      data-gd-compact="dzd"
                      className="whitespace-nowrap px-3 py-3.5 text-right font-medium text-[var(--text-primary)]"
                    >
                      {formatCompactDzd(m.total_amount_30d)}
                    </td>
                    <td
                      data-gd-count={(m.avg_reject_rate * 100).toFixed(2)}
                      data-gd-decimals="2"
                      data-gd-suffix="%"
                      className="whitespace-nowrap px-3 py-3.5 text-right text-[var(--text-secondary)]"
                    >
                      {formatPercent(m.avg_reject_rate)}
                    </td>
                    <td className="whitespace-nowrap px-3 py-3.5 text-right">
                      <span
                        data-gd-count={m.open_p1_count}
                        className={`font-bold ${
                          m.open_p1_count > 0
                            ? "text-[var(--brand-crimson)]"
                            : "text-[var(--text-muted)]"
                        }`}
                      >
                        {m.open_p1_count}
                      </span>
                    </td>
                    <td className="whitespace-nowrap py-3.5 pl-3 pr-5 text-[var(--text-muted)]">
                      {m.last_anomaly_date
                        ? `${m.last_anomaly_date} · ${formatAnomalyLabel(m.last_anomaly_type)}`
                        : "None"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
