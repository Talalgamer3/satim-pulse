import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "./App";

const DISALLOWED_PATTERNS: RegExp[] = [
  /\bfraud\w*\b/i,
  /\bscam\b/i,
  /\barnaque\b/i,
  /\btheft\b/i,
  /\bcriminal\w*\b/i,
  /\bsuspicious\b/i,
  /\bsuspect\b/i,
  /\bmoney[\s_-]+laundering\b/i,
  /\bblanchiment\b/i,
];

function mockApiFetch() {
  return vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    if (url.includes("/api/health")) {
      return Promise.resolve(
        new Response(
          JSON.stringify({
            status: "ok",
            merchants_count: 36,
            triage_count: 36,
            threshold: 0.82,
            wording_clean: true,
            pan_clean: true,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      );
    }
    if (url.includes("/api/overview")) {
      return Promise.resolve(
        new Response(
          JSON.stringify({
            network_kpis: {
              total_merchants: 36,
              healthy_count: 27,
              watch_count: 4,
              at_risk_count: 5,
              total_tx: 33003,
              total_amount_dzd: 425716945.22,
              avg_reject_rate: 0.030482,
              test_anomaly_days: 20,
              open_p1_incidents: 18,
            },
            daily_network_series: [],
            category_breakdown: [],
            anomaly_type_breakdown: [],
            triage_counts: { P1: 32, P2: 4, P3: 0, total: 36 },
            threshold: 0.82,
            test_window: ["2026-10-25", "2026-11-13"],
            forecast_window: ["2026-11-14", "2026-11-20"],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      );
    }
    if (url.includes("/api/triage")) {
      return Promise.resolve(
        new Response(
          JSON.stringify({ total: 0, counts: { P1: 0, P2: 0, P3: 0 }, items: [] }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      );
    }
    if (url.includes("/api/merchants")) {
      return Promise.resolve(
        new Response(JSON.stringify({ total: 0, items: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      );
    }
    if (url.includes("/api/model-comparison")) {
      return Promise.resolve(
        new Response(
          JSON.stringify({
            selected_model: "hybrid_engine",
            threshold: 0.82,
            models: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      );
    }
    if (url.includes("/api/simulator/threshold")) {
      return Promise.resolve(
        new Response(
          JSON.stringify({
            threshold: 0.82,
            train_metrics: {
              day_precision: 0.72,
              day_recall: 0.56,
              day_f1: 0.63,
              false_alarm_rate: 0.004,
              n_pred_days: 34,
              n_true_days: 44,
              episode_precision: 0.85,
              episode_recall: 0.71,
              episode_f1: 0.77,
              n_pred_episodes: 11,
              n_true_episodes: 14,
              passes_precision_guardrail: true,
            },
            test_summary: {
              total_rows: 711,
              n_pred_days: 20,
              pct_flagged: 2.81,
              n_pred_episodes: 9,
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      );
    }
    if (url.includes("/api/playbooks")) {
      return Promise.resolve(
        new Response(JSON.stringify({ total: 0, items: {} }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      );
    }
    if (url.includes("/api/audit-log")) {
      return Promise.resolve(
        new Response(JSON.stringify({ total: 0, items: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      );
    }
    return Promise.resolve(new Response("{}", { status: 404 }));
  });
}

describe("SATIM Pulse App Shell", () => {
  beforeEach(() => {
    mockApiFetch();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders SATIM Pulse sidebar, all 5 navigation tabs, and switches tabs cleanly", async () => {
    render(<App />);

    expect(screen.getByText("SATIM Pulse")).toBeInTheDocument();
    expect(screen.getByText("Merchant Operations Monitor")).toBeInTheDocument();

    const nav = within(screen.getByRole("navigation", { name: /Primary navigation/i }));
    const tabLabels = [
      "Overview",
      "Triage Queue",
      "Merchants",
      "Simulator & Models",
      "Playbooks & Audit",
    ];
    for (const label of tabLabels) {
      expect(nav.getByRole("button", { name: new RegExp(label, "i") })).toBeInTheDocument();
    }

    expect(await screen.findByTestId("tab-panel-overview")).toBeInTheDocument();

    fireEvent.click(nav.getByRole("button", { name: /Triage Queue/i }));
    expect(screen.getByTestId("tab-panel-triage")).toBeInTheDocument();

    fireEvent.click(nav.getByRole("button", { name: /Merchants/i }));
    expect(screen.getByTestId("tab-panel-merchants")).toBeInTheDocument();

    fireEvent.click(nav.getByRole("button", { name: /Simulator & Models/i }));
    expect(screen.getByTestId("tab-panel-simulator")).toBeInTheDocument();

    fireEvent.click(nav.getByRole("button", { name: /Playbooks & Audit/i }));
    expect(screen.getByTestId("tab-panel-playbooks")).toBeInTheDocument();
  });

  it("displays live health status badge and P1 badge when /api/health resolves", async () => {
    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId("health-status-pill")).toHaveTextContent(
        "Online · 36 Merchants · Clean"
      );
    });
    expect(screen.getByText("P1 18")).toBeInTheDocument();
    expect(screen.getByText(/2026-10-25 → 2026-11-13/)).toBeInTheDocument();
  });

  it("contains zero disallowed non-operational wording across all tabs", async () => {
    const { container } = render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId("health-status-pill")).toHaveTextContent("Online");
    });

    const nav = within(screen.getByRole("navigation", { name: /Primary navigation/i }));
    const buttons = [
      /Overview/i,
      /Triage Queue/i,
      /Merchants/i,
      /Simulator & Models/i,
      /Playbooks & Audit/i,
    ];
    for (const btn of buttons) {
      fireEvent.click(nav.getByRole("button", { name: btn }));
      const text = container.textContent ?? "";
      for (const pattern of DISALLOWED_PATTERNS) {
        expect(text).not.toMatch(pattern);
      }
    }
  });
});
