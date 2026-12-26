import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { OverviewResponse } from "../api/types";
import { OverviewView } from "./OverviewView";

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

const MOCK_OVERVIEW: OverviewResponse = {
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
  daily_network_series: [
    {
      date: "2026-11-01",
      tx_count: 310,
      amount_sum: 3500000,
      reject_rate: 0.025,
      anomaly_count: 0,
    },
    {
      date: "2026-11-05",
      tx_count: 485,
      amount_sum: 6100000,
      reject_rate: 0.142,
      anomaly_count: 3,
    },
  ],
  category_breakdown: [
    {
      category: "Electronics & Tech",
      merchant_count: 7,
      total_tx: 6400,
      total_amount_dzd: 145000000,
      anomaly_days: 6,
      avg_health_score: 79.4,
    },
    {
      category: "Food & Dining",
      merchant_count: 8,
      total_tx: 7200,
      total_amount_dzd: 62000000,
      anomaly_days: 9,
      avg_health_score: 74.2,
    },
  ],
  anomaly_type_breakdown: [
    { anomaly_type: "INTERRUPTION", count: 16, share: 0.4444 },
    { anomaly_type: "SPIKE_DECLINED", count: 10, share: 0.2778 },
    { anomaly_type: "ATYPICAL_SURGE", count: 4, share: 0.1111 },
  ],
  triage_counts: { P1: 32, P2: 4, P3: 0, total: 36 },
  threshold: 0.82,
  test_window: ["2026-10-25", "2026-11-13"],
  forecast_window: ["2026-11-14", "2026-11-20"],
};

describe("OverviewView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders KPI metrics, category breakdown, anomaly types, and P1 shortcut", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify(MOCK_OVERVIEW), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );
    const onOpenTriage = vi.fn();

    const { container } = render(<OverviewView onOpenTriage={onOpenTriage} />);

    await waitFor(() => {
      expect(screen.getByText("33,003")).toBeInTheDocument();
    });

    expect(screen.getByText("36")).toBeInTheDocument();
    expect(screen.getByText("27 Healthy")).toBeInTheDocument();
    expect(screen.getByText("4 Watch")).toBeInTheDocument();
    expect(screen.getByText("5 At-Risk")).toBeInTheDocument();
    expect(screen.getByText("425,716,945 DZD")).toBeInTheDocument();
    expect(screen.getByText("18")).toBeInTheDocument();
    expect(screen.getByText("20")).toBeInTheDocument();
    expect(screen.getByText(/3\.05%/)).toBeInTheDocument();

    expect(screen.getByText("Electronics & Tech")).toBeInTheDocument();
    expect(screen.getByText("Food & Dining")).toBeInTheDocument();
    expect(screen.getByText("INTERRUPTION")).toBeInTheDocument();
    expect(screen.getByText("SPIKE_DECLINED")).toBeInTheDocument();
    expect(screen.getByText("ATYPICAL_SURGE")).toBeInTheDocument();
    expect(screen.getByTestId("holiday-normalization-badge")).toHaveTextContent(
      /Nov 1 · Holiday \(0 False Alarms\)/i
    );
    expect(screen.getByTestId("holiday-normalization-badge")).toHaveTextContent(
      /Algerian public holiday/i
    );

    fireEvent.click(screen.getByRole("button", { name: /Open P1 Incidents/i }));
    expect(onOpenTriage).toHaveBeenCalledTimes(1);

    const renderedText = container.textContent ?? "";
    for (const pattern of DISALLOWED_PATTERNS) {
      expect(renderedText).not.toMatch(pattern);
    }
  });

  it("renders retry button on failure and recovers on retry", async () => {
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ title: "Error", status: 503, detail: "Service unavailable" }), {
          status: 503,
          headers: { "Content-Type": "application/problem+json" },
        })
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify(MOCK_OVERVIEW), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      );

    render(<OverviewView onOpenTriage={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/Service unavailable/i);
    });

    fireEvent.click(screen.getByRole("button", { name: /Retry/i }));

    await waitFor(() => {
      expect(screen.getByText("33,003")).toBeInTheDocument();
    });
    expect(fetchSpy).toHaveBeenCalledTimes(2);
  });
});
