import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertOctagon,
  ArrowRight,
  CalendarCheck2,
  Download,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Store,
  Target,
} from "lucide-react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  Pie,
  PieChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { downloadCsv, fetchOverview, getTriageExportUrl } from "../api/client";
import type { OverviewResponse } from "../api/types";
import { useTheme } from "../context/ThemeContext";
import { shouldSkipMotion, useGlassyViewMotion } from "../hooks/useGlassyMotion";
import {
  formatAnomalyLabel,
  formatCompactDzd,
  formatDzd,
  formatInt,
  formatPercent,
} from "../utils/format";

interface OverviewViewProps {
  onOpenTriage: () => void;
}

const LEADERBOARD_ACCENTS = [
  {
    bar: "#D11A2A",
    barDark: "#EF3B4A",
    trackClass: "bg-[#FFE2E5] dark:bg-rose-500/20",
    pillClass:
      "border-[#FBC4CC] bg-[#FFE2E5]/70 text-[#9E111E] dark:border-rose-400/30 dark:bg-rose-500/15 dark:text-rose-200",
  },
  {
    bar: "#0EA5E9",
    barDark: "#38BDF8",
    trackClass: "bg-[#E0ECFF] dark:bg-sky-500/20",
    pillClass:
      "border-sky-300 bg-sky-50 text-sky-700 dark:border-sky-400/30 dark:bg-sky-500/15 dark:text-sky-200",
  },
  {
    bar: "#10B981",
    barDark: "#34D399",
    trackClass: "bg-[#DCFCE7] dark:bg-emerald-500/20",
    pillClass:
      "border-emerald-300 bg-emerald-50 text-emerald-700 dark:border-emerald-400/30 dark:bg-emerald-500/15 dark:text-emerald-200",
  },
  {
    bar: "#F59E0B",
    barDark: "#FBBF24",
    trackClass: "bg-[#FFF4DE] dark:bg-amber-500/20",
    pillClass:
      "border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-400/30 dark:bg-amber-500/15 dark:text-amber-200",
  },
];

const ANOMALY_RING_COLORS: string[] = [
  "#D11A2A",
  "#F59E0B",
  "#0EA5E9",
  "#10B981",
  "#8B5CF6",
  "#EC4899",
];

interface SplinePoint {
  date: string;
  shortDate: string;
  txCount: number;
  rollingTx: number;
  flaggedLoad: number;
  amountM: number;
  approvedTx: number;
  stabilityScore: number;
  anomalyCount: number;
  rejectRate: number;
  amountSum: number;
}

interface BentoTooltipProps {
  active?: boolean;
  payload?: Array<{ payload: SplinePoint }>;
}

function BentoSplineTooltip({ active, payload }: BentoTooltipProps) {
  if (!active || !payload || payload.length === 0) return null;
  const pt = payload[0].payload;
  return (
    <div className="rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-4 py-3 text-xs shadow-bentoHover">
      <p className="font-bold text-[var(--text-primary)] tabular-nums">{pt.date}</p>
      <div className="mt-2 space-y-1 text-[var(--text-secondary)] tabular-nums">
        <p className="flex items-center justify-between gap-5">
          <span>Transactions</span>
          <span className="font-bold text-[var(--text-primary)]">{formatInt(pt.txCount)}</span>
        </p>
        <p className="flex items-center justify-between gap-5">
          <span>Volume</span>
          <span className="font-bold text-[var(--text-primary)]">{formatDzd(pt.amountSum)}</span>
        </p>
        <p className="flex items-center justify-between gap-5">
          <span>Decline rate</span>
          <span className="font-bold text-[var(--text-primary)]">
            {formatPercent(pt.rejectRate)}
          </span>
        </p>
        <p className="flex items-center justify-between gap-5">
          <span>Flagged merchants</span>
          <span
            className={`font-bold ${
              pt.anomalyCount > 0 ? "text-[var(--brand-crimson)]" : "text-[var(--text-primary)]"
            }`}
          >
            {pt.anomalyCount}
          </span>
        </p>
      </div>
    </div>
  );
}

function OverviewSkeleton() {
  return (
    <div className="space-y-6" data-testid="overview-loading" aria-busy="true">
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        <div className="satim-card animate-pulse p-6 xl:col-span-7">
          <div className="h-5 w-44 rounded-lg bg-[var(--bg-subtle)]" />
          <div className="mt-5 grid grid-cols-2 gap-4 sm:grid-cols-4">
            {[0, 1, 2, 3].map((idx) => (
              <div key={idx} className="h-36 rounded-2xl bg-[var(--bg-subtle)]" />
            ))}
          </div>
        </div>
        <div className="satim-card h-64 animate-pulse p-6 xl:col-span-5" />
      </div>
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="satim-card h-72 animate-pulse p-6 lg:col-span-5" />
        <div className="satim-card h-72 animate-pulse p-6 lg:col-span-4" />
        <div className="satim-card h-72 animate-pulse p-6 lg:col-span-3" />
      </div>
    </div>
  );
}

