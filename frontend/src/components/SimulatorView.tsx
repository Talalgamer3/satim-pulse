import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Award,
  CheckCircle2,
  Lock,
  RefreshCw,
  ShieldCheck,
  Sliders,
  XCircle,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { fetchModelComparison, fetchThresholdSimulation } from "../api/client";
import type {
  ModelComparisonResponse,
  ModelMetricsRow,
  ThresholdSimulationResponse,
} from "../api/types";
import { useTheme } from "../context/ThemeContext";
import {
  shouldSkipMotion,
  useGlassyCounters,
  useGlassyViewMotion,
} from "../hooks/useGlassyMotion";
import { formatInt, formatPercent } from "../utils/format";
import { LiquidGlassTabs } from "./LiquidGlassTabs";

const DEFAULT_PRODUCTION_THRESHOLD = 0.82;

const PRESET_TABS: Array<{ value: string; label: string; title: string }> = [
  { value: "0.70", label: "High Recall 0.70", title: "Broader capture, higher review load" },
  { value: "0.82", label: "Production 0.82", title: "Locked submission optimum" },
  { value: "0.90", label: "High Precision 0.90", title: "Strictest operational filtering" },
];

const MODEL_DISPLAY_NAMES: Record<string, string> = {
  hybrid_engine: "Hybrid Operational Engine",
  lightgbm: "LightGBM Classifier",
  isolation_forest: "Isolation Forest",
  rule_baseline: "Statistical Signal Rules",
};

function formatModelName(rawName: string): string {
  return (
    MODEL_DISPLAY_NAMES[rawName] ??
    rawName
      .split("_")
      .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
      .join(" ")
  );
}

interface BarChartMetricPoint {
  metric: string;
  pct: number;
  color: string;
}

interface MetricTooltipProps {
  active?: boolean;
  payload?: Array<{ payload: BarChartMetricPoint }>;
}

function MetricTooltip({ active, payload }: MetricTooltipProps) {
  if (!active || !payload || payload.length === 0) return null;
  const pt = payload[0].payload;
  return (
    <div className="rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-surface)]/95 px-3.5 py-2.5 text-xs shadow-bentoHover backdrop-blur-md">
      <p className="font-bold text-[var(--text-primary)]">{pt.metric}</p>
      <p className="mt-0.5 font-semibold text-[var(--brand-crimson)] tabular-nums">
        {pt.pct.toFixed(1)}%
      </p>
    </div>
  );
}

function SimulatorSkeleton() {
  return (
    <div className="space-y-6" data-testid="simulator-loading" aria-busy="true">
      <div className="satim-card animate-pulse p-6">
        <div className="h-5 w-56 rounded-lg bg-[var(--bg-subtle)]" />
        <div className="mt-4 h-12 w-full rounded-2xl bg-[var(--bg-subtle)]" />
        <div className="mt-5 grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="h-40 rounded-2xl bg-[var(--bg-subtle)]" />
          <div className="h-40 rounded-2xl bg-[var(--bg-subtle)]" />
        </div>
      </div>
      <div className="satim-card animate-pulse p-6">
        <div className="h-5 w-48 rounded-lg bg-[var(--bg-subtle)]" />
        <div className="mt-4 space-y-2.5">
          {[0, 1, 2].map((idx) => (
            <div key={idx} className="h-10 w-full rounded-xl bg-[var(--bg-subtle)]" />
          ))}
        </div>
      </div>
    </div>
  );
}

