import type { ReactNode } from "react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  BookOpenCheck,
  Download,
  FileText,
  LayoutDashboard,
  Moon,
  SlidersHorizontal,
  Sparkles,
  Store,
  Sun,
} from "lucide-react";
import gsap from "gsap";

import { downloadCsv, getTriageExportUrl, getYpredExportUrl } from "../api/client";
import type { HealthResponse } from "../api/types";
import { useTheme } from "../context/ThemeContext";
import { shouldSkipMotion } from "../hooks/useGlassyMotion";
import { AskSatimMark, SatimPulseMark } from "./BrandMarks";
import { SoftBlurIn } from "./ui/SoftBlurIn";

export type NavTab = "overview" | "triage" | "merchants" | "simulator" | "playbooks";

export interface NavItemConfig {
  id: NavTab;
  label: string;
  description: string;
  askPrompt: string;
  icon: typeof LayoutDashboard;
}

export const NAV_ITEMS: NavItemConfig[] = [
  {
    id: "overview",
    label: "Overview",
    description: "Network KPIs, daily activity, and category health",
    askPrompt: "Ask SATIM · Which merchants are at risk?",
    icon: LayoutDashboard,
  },
  {
    id: "triage",
    label: "Triage Queue",
    description: "Prioritized operational incidents and operator actions",
    askPrompt: "Ask SATIM · Summarize open P1 incidents",
    icon: AlertTriangle,
  },
  {
    id: "merchants",
    label: "Merchants",
    description: "Merchant directory, drill-down diagnostics, and 7-day forecasts",
    askPrompt: "Ask SATIM · What is the forecast for MER-6060?",
    icon: Store,
  },
  {
    id: "simulator",
    label: "Simulator & Models",
    description: "Threshold tradeoff simulator and 3-way detector benchmark",
    askPrompt: "Ask SATIM · Why was hybrid_engine selected?",
    icon: SlidersHorizontal,
  },
  {
    id: "playbooks",
    label: "Playbooks & Audit",
    description: "SATIM response procedures and immutable operator audit log",
    askPrompt: "Ask SATIM · Show service interruption playbook",
    icon: BookOpenCheck,
  },
];

interface LayoutProps {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  onOpenBrief?: () => void;
  onOpenAsk?: () => void;
  health: HealthResponse | null;
  healthError: boolean;
  p1Count: number | null;
  testWindowLabel: string;
  children: ReactNode;
}

const useIsomorphicLayoutEffect = typeof window !== "undefined" ? useLayoutEffect : useEffect;