export function OverviewView({ onOpenTriage }: OverviewViewProps) {
  const { isDark } = useTheme();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [data, setData] = useState<OverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useGlassyViewMotion(containerRef, [Boolean(data), loading]);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await fetchOverview();
      setData(response);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load overview metrics.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const enrichedSeries = useMemo<SplinePoint[]>(() => {
    if (!data) return [];
    const series = data.daily_network_series;
    const maxTx = Math.max(1, ...series.map((s) => s.tx_count));
    return series.map((pt, idx) => {
      const windowSlice = series.slice(Math.max(0, idx - 2), idx + 1);
      const rollingAvg =
        windowSlice.reduce((acc, cur) => acc + cur.tx_count, 0) / windowSlice.length;
      const approved = Math.max(0, Math.round(pt.tx_count * (1 - pt.reject_rate)));
      return {
        date: pt.date,
        shortDate: pt.date.slice(5),
        txCount: pt.tx_count,
        rollingTx: Math.round(rollingAvg),
        flaggedLoad: Math.min(maxTx, pt.anomaly_count * Math.max(25, Math.round(maxTx * 0.14))),
        amountM: Number((pt.amount_sum / 1_000_000).toFixed(2)),
        approvedTx: approved,
        stabilityScore: Number(((1 - pt.reject_rate) * 100).toFixed(2)),
        anomalyCount: pt.anomaly_count,
        rejectRate: pt.reject_rate,
        amountSum: pt.amount_sum,
      };
    });
  }, [data]);

  const recentBarSeries = useMemo(() => enrichedSeries.slice(-7), [enrichedSeries]);

  const categoryTargetSeries = useMemo(() => {
    if (!data) return [];
    return data.category_breakdown.slice(0, 6).map((cat) => ({
      shortCat: cat.category.slice(0, 4),
      health: Number(cat.avg_health_score.toFixed(1)),
      target: 85,
    }));
  }, [data]);

  const gridColor = isDark ? "rgba(255, 255, 255, 0.08)" : "#E7E8EA";
  const axisColor = isDark ? "#A6B0C3" : "#737791";
  const crimsonAccent = isDark ? "#EF3B4A" : "#D11A2A";
  const pieTooltipStyle = {
    backgroundColor: isDark ? "#131620" : "#FFFFFF",
    borderColor: isDark ? "rgba(255,255,255,0.12)" : "#E7E8EA",
    borderRadius: "12px",
    color: isDark ? "#F3F5F9" : "#151D48",
    fontSize: "12px",
  };

  if (loading) {
    return <OverviewSkeleton />;
  }

  if (error) {
    return (
      <div
        className="satim-card flex flex-col items-start justify-between gap-4 border-rose-300 bg-[#FFE2E5]/60 p-6 dark:border-rose-400/30 dark:bg-rose-500/15 sm:flex-row sm:items-center"
        role="alert"
      >
        <div>
          <h2 className="text-sm font-bold text-[#9E111E] dark:text-[#FF9EA6]">
            Unable to load network overview
          </h2>
          <p className="mt-1 text-xs text-[#9E111E]/90 dark:text-rose-200">{error}</p>
        </div>
        <button
          type="button"
          onClick={() => void loadData()}
          className="satim-btn-primary h-9 gap-1.5 px-4 text-xs font-semibold"
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          Retry
        </button>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="satim-card p-6 text-sm text-[var(--text-secondary)]">
        No network overview metrics available yet. Run the batch pipeline to populate artifacts.
      </div>
    );
  }

  const { network_kpis: kpis } = data;
  const maxCatTx = Math.max(1, ...data.category_breakdown.map((c) => c.total_tx));
  const maxAnomTypeCount = Math.max(
    1,
    ...data.anomaly_type_breakdown.map((entry) => entry.count)
  );
  const anomalousDaysCount = data.daily_network_series.filter(
    (pt) => pt.anomaly_count > 0
  ).length;
  const hasNov1Holiday = data.daily_network_series.some((pt) => pt.date === "2026-11-01");
  const acceptancePct = ((1 - kpis.avg_reject_rate) * 100).toFixed(2);
  const chartsAnimate = !shouldSkipMotion();

  return (
    <div ref={containerRef} className="space-y-6" data-testid="tab-panel-overview">
      {/* ROW 1: Network Summary (4 Theme-Aware Pastel KPI Cards) + Daily Activity Spline Insights */}
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        <section
          data-gd-enter
          className="satim-card flex flex-col justify-between p-6 xl:col-span-7"
          aria-label="Network summary"
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-lg font-bold tracking-tight text-[var(--text-primary)]">
                Network Summary
              </h2>
              <p data-gd-text className="mt-0.5 text-xs font-medium text-[var(--text-muted)]">
                Live SATIM Interbank Portfolio Telemetry
              </p>
            </div>
            <button
              type="button"
              onClick={() => void downloadCsv(getTriageExportUrl(), "satim_triage_queue.csv")}
              className="satim-btn-ghost h-8 gap-1.5 px-3 text-xs font-semibold"
            >
              <Download className="h-3.5 w-3.5 text-[var(--brand-crimson)]" aria-hidden="true" />
              Export
            </button>
          </div>

          {/* 4 Pastel / Dark-Tinted Glass KPI Tiles (Clean 2x2 Grid) */}
          <div className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2">
            {/* 1. Soft Rose / Dark Rose Glass — Open P1 Incidents */}
            <button
              type="button"
              data-gd-enter
              onClick={onOpenTriage}
              className="gd-glass-btn group flex flex-col justify-between rounded-[18px] border border-[#FBC4CC] bg-[#FFE2E5]/90 p-4 text-left backdrop-blur-md hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D11A2A] dark:border-rose-400/20 dark:bg-rose-500/15"
            >
              <div className="flex h-10 w-10 items-center justify-center rounded-full bg-[#D11A2A] text-white shadow-sm dark:bg-[#EF3B4A]">
                <AlertOctagon className="h-5 w-5" strokeWidth={2} aria-hidden="true" />
              </div>
              <div className="mt-3.5">
                <p
                  data-gd-count={kpis.open_p1_incidents}
                  className="text-2xl font-extrabold tracking-tight text-[#151D48] tabular-nums dark:text-[#F3F5F9]"
                >
                  {formatInt(kpis.open_p1_incidents)}
                </p>
                <p data-gd-text className="mt-1 text-xs font-semibold text-[#5B6178] dark:text-[#A6B0C3]">
                  Open P1 Incidents
                </p>
                <p className="mt-1.5 inline-flex items-center gap-1 text-[11px] font-bold text-[#9E111E] dark:text-[#FF9EA6]">
                  Open Triage Queue
                  <ArrowRight
                    className="h-3 w-3 transition-transform group-hover:translate-x-0.5"
                    aria-hidden="true"
                  />
                </p>
              </div>
            </button>

            {/* 2. Soft Amber / Dark Amber Glass — Total Transactions */}
            <article
              data-gd-enter
              className="flex flex-col justify-between rounded-[18px] border border-[#FDE2B0] bg-[#FFF4DE]/90 p-4 backdrop-blur-md transition-shadow duration-200 hover:shadow-md dark:border-amber-400/20 dark:bg-amber-500/15"
            >
              <div className="flex h-10 w-10 items-center justify-center rounded-full bg-amber-500 text-white shadow-sm">
                <Activity className="h-5 w-5" strokeWidth={2} aria-hidden="true" />
              </div>
              <div className="mt-3.5">
                <p
                  data-gd-count={kpis.total_tx}
                  className="text-2xl font-extrabold tracking-tight text-[#151D48] tabular-nums dark:text-[#F3F5F9]"
                >
                  {formatInt(kpis.total_tx)}
                </p>
                <p data-gd-text className="mt-1 text-xs font-semibold text-[#5B6178] dark:text-[#A6B0C3]">
                  Total Transactions
                </p>
                <p
                  data-gd-count={Math.round(kpis.total_amount_dzd)}
                  data-gd-suffix=" DZD"
                  className="mt-1.5 text-[11px] font-bold text-amber-800 tabular-nums dark:text-amber-300"
                >
                  {formatDzd(kpis.total_amount_dzd)}
                </p>
              </div>
            </article>

            {/* 3. Soft Mint / Dark Emerald Glass — Test Anomaly Days */}
            <article
              data-gd-enter
              className="flex flex-col justify-between rounded-[18px] border border-[#BBF7D0] bg-[#DCFCE7]/90 p-4 backdrop-blur-md transition-shadow duration-200 hover:shadow-md dark:border-emerald-400/20 dark:bg-emerald-500/15"
            >
              <div className="flex h-10 w-10 items-center justify-center rounded-full bg-emerald-500 text-white shadow-sm">
                <ShieldAlert className="h-5 w-5" strokeWidth={2} aria-hidden="true" />
              </div>
              <div className="mt-3.5">
                <p
                  data-gd-count={kpis.test_anomaly_days}
                  className="text-2xl font-extrabold tracking-tight text-[#151D48] tabular-nums dark:text-[#F3F5F9]"
                >
                  {formatInt(kpis.test_anomaly_days)}
                </p>
                <p data-gd-text className="mt-1 text-xs font-semibold text-[#5B6178] dark:text-[#A6B0C3]">
                  Test Anomaly Days
                </p>
                <p
                  data-gd-count={(kpis.avg_reject_rate * 100).toFixed(2)}
                  data-gd-decimals="2"
                  data-gd-prefix="Avg decline: "
                  data-gd-suffix="%"
                  className="mt-1.5 text-[11px] font-bold text-emerald-800 tabular-nums dark:text-emerald-300"
                >
                  Avg decline: {formatPercent(kpis.avg_reject_rate)}
                </p>
              </div>
            </article>

            {/* 4. Soft Blue / Dark Sky Glass — Active Merchants */}
            <article
              data-gd-enter
              className="flex flex-col justify-between rounded-[18px] border border-[#C3DAFF] bg-[#E0ECFF]/90 p-4 backdrop-blur-md transition-shadow duration-200 hover:shadow-md dark:border-sky-400/20 dark:bg-sky-500/15"
            >
              <div className="flex h-10 w-10 items-center justify-center rounded-full bg-sky-500 text-white shadow-sm">
                <Store className="h-5 w-5" strokeWidth={2} aria-hidden="true" />
              </div>
              <div className="mt-3.5">
                <p
                  data-gd-count={kpis.total_merchants}
                  className="text-2xl font-extrabold tracking-tight text-[#151D48] tabular-nums dark:text-[#F3F5F9]"
                >
                  {formatInt(kpis.total_merchants)}
                </p>
                <p data-gd-text className="mt-1 text-xs font-semibold text-[#5B6178] dark:text-[#A6B0C3]">
                  Active Merchants
                </p>
                <div className="mt-1.5 flex flex-nowrap items-center gap-1.5 text-[10px] font-bold tabular-nums">
                  <span
                    data-gd-count={kpis.healthy_count}
                    data-gd-suffix=" Healthy"
                    className="whitespace-nowrap rounded-md bg-white/85 px-2 py-0.5 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-200"
                  >
                    {kpis.healthy_count} Healthy
                  </span>
                  <span
                    data-gd-count={kpis.watch_count}
                    data-gd-suffix=" Watch"
                    className="whitespace-nowrap rounded-md bg-white/85 px-2 py-0.5 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200"
                  >
                    {kpis.watch_count} Watch
                  </span>
                  <span
                    data-gd-count={kpis.at_risk_count}
                    data-gd-suffix=" At-Risk"
                    className="whitespace-nowrap rounded-md bg-white/85 px-2 py-0.5 text-[#9E111E] dark:bg-rose-500/25 dark:text-rose-200"
                  >
                    {kpis.at_risk_count} At-Risk
                  </span>
                </div>
              </div>
            </article>
          </div>
        </section>

        {/* Top-Right (5 cols): Daily Activity Insights Smooth Spline Chart */}
        <section
          data-gd-enter
          className="satim-card flex flex-col justify-between p-6 xl:col-span-5"
          aria-label="Daily network activity chart"
        >
          <div className="flex flex-col gap-2">
            <div>
              <h2 className="motion-blur-vertical text-lg font-bold tracking-tight text-[var(--text-primary)]">
                Daily Activity Insights
              </h2>
              <p className="text-xs font-medium text-[var(--text-muted)]">
                {anomalousDaysCount} calendar days with operational alerts
              </p>
            </div>
            {hasNov1Holiday ? (
              <span
                data-testid="holiday-normalization-badge"
                className="inline-flex max-w-full items-center gap-1.5 self-start whitespace-normal rounded-xl bg-[var(--brand-crimson-soft)] px-2.5 py-1 text-[10.5px] font-bold leading-snug text-[var(--brand-crimson-soft-text)]"
              >
                <CalendarCheck2 className="h-3 w-3 shrink-0" aria-hidden="true" />
                <span>Nov 1 · Holiday (0 False Alarms) — Algerian public holiday</span>
              </span>
            ) : null}
          </div>

          {enrichedSeries.length === 0 ? (
            <div className="mt-4 rounded-xl border border-dashed border-[var(--border-hairline)] bg-[var(--bg-subtle)] py-10 text-center text-xs text-[var(--text-muted)]">
              No daily network series available.
            </div>
          ) : (
            <>
              <div data-gd-chart className="mt-3 h-48 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart
                    data={enrichedSeries}
                    margin={{ top: 12, right: 12, left: 4, bottom: 4 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke={gridColor} vertical={false} />
                    <XAxis
                      dataKey="date"
                      tickFormatter={(v: string) => v.slice(5)}
                      tick={{ fontSize: 10, fill: axisColor }}
                      tickLine={false}
                      axisLine={false}
                      minTickGap={22}
                    />
                    <YAxis
                      tick={{ fontSize: 10, fill: axisColor }}
                      tickLine={false}
                      axisLine={false}
                      width={46}
                    />
                    <Tooltip content={<BentoSplineTooltip />} />
                    {hasNov1Holiday ? (
                      <ReferenceLine
                        x="2026-11-01"
                        stroke={crimsonAccent}
                        strokeDasharray="4 4"
                        strokeWidth={1.5}
                        label={{
                          value: "Nov 1 · Holiday (0 False Alarms)",
                          position: "insideTopRight",
                          fill: crimsonAccent,
                          fontSize: 9,
                          fontWeight: 700,
                        }}
                      />
                    ) : null}
                    <Line
                      type="monotone"
                      dataKey="txCount"
                      stroke="#38BDF8"
                      strokeWidth={2.75}
                      dot={false}
                      activeDot={{ r: 5, fill: "#38BDF8" }}
                      name="Daily Tx"
                      isAnimationActive={chartsAnimate}
                      animationDuration={850}
                      animationEasing="ease-out"
                    />
                    <Line
                      type="monotone"
                      dataKey="rollingTx"
                      stroke="#10B981"
                      strokeWidth={2.5}
                      dot={false}
                      activeDot={{ r: 4, fill: "#10B981" }}
                      name="3d Trend"
                      isAnimationActive={chartsAnimate}
                      animationDuration={950}
                      animationEasing="ease-out"
                    />
                    <Line
                      type="monotone"
                      dataKey="flaggedLoad"
                      stroke={crimsonAccent}
                      strokeWidth={2.5}
                      dot={false}
                      activeDot={{ r: 5, fill: crimsonAccent }}
                      name="Alert Load"
                      isAnimationActive={chartsAnimate}
                      animationDuration={1050}
                      animationEasing="ease-out"
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>

              <div className="mt-3 flex flex-wrap items-center justify-center gap-4 text-[11px] font-semibold text-[var(--text-secondary)]">
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-[3px] bg-sky-400" aria-hidden="true" />
                  Daily Tx
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span
                    className="h-2.5 w-2.5 rounded-[3px]"
                    style={{ backgroundColor: crimsonAccent }}
                    aria-hidden="true"
                  />
                  Alert Load
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-[3px] bg-emerald-500" aria-hidden="true" />
                  Rolling Baseline
                </span>
              </div>
            </>
          )}
        </section>
      </div>

      {/* ROW 2: 3-Column Bento (Daily Volume Bars + Stability Area + Health vs Target) */}
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        {/* Card 2A (5 cols): Daily Volume & Settled Flow */}
        <section
          data-gd-enter
          className="satim-card flex flex-col justify-between p-6 xl:col-span-5"
          aria-label="Daily transaction comparison"
        >
          <div>
            <h2 className="text-lg font-bold tracking-tight text-[var(--text-primary)]">
              Daily Volume &amp; Settled Flow
            </h2>
            <p className="text-xs font-medium text-[var(--text-muted)]">
              Total vs. accepted daily transactions (recent 7-day window)
            </p>
          </div>

          <div data-gd-chart className="mt-4 h-52 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={recentBarSeries}
                margin={{ top: 12, right: 12, left: 4, bottom: 4 }}
                barGap={4}
              >
                <CartesianGrid strokeDasharray="3 3" stroke={gridColor} vertical={false} />
                <XAxis
                  dataKey="shortDate"
                  tick={{ fontSize: 10, fill: axisColor }}
                  tickLine={false}
                  axisLine={false}
                />
                <YAxis
                  tick={{ fontSize: 10, fill: axisColor }}
                  tickLine={false}
                  axisLine={false}
                  width={46}
                />
                <Tooltip content={<BentoSplineTooltip />} />
                <Bar
                  dataKey="txCount"
                  fill="#0EA5E9"
                  radius={[4, 4, 0, 0]}
                  barSize={10}
                  name="Total Tx"
                  isAnimationActive={chartsAnimate}
                  animationDuration={800}
                  animationEasing="ease-out"
                />
                <Bar
                  dataKey="approvedTx"
                  fill="#10B981"
                  radius={[4, 4, 0, 0]}
                  barSize={10}
                  name="Accepted Tx"
                  isAnimationActive={chartsAnimate}
                  animationDuration={920}
                  animationEasing="ease-out"
                />
              </BarChart>
            </ResponsiveContainer>
          </div>

          <div className="mt-3 flex items-center justify-center gap-6 text-xs font-medium text-[var(--text-secondary)]">
            <span className="inline-flex items-center gap-2">
              <span className="h-2.5 w-2.5 rounded-full bg-sky-500" aria-hidden="true" />
              Total Submitted
            </span>
            <span className="inline-flex items-center gap-2">
              <span className="h-2.5 w-2.5 rounded-full bg-emerald-500" aria-hidden="true" />
              Accepted Settlement
            </span>
          </div>
        </section>

        {/* Card 2B (4 cols): Network Acceptance Stability Dual Area */}
        <section
          data-gd-enter
          className="satim-card flex flex-col justify-between p-6 xl:col-span-4"
          aria-label="Network acceptance stability"
        >
          <div>
            <h2 className="text-lg font-bold tracking-tight text-[var(--text-primary)]">
              Acceptance Stability
            </h2>
            <p className="text-xs font-medium text-[var(--text-muted)]">
              Daily authorization rate &amp; volume trajectory
            </p>
          </div>

          <div data-gd-chart className="mt-4 h-44 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart
                data={enrichedSeries}
                margin={{ top: 12, right: 12, left: 4, bottom: 4 }}
              >
                <defs>
                  <linearGradient id="satimEmeraldFill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#10B981" stopOpacity={0.34} />
                    <stop offset="95%" stopColor="#10B981" stopOpacity={0.02} />
                  </linearGradient>
                  <linearGradient id="satimSkyFill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#0EA5E9" stopOpacity={0.3} />
                    <stop offset="95%" stopColor="#0EA5E9" stopOpacity={0.02} />
                  </linearGradient>
                </defs>
                <XAxis dataKey="shortDate" hide />
                <YAxis domain={[60, 100]} hide />
                <Tooltip content={<BentoSplineTooltip />} />
                <Area
                  type="monotone"
                  dataKey="stabilityScore"
                  stroke="#10B981"
                  strokeWidth={2.5}
                  fill="url(#satimEmeraldFill)"
                  dot={{ r: 2.5, fill: "#10B981" }}
                  isAnimationActive={chartsAnimate}
                  animationDuration={850}
                  animationEasing="ease-out"
                />
                <Area
                  type="monotone"
                  dataKey="amountM"
                  stroke="#0EA5E9"
                  strokeWidth={2.25}
                  fill="url(#satimSkyFill)"
                  dot={{ r: 2.5, fill: "#0EA5E9" }}
                  isAnimationActive={chartsAnimate}
                  animationDuration={950}
                  animationEasing="ease-out"
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>

          <div className="mt-3 grid grid-cols-2 divide-x divide-[var(--border-hairline)] border-t border-[var(--border-hairline)] pt-3 text-center">
            <div>
              <p className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--text-muted)]">
                <span className="h-2 w-2 rounded-full bg-sky-500" aria-hidden="true" />
                Portfolio Volume
              </p>
              <p
                data-gd-count={kpis.total_amount_dzd}
                data-gd-compact="dzd"
                className="mt-0.5 text-sm font-bold text-[var(--text-primary)] tabular-nums"
              >
                {formatCompactDzd(kpis.total_amount_dzd)}
              </p>
            </div>
            <div>
              <p className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--text-muted)]">
                <span className="h-2 w-2 rounded-full bg-emerald-500" aria-hidden="true" />
                Acceptance Rate
              </p>
              <p
                data-gd-count={acceptancePct}
                data-gd-decimals="2"
                data-gd-suffix="%"
                className="mt-0.5 text-sm font-bold text-[var(--text-primary)] tabular-nums"
              >
                {acceptancePct}%
              </p>
            </div>
          </div>
        </section>

        {/* Card 2C (3 cols): Health Benchmark vs Target */}
        <section
          data-gd-enter
          className="satim-card flex flex-col justify-between p-6 xl:col-span-3"
          aria-label="Health target vs reality"
        >
          <div>
            <h2 className="text-lg font-bold tracking-tight text-[var(--text-primary)]">
              Health vs. Target
            </h2>
            <p className="text-xs font-medium text-[var(--text-muted)]">
              Observed sector score vs. 85 SLA target
            </p>
          </div>

          <div data-gd-chart className="mt-3 h-36 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={categoryTargetSeries}
                margin={{ top: 12, right: 12, left: 4, bottom: 4 }}
                barGap={3}
              >
                <XAxis
                  dataKey="shortCat"
                  tick={{ fontSize: 10, fill: axisColor }}
                  tickLine={false}
                  axisLine={false}
                />
                <YAxis domain={[0, 100]} hide />
                <Bar
                  dataKey="health"
                  fill="#10B981"
                  radius={[4, 4, 0, 0]}
                  barSize={9}
                  isAnimationActive={chartsAnimate}
                  animationDuration={780}
                />
                <Bar
                  dataKey="target"
                  fill="#F59E0B"
                  radius={[4, 4, 0, 0]}
                  barSize={9}
                  isAnimationActive={chartsAnimate}
                  animationDuration={900}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>

          <div className="mt-3 space-y-2.5">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#FFE2E5] text-[#D11A2A] dark:bg-rose-500/20 dark:text-[#FF9EA6]">
                  <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                </span>
                <div>
                  <p className="text-xs font-bold text-[var(--text-primary)]">P1 Triage Load</p>
                  <p className="text-[10px] text-[var(--text-muted)]">Critical incidents</p>
                </div>
              </div>
              <span
                data-gd-count={data.triage_counts.P1}
                data-gd-suffix=" items"
                className="text-sm font-bold text-[var(--brand-crimson)] tabular-nums"
              >
                {data.triage_counts.P1} items
              </span>
            </div>

            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#FFF4DE] text-amber-600 dark:bg-amber-500/20 dark:text-amber-300">
                  <Target className="h-4 w-4" aria-hidden="true" />
                </span>
                <div>
                  <p className="text-xs font-bold text-[var(--text-primary)]">Total Triage</p>
                  <p className="text-[10px] text-[var(--text-muted)]">All priority bands</p>
                </div>
              </div>
              <span
                data-gd-count={data.triage_counts.total}
                data-gd-suffix=" total"
                className="text-sm font-bold text-amber-600 tabular-nums dark:text-amber-300"
              >
                {data.triage_counts.total} total
              </span>
            </div>
          </div>
        </section>
      </div>

      {/* ROW 3: Category Leaderboard + Operational Anomaly Ring */}
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        <section data-gd-enter className="satim-card p-6 xl:col-span-7" aria-label="Category breakdown">
          <div>
            <h2 className="text-lg font-bold tracking-tight text-[var(--text-primary)]">
              Category Breakdown
            </h2>
            <p className="text-xs font-medium text-[var(--text-muted)]">
              Merchant portfolio volume, incident load, and average operational health
            </p>
          </div>

          {data.category_breakdown.length === 0 ? (
            <p className="mt-4 text-sm text-[var(--text-muted)]">No category metrics available.</p>
          ) : (
            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[var(--border-hairline)] text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                    <th className="pb-3 pr-2">#</th>
                    <th className="pb-3 px-2">Category</th>
                    <th className="pb-3 px-2">Volume Share</th>
                    <th className="pb-3 px-2 text-right">Merchants</th>
                    <th className="pb-3 px-2 text-right">Volume</th>
                    <th className="pb-3 px-2 text-right">Anomalies</th>
                    <th className="pb-3 pl-2 text-right">Health</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-hairline)] tabular-nums">
                  {data.category_breakdown.map((row, idx) => {
                    const accent = LEADERBOARD_ACCENTS[idx % LEADERBOARD_ACCENTS.length];
                    const sharePct = Math.max(10, Math.round((row.total_tx / maxCatTx) * 100));
                    return (
                      <tr
                        key={row.category}
                        data-gd-row
                        className="transition-colors duration-150 hover:bg-[var(--bg-subtle)]/70"
                      >
                        <td className="py-3.5 pr-2 font-semibold text-[var(--text-muted)]">
                          {String(idx + 1).padStart(2, "0")}
                        </td>
                        <td className="py-3.5 px-2 font-semibold text-[var(--text-primary)]">
                          {row.category}
                        </td>
                        <td className="w-36 py-3.5 px-2">
                          <div
                            className={`h-1.5 w-full overflow-hidden rounded-full ${accent.trackClass}`}
                          >
                            <div
                              data-gd-bar
                              className="h-full rounded-full transition-all duration-500 ease-apple"
                              style={{
                                width: `${sharePct}%`,
                                backgroundColor: isDark ? accent.barDark : accent.bar,
                              }}
                            />
                          </div>
                        </td>
                        <td
                          data-gd-count={row.merchant_count}
                          className="py-3.5 px-2 text-right text-[var(--text-secondary)]"
                        >
                          {formatInt(row.merchant_count)}
                        </td>
                        <td
                          data-gd-count={row.total_amount_dzd}
                          data-gd-compact="dzd"
                          className="py-3.5 px-2 text-right font-medium text-[var(--text-primary)]"
                        >
                          {formatCompactDzd(row.total_amount_dzd)}
                        </td>
                        <td className="py-3.5 px-2 text-right">
                          <span
                            data-gd-count={row.anomaly_days}
                            className={`font-bold ${
                              row.anomaly_days > 0
                                ? "text-[var(--brand-crimson)]"
                                : "text-[var(--text-muted)]"
                            }`}
                          >
                            {formatInt(row.anomaly_days)}
                          </span>
                        </td>
                        <td className="py-3.5 pl-2 text-right">
                          <span
                            data-gd-count={row.avg_health_score.toFixed(1)}
                            data-gd-decimals="1"
                            className={`inline-block rounded-lg border px-2.5 py-0.5 text-[11px] font-bold ${accent.pillClass}`}
                          >
                            {row.avg_health_score.toFixed(1)}
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {/* Card 3B (5 cols): Operational Anomaly Ring & Distribution */}
        <section data-gd-enter className="satim-card p-6 xl:col-span-5" aria-label="Anomaly type breakdown">
          <div>
            <h2 className="text-lg font-bold tracking-tight text-[var(--text-primary)]">
              Operational Anomaly Types
            </h2>
            <p className="text-xs font-medium text-[var(--text-muted)]">
              Interactive distribution of detected merchant-day operational incidents
            </p>
          </div>

          {data.anomaly_type_breakdown.length === 0 ? (
            <p className="mt-4 text-sm text-[var(--text-muted)]">
              No flagged incidents in this period.
            </p>
          ) : (
            <div className="mt-4 flex flex-col items-center gap-5 sm:flex-row sm:items-start">
              <div data-gd-chart className="h-44 w-full shrink-0 sm:w-44">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie
                      data={data.anomaly_type_breakdown}
                      dataKey="count"
                      nameKey="anomaly_type"
                      innerRadius={42}
                      outerRadius={68}
                      paddingAngle={3}
                      isAnimationActive={chartsAnimate}
                      animationDuration={900}
                      animationEasing="ease-out"
                    >
                      {data.anomaly_type_breakdown.map((entry, idx) => (
                        <Cell
                          key={entry.anomaly_type}
                          fill={ANOMALY_RING_COLORS[idx % ANOMALY_RING_COLORS.length]}
                        />
                      ))}
                    </Pie>
                    <Tooltip
                      contentStyle={pieTooltipStyle}
                      formatter={(val: number, name: string) => [
                        `${val} days`,
                        formatAnomalyLabel(String(name)),
                      ]}
                    />
                  </PieChart>
                </ResponsiveContainer>
              </div>

              <ul className="w-full min-w-0 flex-1 space-y-3">
                {data.anomaly_type_breakdown.map((item, idx) => {
                  const barWidth = Math.max(
                    10,
                    Math.round((item.count / maxAnomTypeCount) * 100)
                  );
                  const color = ANOMALY_RING_COLORS[idx % ANOMALY_RING_COLORS.length];
                  return (
                    <li key={item.anomaly_type} className="space-y-1.5">
                      <div className="flex items-start justify-between gap-3 text-xs">
                        <div className="min-w-0 flex-1">
                          <p className="font-semibold leading-snug text-[var(--text-primary)]">
                            {formatAnomalyLabel(item.anomaly_type)}
                          </p>
                          <p className="mt-0.5 font-mono text-[10px] leading-none text-[var(--text-muted)]">
                            {item.anomaly_type}
                          </p>
                        </div>
                        <span className="shrink-0 font-bold text-[var(--text-primary)] tabular-nums">
                          <span data-gd-count={item.count}>{formatInt(item.count)}</span> (
                          <span
                            data-gd-count={(item.share * 100).toFixed(1)}
                            data-gd-decimals="1"
                            data-gd-suffix="%"
                          >
                            {formatPercent(item.share, 1)}
                          </span>
                          )
                        </span>
                      </div>
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-subtle)]">
                        <div
                          data-gd-bar
                          className="h-full rounded-full transition-all duration-300 ease-apple"
                          style={{ width: `${barWidth}%`, backgroundColor: color }}
                        />
                      </div>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