export function SimulatorView() {
  const { isDark } = useTheme();
  const containerRef = useRef<HTMLElement | null>(null);
  const simCountersRef = useRef<HTMLDivElement | null>(null);
  const [threshold, setThreshold] = useState<number>(DEFAULT_PRODUCTION_THRESHOLD);
  const [comparison, setComparison] = useState<ModelComparisonResponse | null>(null);
  const [simulation, setSimulation] = useState<ThresholdSimulationResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [simUpdating, setSimUpdating] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const simSeqRef = useRef<number>(0);

  const gridColor = isDark ? "rgba(255, 255, 255, 0.08)" : "#F1F5F9";
  const axisColor = isDark ? "#A6B0C3" : "#737791";
  const crimsonAccent = isDark ? "#EF3B4A" : "#D11A2A";

  const runSimulation = useCallback(async (nextThreshold: number) => {
    const seq = ++simSeqRef.current;
    setSimUpdating(true);
    try {
      const simRes = await fetchThresholdSimulation(nextThreshold);
      if (seq === simSeqRef.current) {
        setSimulation(simRes);
        setError(null);
      }
    } catch (err) {
      if (seq === simSeqRef.current) {
        setError(err instanceof Error ? err.message : "Failed to run threshold simulation");
      }
    } finally {
      if (seq === simSeqRef.current) {
        setSimUpdating(false);
      }
    }
  }, []);

  const loadInitial = useCallback(async () => {
    setLoading(true);
    setError(null);
    const seq = ++simSeqRef.current;
    try {
      const [compRes, simRes] = await Promise.all([
        fetchModelComparison(),
        fetchThresholdSimulation(DEFAULT_PRODUCTION_THRESHOLD),
      ]);
      if (seq === simSeqRef.current) {
        setComparison(compRes);
        setSimulation(simRes);
        setThreshold(DEFAULT_PRODUCTION_THRESHOLD);
      }
    } catch (err) {
      if (seq === simSeqRef.current) {
        setError(err instanceof Error ? err.message : "Failed to load simulator and model metrics");
      }
    } finally {
      if (seq === simSeqRef.current) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadInitial();
  }, [loadInitial]);

  const handleThresholdChange = useCallback(
    (nextValue: number) => {
      const clamped = Math.min(0.99, Math.max(0.05, Number(nextValue.toFixed(2))));
      setThreshold(clamped);
      void runSimulation(clamped);
    },
    [runSimulation]
  );

  const chartData = useMemo<BarChartMetricPoint[]>(() => {
    if (!simulation) return [];
    const tm = simulation.train_metrics;
    return [
      { metric: "Day Prec", pct: Number((tm.day_precision * 100).toFixed(1)), color: crimsonAccent },
      { metric: "Day Rec", pct: Number((tm.day_recall * 100).toFixed(1)), color: isDark ? "#38BDF8" : "#0095FF" },
      { metric: "Day F1", pct: Number((tm.day_f1 * 100).toFixed(1)), color: "#00E096" },
      {
        metric: "Ep Prec",
        pct: Number((tm.episode_precision * 100).toFixed(1)),
        color: isDark ? "#F59E0B" : "#FF8F0D",
      },
      {
        metric: "Ep F1",
        pct: Number((tm.episode_f1 * 100).toFixed(1)),
        color: "#22C55E",
      },
    ];
  }, [simulation, crimsonAccent, isDark]);

  const selectedModel: ModelMetricsRow | undefined = useMemo(
    () => comparison?.models.find((m) => m.selected) ?? comparison?.models[0],
    [comparison]
  );

  const productionThreshold = comparison?.threshold ?? DEFAULT_PRODUCTION_THRESHOLD;

  useGlassyViewMotion(containerRef, [loading]);
  useGlassyCounters(simCountersRef, [
    simulation?.threshold,
    simulation?.test_summary.n_pred_days,
    simulation?.train_metrics.day_f1,
  ]);
  const chartsAnimate = !shouldSkipMotion();

  return (
    <section
      ref={containerRef}
      className="space-y-6"
      aria-label="Simulator & Models workspace"
      data-testid="tab-panel-simulator"
    >
      {loading ? (
        <SimulatorSkeleton />
      ) : error && !comparison && !simulation ? (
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
                Unable to load threshold simulator &amp; model benchmarks
              </h2>
              <p className="mt-0.5 text-xs text-[#9E111E] dark:text-rose-300">{error}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => void loadInitial()}
            className="satim-btn-primary h-9 gap-1.5 px-4 text-xs font-semibold"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Retry
          </button>
        </div>
      ) : (
        <>
          {error && (
            <div
              role="alert"
              className="flex items-center justify-between gap-3 rounded-2xl border border-[#F9BEC5] bg-[#FFE2E5] px-4 py-3 text-xs text-[#9E111E] dark:border-rose-500/30 dark:bg-rose-500/15 dark:text-rose-300"
            >
              <span className="flex items-center gap-2">
                <AlertTriangle
                  className="h-4 w-4 shrink-0 text-[var(--brand-crimson)]"
                  aria-hidden="true"
                />
                {error}
              </span>
              <button
                type="button"
                onClick={() => void runSimulation(threshold)}
                className="satim-btn-primary h-7 gap-1 px-3 text-xs font-semibold"
              >
                <RefreshCw className="h-3 w-3" aria-hidden="true" />
                Retry
              </button>
            </div>
          )}

          {/* Interactive Threshold Simulator Bento Card */}
          <div data-gd-enter className="satim-card p-6">
            <div className="flex flex-col gap-3 border-b border-[var(--border-hairline)] pb-5 lg:flex-row lg:items-start lg:justify-between">
              <div className="flex items-start gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-[var(--brand-crimson-soft)] text-[var(--brand-crimson)]">
                  <Sliders className="h-5 w-5" aria-hidden="true" />
                </div>
                <div>
                  <h2 className="motion-blur-vertical text-lg font-bold tracking-tight text-[var(--text-primary)]">
                    Interactive Threshold Simulator
                  </h2>
                  <p className="mt-0.5 text-xs font-medium text-[var(--text-muted)]">
                    Explore the precision–recall tradeoff and operational alert workload across
                    candidate score thresholds.
                  </p>
                </div>
              </div>

              <div
                data-testid="readonly-simulation-notice"
                className="inline-flex items-center gap-2 rounded-xl border border-[var(--brand-crimson)]/25 bg-[var(--brand-crimson-soft)] px-3.5 py-2 text-xs text-[var(--text-primary)]"
              >
                <Lock
                  className="h-3.5 w-3.5 shrink-0 text-[var(--brand-crimson)]"
                  aria-hidden="true"
                />
                <span>
                  Read-only simulation — production submission (
                  <code className="font-mono text-[11px] font-semibold text-[var(--brand-crimson)]">
                    outputs/y_pred_anomalies.csv
                  </code>
                  ) stays locked at{" "}
                  <strong className="font-bold text-[var(--text-primary)] tabular-nums">
                    τ = {productionThreshold.toFixed(2)}
                  </strong>
                </span>
              </div>
            </div>

            {/* Slider + Liquid-Glass Presets */}
            <div className="mt-5 rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] p-5">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <label
                  htmlFor="threshold-slider"
                  className="text-xs font-bold uppercase tracking-wider text-[var(--text-muted)]"
                >
                  Candidate Decision Threshold
                </label>
                <div className="flex items-center gap-2">
                  {simUpdating && (
                    <span className="text-xs font-semibold text-[var(--brand-crimson)]">
                      Recalculating…
                    </span>
                  )}
                  <span
                    data-testid="active-threshold-value"
                    className="liquid-glass-pill rounded-xl px-3.5 py-1 text-sm font-bold text-white tabular-nums"
                  >
                    τ = {threshold.toFixed(2)}
                  </span>
                </div>
              </div>

              <div className="mt-4 flex items-center gap-3">
                <span className="text-xs font-semibold text-[var(--text-muted)] tabular-nums">
                  0.05
                </span>
                <input
                  id="threshold-slider"
                  type="range"
                  min={0.05}
                  max={0.99}
                  step={0.01}
                  value={threshold}
                  aria-label="Anomaly score threshold"
                  onChange={(e) => handleThresholdChange(parseFloat(e.target.value))}
                  className="satim-range w-full cursor-pointer"
                />
                <span className="text-xs font-semibold text-[var(--text-muted)] tabular-nums">
                  0.99
                </span>
              </div>

              <div className="mt-4 flex flex-wrap items-center gap-3">
                <span className="text-xs font-semibold text-[var(--text-muted)]">
                  Quick presets:
                </span>
                <LiquidGlassTabs
                  options={PRESET_TABS}
                  value={threshold.toFixed(2)}
                  onChange={(val) => handleThresholdChange(parseFloat(val))}
                  ariaLabel="Threshold presets"
                />
              </div>
            </div>

            {/* Live KPI Readouts & Visual Comparison Chart */}
            {simulation && (
              <div className="mt-5 grid grid-cols-1 gap-5 xl:grid-cols-12">
                <div ref={simCountersRef} className="space-y-4 xl:col-span-7">
                  {/* Train Validation */}
                  <div
                    data-testid="sim-train-metrics"
                    className="rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-5"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-xs font-bold uppercase tracking-wider text-[var(--text-muted)]">
                        Train Validation Performance
                      </h3>
                      {simulation.train_metrics.passes_precision_guardrail ? (
                        <span className="inline-flex items-center gap-1 rounded-full border border-[#BBF7D0] bg-[#DCFCE7] px-2.5 py-0.5 text-[11px] font-bold text-[#15803D] dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-300">
                          <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                          Precision Guardrail Pass (≥60% ep.)
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded-full border border-[#F9BEC5] bg-[#FFE2E5] px-2.5 py-0.5 text-[11px] font-bold text-[#B41827] dark:border-rose-500/30 dark:bg-rose-500/15 dark:text-rose-300">
                          <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                          Below 60% Episode Precision Guardrail
                        </span>
                      )}
                    </div>

                    <div className="mt-3.5 grid grid-cols-2 gap-3 sm:grid-cols-4">
                      <div className="rounded-2xl border border-[#BBD6FF]/60 bg-[#E0ECFF] px-3.5 py-3 dark:border-sky-500/25 dark:bg-sky-500/15">
                        <p className="text-[11px] font-semibold text-[var(--text-secondary)]">
                          Day Precision
                        </p>
                        <p
                          data-gd-count={(simulation.train_metrics.day_precision * 100).toFixed(1)}
                          data-gd-decimals="1"
                          data-gd-suffix="%"
                          className="mt-1 text-lg font-extrabold text-[var(--text-primary)] tabular-nums"
                        >
                          {formatPercent(simulation.train_metrics.day_precision, 1)}
                        </p>
                      </div>
                      <div className="rounded-2xl border border-[#FDE2B0]/70 bg-[#FFF4DE] px-3.5 py-3 dark:border-amber-500/25 dark:bg-amber-500/15">
                        <p className="text-[11px] font-semibold text-[var(--text-secondary)]">
                          Day Recall
                        </p>
                        <p
                          data-gd-count={(simulation.train_metrics.day_recall * 100).toFixed(1)}
                          data-gd-decimals="1"
                          data-gd-suffix="%"
                          className="mt-1 text-lg font-extrabold text-[var(--text-primary)] tabular-nums"
                        >
                          {formatPercent(simulation.train_metrics.day_recall, 1)}
                        </p>
                      </div>
                      <div className="rounded-2xl border border-[#BBF7D0]/70 bg-[#DCFCE7] px-3.5 py-3 dark:border-emerald-500/25 dark:bg-emerald-500/15">
                        <p className="text-[11px] font-semibold text-[var(--text-secondary)]">
                          Day F1
                        </p>
                        <p
                          data-gd-count={(simulation.train_metrics.day_f1 * 100).toFixed(1)}
                          data-gd-decimals="1"
                          data-gd-suffix="%"
                          className="mt-1 text-lg font-extrabold text-[#15803D] dark:text-emerald-300 tabular-nums"
                        >
                          {formatPercent(simulation.train_metrics.day_f1, 1)}
                        </p>
                      </div>
                      <div className="rounded-2xl border border-[#F9BEC5]/70 bg-[#FFE2E5] px-3.5 py-3 dark:border-rose-500/25 dark:bg-rose-500/15">
                        <p className="text-[11px] font-semibold text-[var(--text-secondary)]">
                          False Alarm Rate
                        </p>
                        <p
                          data-gd-count={(simulation.train_metrics.false_alarm_rate * 100).toFixed(2)}
                          data-gd-decimals="2"
                          data-gd-suffix="%"
                          className="mt-1 text-lg font-extrabold text-[var(--text-primary)] tabular-nums"
                        >
                          {formatPercent(simulation.train_metrics.false_alarm_rate, 2)}
                        </p>
                      </div>
                    </div>

                    <div className="mt-3.5 flex flex-wrap items-center gap-4 border-t border-[var(--border-hairline)] pt-3 text-xs text-[var(--text-muted)] tabular-nums">
                      <span>
                        Episode Precision:{" "}
                        <strong
                          data-gd-count={(simulation.train_metrics.episode_precision * 100).toFixed(1)}
                          data-gd-decimals="1"
                          data-gd-suffix="%"
                          className="font-bold text-[var(--text-primary)]"
                        >
                          {formatPercent(simulation.train_metrics.episode_precision, 1)}
                        </strong>
                      </span>
                      <span>
                        Episode F1:{" "}
                        <strong
                          data-gd-count={(simulation.train_metrics.episode_f1 * 100).toFixed(1)}
                          data-gd-decimals="1"
                          data-gd-suffix="%"
                          className="font-bold text-[var(--text-primary)]"
                        >
                          {formatPercent(simulation.train_metrics.episode_f1, 1)}
                        </strong>
                      </span>
                      <span>
                        Predicted / True Days:{" "}
                        <strong className="font-bold text-[var(--text-primary)]">
                          <span data-gd-count={simulation.train_metrics.n_pred_days}>
                            {simulation.train_metrics.n_pred_days}
                          </span>{" "}
                          / {simulation.train_metrics.n_true_days}
                        </strong>
                      </span>
                    </div>
                  </div>

                  {/* Test Alert Volume */}
                  <div
                    data-testid="sim-test-summary"
                    className="rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-5"
                  >
                    <h3 className="text-xs font-bold uppercase tracking-wider text-[var(--text-muted)]">
                      Test Alert Volume (Projected Operations Workload)
                    </h3>
                    <div className="mt-3.5 grid grid-cols-1 gap-3 sm:grid-cols-3">
                      <div className="rounded-2xl border border-[#F9BEC5]/60 bg-[#FFE2E5]/80 px-4 py-3 dark:border-rose-500/25 dark:bg-rose-500/15">
                        <p className="text-[11px] font-semibold text-[var(--text-secondary)]">
                          Flagged Days
                        </p>
                        <p className="mt-1 text-xl font-extrabold text-[var(--text-primary)] tabular-nums">
                          <span data-gd-count={simulation.test_summary.n_pred_days}>
                            {formatInt(simulation.test_summary.n_pred_days)}
                          </span>
                          <span className="ml-1 text-xs font-normal text-[var(--text-muted)]">
                            / {formatInt(simulation.test_summary.total_rows)}
                          </span>
                        </p>
                      </div>
                      <div className="rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-4 py-3">
                        <p className="text-[11px] font-semibold text-[var(--text-muted)]">
                          % of Test Grid
                        </p>
                        <p
                          data-gd-count={simulation.test_summary.pct_flagged.toFixed(2)}
                          data-gd-decimals="2"
                          data-gd-suffix="%"
                          className="mt-1 text-xl font-extrabold text-[var(--text-primary)] tabular-nums"
                        >
                          {simulation.test_summary.pct_flagged.toFixed(2)}%
                        </p>
                      </div>
                      <div className="rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-4 py-3">
                        <p className="text-[11px] font-semibold text-[var(--text-muted)]">
                          Episodes
                        </p>
                        <p
                          data-gd-count={simulation.test_summary.n_pred_episodes}
                          className="mt-1 text-xl font-extrabold text-[var(--text-primary)] tabular-nums"
                        >
                          {formatInt(simulation.test_summary.n_pred_episodes)}
                        </p>
                      </div>
                    </div>
                  </div>
                </div>

                {/* Precision / Recall / F1 Bar Chart */}
                <div className="flex flex-col rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-5 xl:col-span-5">
                  <div className="flex items-center justify-between">
                    <h3 className="text-xs font-bold uppercase tracking-wider text-[var(--text-muted)]">
                      Metrics at τ = {threshold.toFixed(2)}
                    </h3>
                    <span className="text-[11px] text-[var(--text-muted)]">
                      Dashed line: 60% guardrail
                    </span>
                  </div>
                  <div data-gd-chart className="mt-4 h-56 w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart
                        data={chartData}
                        margin={{ top: 12, right: 12, left: 0, bottom: 4 }}
                      >
                        <CartesianGrid strokeDasharray="3 3" stroke={gridColor} vertical={false} />
                        <XAxis
                          dataKey="metric"
                          interval={0}
                          angle={0}
                          tick={{ fontSize: 11, fill: axisColor }}
                          axisLine={false}
                          tickLine={false}
                        />
                        <YAxis
                          domain={[0, 100]}
                          tick={{ fontSize: 11, fill: axisColor }}
                          axisLine={false}
                          tickLine={false}
                          unit="%"
                          width={44}
                        />
                        <Tooltip content={<MetricTooltip />} />
                        <ReferenceLine
                          y={60}
                          stroke={isDark ? "#F59E0B" : "#FF8F0D"}
                          strokeDasharray="4 4"
                          strokeWidth={1.5}
                        />
                        <Bar
                          dataKey="pct"
                          radius={[6, 6, 0, 0]}
                          maxBarSize={38}
                          isAnimationActive={chartsAnimate}
                          animationDuration={680}
                          animationEasing="ease-out"
                        >
                          {chartData.map((entry) => (
                            <Cell key={entry.metric} fill={entry.color} />
                          ))}
                        </Bar>
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Model Benchmark & Selection Section */}
          {comparison && (
            <div data-gd-enter className="satim-card overflow-hidden">
              <div className="flex flex-col gap-3 border-b border-[var(--border-hairline)] p-6 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex items-start gap-3">
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-[#DCFCE7] text-[#15803D] dark:bg-emerald-500/15 dark:text-emerald-300">
                    <Award className="h-5 w-5" aria-hidden="true" />
                  </div>
                  <div>
                    <h2 className="text-lg font-bold tracking-tight text-[var(--text-primary)]">
                      Model Benchmark &amp; Selection
                    </h2>
                    <p className="mt-0.5 text-xs font-medium text-[var(--text-muted)]">
                      Out-of-sample train benchmark comparing the selected hybrid operational
                      detector against standalone supervised and unsupervised baselines.
                    </p>
                  </div>
                </div>

                {selectedModel && (
                  <div className="inline-flex items-center gap-2 rounded-xl border border-[#BBF7D0] bg-[#DCFCE7] px-3.5 py-1.5 text-xs font-semibold text-[#15803D] dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-300">
                    <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                    <span>
                      Selected:{" "}
                      <strong className="font-bold">
                        {formatModelName(selectedModel.model_name)}
                      </strong>{" "}
                      <span className="tabular-nums">
                        (Ep. F1 {formatPercent(selectedModel.episode_f1, 1)})
                      </span>
                    </span>
                  </div>
                )}
              </div>

              <div className="overflow-x-auto">
                <table
                  data-testid="model-comparison-table"
                  className="min-w-full divide-y divide-[var(--border-hairline)] text-left text-xs"
                >
                  <thead className="bg-[var(--bg-subtle)]/70 text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                    <tr>
                      <th scope="col" className="px-6 py-3.5">
                        Model
                      </th>
                      <th scope="col" className="px-3 py-3.5 text-right">
                        Threshold
                      </th>
                      <th scope="col" className="px-3 py-3.5 text-right">
                        Ep. Precision
                      </th>
                      <th scope="col" className="px-3 py-3.5 text-right">
                        Ep. F1
                      </th>
                      <th scope="col" className="px-3 py-3.5 text-right">
                        Day Precision
                      </th>
                      <th scope="col" className="px-3 py-3.5 text-right">
                        Day Recall
                      </th>
                      <th scope="col" className="px-3 py-3.5 text-right">
                        Day F1
                      </th>
                      <th scope="col" className="px-3 py-3.5 text-right">
                        PR-AUC
                      </th>
                      <th scope="col" className="px-3 py-3.5 text-right">
                        False Alarm
                      </th>
                      <th scope="col" className="px-6 py-3.5 text-center">
                        Guardrail (≥60%)
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-hairline)] bg-[var(--bg-surface)]">
                    {comparison.models.map((row) => (
                      <tr
                        key={row.model_name}
                        data-gd-row
                        data-testid={`model-row-${row.model_name}`}
                        className={
                          row.selected
                            ? "bg-[var(--brand-crimson-soft)]/55 font-semibold text-[var(--text-primary)]"
                            : "text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]/60"
                        }
                      >
                        <td className="whitespace-nowrap px-6 py-4">
                          <div className="flex items-center gap-2">
                            <span className="font-bold text-[var(--text-primary)]">
                              {formatModelName(row.model_name)}
                            </span>
                            {row.selected && (
                              <span className="inline-flex items-center rounded-full bg-[var(--brand-crimson)] px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-wide text-white">
                                Selected
                              </span>
                            )}
                          </div>
                          <p className="mt-0.5 font-mono text-[11px] text-[var(--text-muted)]">
                            {row.model_name}
                          </p>
                        </td>
                        <td
                          data-gd-count={row.threshold.toFixed(2)}
                          data-gd-decimals="2"
                          className="whitespace-nowrap px-3 py-4 text-right tabular-nums"
                        >
                          {row.threshold.toFixed(2)}
                        </td>
                        <td
                          data-gd-count={(row.episode_precision * 100).toFixed(1)}
                          data-gd-decimals="1"
                          data-gd-suffix="%"
                          className="whitespace-nowrap px-3 py-4 text-right font-bold text-[var(--text-primary)] tabular-nums"
                        >
                          {formatPercent(row.episode_precision, 1)}
                        </td>
                        <td
                          data-gd-count={(row.episode_f1 * 100).toFixed(1)}
                          data-gd-decimals="1"
                          data-gd-suffix="%"
                          className="whitespace-nowrap px-3 py-4 text-right font-bold text-[var(--brand-crimson)] tabular-nums"
                        >
                          {formatPercent(row.episode_f1, 1)}
                        </td>
                        <td
                          data-gd-count={(row.day_precision * 100).toFixed(1)}
                          data-gd-decimals="1"
                          data-gd-suffix="%"
                          className="whitespace-nowrap px-3 py-4 text-right tabular-nums"
                        >
                          {formatPercent(row.day_precision, 1)}
                        </td>
                        <td
                          data-gd-count={(row.day_recall * 100).toFixed(1)}
                          data-gd-decimals="1"
                          data-gd-suffix="%"
                          className="whitespace-nowrap px-3 py-4 text-right tabular-nums"
                        >
                          {formatPercent(row.day_recall, 1)}
                        </td>
                        <td
                          data-gd-count={(row.day_f1 * 100).toFixed(1)}
                          data-gd-decimals="1"
                          data-gd-suffix="%"
                          className="whitespace-nowrap px-3 py-4 text-right font-bold text-[var(--text-primary)] tabular-nums"
                        >
                          {formatPercent(row.day_f1, 1)}
                        </td>
                        <td
                          data-gd-count={row.pr_auc.toFixed(3)}
                          data-gd-decimals="3"
                          className="whitespace-nowrap px-3 py-4 text-right tabular-nums"
                        >
                          {row.pr_auc.toFixed(3)}
                        </td>
                        <td
                          data-gd-count={(row.false_alarm_rate * 100).toFixed(2)}
                          data-gd-decimals="2"
                          data-gd-suffix="%"
                          className="whitespace-nowrap px-3 py-4 text-right tabular-nums"
                        >
                          {formatPercent(row.false_alarm_rate, 2)}
                        </td>
                        <td className="whitespace-nowrap px-6 py-4 text-center">
                          {row.passes_precision_guardrail ? (
                            <span className="inline-flex items-center gap-1 rounded-full border border-[#BBF7D0] bg-[#DCFCE7] px-2.5 py-0.5 text-[11px] font-bold text-[#15803D] dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-300">
                              <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                              Pass
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 rounded-full border border-[#F9BEC5] bg-[#FFE2E5] px-2.5 py-0.5 text-[11px] font-bold text-[#B41827] dark:border-rose-500/30 dark:bg-rose-500/15 dark:text-rose-300">
                              <XCircle className="h-3 w-3" aria-hidden="true" />
                              Fail
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {selectedModel && (
                <div className="border-t border-[var(--border-hairline)] bg-[var(--bg-subtle)]/70 px-6 py-4 text-xs text-[var(--text-secondary)]">
                  <strong className="font-bold text-[var(--text-primary)]">
                    Selection rationale:
                  </strong>{" "}
                  <span className="font-mono text-[11px] font-semibold text-[var(--brand-crimson)]">
                    {selectedModel.model_name}
                  </span>{" "}
                  combines merchant-relative operational signals with ensemble scoring to satisfy
                  the ≥60% episode precision guardrail while delivering the highest episode F1 (
                  <span className="font-bold text-[var(--text-primary)] tabular-nums">
                    {formatPercent(selectedModel.episode_f1, 1)}
                  </span>
                  ), lowest false alarm rate (
                  <span className="font-bold text-[var(--text-primary)] tabular-nums">
                    {formatPercent(selectedModel.false_alarm_rate, 2)}
                  </span>
                  ), and reliable cold-start handling for newly onboarded merchants.
                </div>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}