export function Layout({
  activeTab,
  onSelectTab,
  onOpenBrief,
  onOpenAsk,
  health,
  healthError,
  p1Count,
  testWindowLabel,
  children,
}: LayoutProps) {
  const { isDark, toggleTheme } = useTheme();
  const dockListRef = useRef<HTMLDivElement | null>(null);
  const dockBtnRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const stageContentRef = useRef<HTMLDivElement | null>(null);
  const isTransitioningRef = useRef(false);

  const [dockPill, setDockPill] = useState<{
    left: number;
    top: number;
    width: number;
    height: number;
    measured: boolean;
  }>({
    left: 0,
    top: 0,
    width: 44,
    height: 44,
    measured: false,
  });

  const activeConfig = NAV_ITEMS.find((item) => item.id === activeTab) ?? NAV_ITEMS[0];

  // ResizeObserver gliding indicator on the floating liquid-glass dock
  useIsomorphicLayoutEffect(() => {
    const updateDockIndicator = () => {
      const el = dockBtnRefs.current[activeTab];
      if (!el) return;
      const width = el.offsetWidth;
      const height = el.offsetHeight;
      const left = el.offsetLeft;
      const top = el.offsetTop;
      if (width > 0 && height > 0) {
        setDockPill({ left, top, width, height, measured: true });
      } else {
        setDockPill((prev) => ({ ...prev, measured: false }));
      }
    };

    updateDockIndicator();
    let observer: ResizeObserver | undefined;
    if (typeof ResizeObserver !== "undefined" && dockListRef.current) {
      observer = new ResizeObserver(updateDockIndicator);
      observer.observe(dockListRef.current);
    }
    window.addEventListener("resize", updateDockIndicator);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", updateDockIndicator);
    };
  }, [activeTab, p1Count]);

  // GSAP Blur-In entrance whenever activeTab updates
  useEffect(() => {
    const el = stageContentRef.current;
    if (!el || shouldSkipMotion()) return;

    gsap.killTweensOf(el);
    gsap.fromTo(
      el,
      { opacity: 0.55, filter: "blur(5px)" },
      {
        opacity: 1,
        filter: "blur(0px)",
        duration: 0.32,
        ease: "power3.out",
        clearProps: "filter,opacity",
      }
    );
  }, [activeTab]);

  // GSAP Blur-Out -> Switch Tab transition (instant synchronous switch in jsdom / reduced motion)
  const handleSelectTab = (nextTab: NavTab) => {
    if (nextTab === activeTab) return;
    const el = stageContentRef.current;
    if (!el || shouldSkipMotion() || isTransitioningRef.current) {
      onSelectTab(nextTab);
      return;
    }

    isTransitioningRef.current = true;
    gsap.killTweensOf(el);
    gsap.to(el, {
      opacity: 0,
      filter: "blur(8px)",
      duration: 0.14,
      ease: "power2.in",
      onComplete: () => {
        isTransitioningRef.current = false;
        onSelectTab(nextTab);
      },
    });
  };

  const statusText = health
    ? `Online · ${health.merchants_count} Merchants · ${
        health.wording_clean && health.pan_clean ? "Clean" : "Check"
      }`
    : healthError
      ? "Offline · API unreachable"
      : "Connecting to API…";

  const statusDotClass = health
    ? "bg-emerald-500"
    : healthError
      ? "bg-[#D11A2A] dark:bg-[#EF3B4A]"
      : "bg-amber-400";

  return (
    <div className="gd-ambient-bg min-h-screen text-[var(--text-primary)]">
      {/* Floating White Glass Pill Top Bar (.gd-top) */}
      <header className="app-top-header sticky top-0 z-30 pt-3 print:hidden">
        <div className="mx-auto max-w-[1480px] px-3 sm:px-5 lg:px-6">
          <div className="gd-top flex min-h-[60px] flex-wrap items-center justify-between gap-2 px-3 py-2 sm:px-4 xl:flex-nowrap">
            {/* Left: Transparent SATIM Pulse Brand */}
            <div className="flex min-w-0 shrink-0 items-center gap-2.5">
              <SatimPulseMark className="h-9 w-9" />
              <div className="min-w-0 leading-tight">
                <p className="truncate text-[15px] font-extrabold tracking-tight text-[var(--text-primary)]">
                  SATIM Pulse
                </p>
                <p className="hidden truncate text-[10.5px] font-medium text-[var(--text-muted)] sm:block">
                  Merchant Operations Monitor
                </p>
              </div>
            </div>

            {/* Center: Interactive Ask SATIM Glass Pill (.gd-ask) */}
            {onOpenAsk ? (
              <button
                type="button"
                onClick={onOpenAsk}
                aria-label="Ask SATIM"
                className="gd-ask order-3 mx-auto h-9 w-full justify-center px-3 text-xs font-semibold text-[var(--text-primary)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D11A2A]/45 md:order-2 md:w-auto md:max-w-md md:justify-start"
              >
                <AskSatimMark className="h-6 w-6" />
                <span
                  key={activeTab}
                  className="gd-prompt-in truncate text-[12px] font-semibold text-[var(--text-primary)]"
                >
                  {activeConfig.askPrompt}
                </span>
                <Sparkles
                  className="ml-0.5 h-3.5 w-3.5 shrink-0 text-[var(--brand-crimson)]"
                  aria-hidden="true"
                />
              </button>
            ) : null}

            {/* Right: Compact Single-Row Glass Controls */}
            <div className="order-2 flex shrink-0 items-center gap-1.5 md:order-3">
              <span
                title={`Test window: ${testWindowLabel}`}
                className="hidden h-8 items-center whitespace-nowrap rounded-full border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-2.5 text-[11px] font-semibold text-[var(--text-secondary)] tabular-nums sm:inline-flex"
              >
                {testWindowLabel}
              </span>

              {/* Light / Dark Mode Circular Glass Button */}
              <button
                type="button"
                onClick={toggleTheme}
                aria-label={isDark ? "Switch to light mode" : "Switch to dark mode"}
                title={isDark ? "Switch to light mode" : "Switch to dark mode"}
                data-testid="theme-toggle-btn"
                className="satim-btn-ghost h-8 w-8 rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D11A2A]/40"
              >
                {isDark ? (
                  <Sun className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                ) : (
                  <Moon className="h-3.5 w-3.5 text-[#151D48]" aria-hidden="true" />
                )}
              </button>

              {onOpenBrief ? (
                <button
                  type="button"
                  onClick={onOpenBrief}
                  aria-label="Executive Brief"
                  title="Executive Brief"
                  className="satim-btn-ghost h-8 gap-1.5 whitespace-nowrap rounded-full px-2.5 text-xs font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D11A2A]/40"
                >
                  <FileText
                    className="h-3.5 w-3.5 text-[var(--brand-crimson)]"
                    aria-hidden="true"
                  />
                  <span className="hidden sm:inline">Brief</span>
                </button>
              ) : null}

              <button
                type="button"
                onClick={() => void downloadCsv(getTriageExportUrl(), "satim_triage_queue.csv")}
                aria-label="Export Triage CSV"
                title="Export Triage CSV"
                className="satim-btn-ghost h-8 gap-1.5 whitespace-nowrap rounded-full px-2.5 text-xs font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D11A2A]/40"
              >
                <Download className="h-3.5 w-3.5 text-[var(--text-muted)]" aria-hidden="true" />
                <span className="hidden lg:inline">Triage CSV</span>
              </button>

              <button
                type="button"
                onClick={() => void downloadCsv(getYpredExportUrl(), "y_pred_anomalies.csv")}
                aria-label="Export y_pred CSV"
                title="Export y_pred CSV"
                className="satim-btn-ghost h-8 gap-1.5 whitespace-nowrap rounded-full px-2.5 text-xs font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D11A2A]/40"
              >
                <Download className="h-3.5 w-3.5 text-[var(--text-muted)]" aria-hidden="true" />
                <span className="hidden xl:inline">y_pred CSV</span>
              </button>
            </div>
          </div>
        </div>
      </header>

      {/* Floating Liquid-Glass Navigation Dock (.gd-dock): Left vertical on desktop, bottom horizontal on mobile */}
      <nav
        aria-label="Primary navigation"
        className="gd-dock fixed bottom-3 left-1/2 z-40 -translate-x-1/2 px-2 py-1.5 print:hidden lg:bottom-auto lg:left-4 lg:top-1/2 lg:translate-x-0 lg:-translate-y-1/2 lg:px-1.5 lg:py-2"
      >
        <div
          ref={dockListRef}
          className="relative flex flex-row items-center gap-1 lg:flex-col lg:gap-1.5"
        >
          {dockPill.measured ? (
            <span
              aria-hidden="true"
              className="gd-dock-indicator pointer-events-none absolute left-0 top-0 rounded-full"
              style={{
                width: `${dockPill.width}px`,
                height: `${dockPill.height}px`,
                transform: `translate3d(${dockPill.left}px, ${dockPill.top}px, 0)`,
              }}
            />
          ) : null}

          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive = item.id === activeTab;
            return (
              <button
                key={item.id}
                ref={(el) => {
                  dockBtnRefs.current[item.id] = el;
                }}
                type="button"
                onClick={() => handleSelectTab(item.id)}
                aria-current={isActive ? "page" : undefined}
                aria-label={item.label}
                className={`gd-glass-btn group relative z-10 flex h-11 w-11 items-center justify-center rounded-full transition-colors duration-200 active:scale-[0.95] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#D11A2A]/45 ${
                  isActive
                    ? dockPill.measured
                      ? "text-white"
                      : "gd-dock-indicator text-white"
                    : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                }`}
              >
                <Icon
                  className={`h-[19px] w-[19px] transition-colors duration-200 ${
                    isActive ? "text-white" : "text-[var(--text-muted)] group-hover:text-[var(--text-primary)]"
                  }`}
                  strokeWidth={1.85}
                  aria-hidden="true"
                />
                <span className="sr-only">{item.label}</span>

                {/* Priority P1 Live Counter Pill on Triage Dock Item */}
                {item.id === "triage" && p1Count !== null && p1Count > 0 ? (
                  <span
                    className={`pointer-events-none absolute -right-1.5 -top-1 rounded-full px-1.5 py-0.5 text-[9px] font-extrabold leading-none tabular-nums shadow-sm ${
                      isActive
                        ? "bg-white text-[#D11A2A]"
                        : "bg-[#D11A2A] text-white dark:bg-[#EF3B4A]"
                    }`}
                    aria-label={`${p1Count} priority P1 incidents`}
                  >
                    P1 {p1Count}
                  </span>
                ) : null}

                {/* Desktop Hover White-Glass Tooltip */}
                <span
                  aria-hidden="true"
                  className="pointer-events-none absolute left-full ml-3 hidden whitespace-nowrap rounded-full border border-[var(--gd-stage-border)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-semibold text-[var(--text-primary)] opacity-0 shadow-lg backdrop-blur-xl transition-all duration-200 group-hover:translate-x-0.5 group-hover:opacity-100 lg:inline-flex"
                >
                  {item.label}
                </span>
              </button>
            );
          })}
        </div>
      </nav>

      {/* Main Spatial Frosted White Glass Stage (.gd-stage) */}
      <main className="app-main-workspace mx-auto w-full max-w-[1480px] px-3 pb-24 pt-4 sm:px-5 lg:pb-8 lg:pl-24 lg:pr-6 print:p-0">
        <div className="gd-stage p-4 sm:p-6 lg:p-7">
          {/* Active Workspace Heading + Live Health Telemetry Pill */}
          <div className="mb-5 flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border-hairline)] pb-4 print:hidden">
            <div className="min-w-0">
              <h1 className="truncate text-xl font-extrabold tracking-tight text-[var(--text-primary)] sm:text-2xl">
                <SoftBlurIn key={activeTab}>{activeConfig.label}</SoftBlurIn>
              </h1>
              <p
                key={`${activeTab}-desc`}
                className="gd-text-blur-in mt-0.5 truncate text-xs font-medium text-[var(--text-muted)]"
              >
                {activeConfig.description}
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div
                className="inline-flex items-center gap-2 rounded-full border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3 py-1.5 text-[11px] font-semibold text-[var(--text-secondary)]"
                data-testid="health-status-pill"
              >
                <span
                  className={`h-2 w-2 shrink-0 rounded-full ${statusDotClass}`}
                  aria-hidden="true"
                />
                <span className="truncate tabular-nums">{statusText}</span>
              </div>
              {onOpenAsk ? (
                <button
                  type="button"
                  onClick={onOpenAsk}
                  className="satim-btn-primary h-8 gap-1.5 whitespace-nowrap rounded-full px-3.5 text-xs font-semibold"
                >
                  <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Ask SATIM</span>
                </button>
              ) : null}
            </div>
          </div>

          {/* Animated View Content */}
          <div ref={stageContentRef}>{children}</div>
        </div>
      </main>
    </div>
  );
}
