import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { MerchantDetailResponse, MerchantSummary } from "../api/types";
import { MerchantsView } from "./MerchantsView";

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

const MOCK_MERCHANTS: MerchantSummary[] = [
  {
    merchant_id: "MER-2729",
    category: "Groceries & Supermarkets",
    value_tier: "medium",
    health_score: 44.0,
    health_status: "at_risk",
    total_tx_30d: 410,
    total_amount_30d: 4850000,
    avg_reject_rate: 0.048,
    anomaly_days_count: 4,
    open_p1_count: 4,
    last_anomaly_date: "2026-11-05",
    last_anomaly_type: "SPIKE_DECLINED",
  },
  {
    merchant_id: "MER-6060",
    category: "Healthcare & Pharmacy",
    value_tier: "low",
    health_score: 98.5,
    health_status: "healthy",
    total_tx_30d: 84,
    total_amount_30d: 465000,
    avg_reject_rate: 0.012,
    anomaly_days_count: 0,
    open_p1_count: 0,
    last_anomaly_date: "",
    last_anomaly_type: "",
    is_new_in_test: true,
  },
];

const MOCK_DETAIL_2729: MerchantDetailResponse = {
  profile: {
    merchant_id: "MER-2729",
    category: "Groceries & Supermarkets",
    value_tier: "medium",
    first_seen: "2026-09-01",
    last_seen: "2026-11-13",
    is_new_in_test: false,
  },
  health: MOCK_MERCHANTS[0],
  daily_series: [
    {
      merchant_id: "MER-2729",
      day: "2026-11-02",
      split: "test",
      tx_count: 0,
      amount_sum: 0,
      avg_ticket: 0,
      reject_rate: 0,
      cancel_rate: 0,
      max_gap_hours: 22,
      base_tx_count: 15.5,
      base_amount_sum: 175000,
      anomaly_score: 0.96,
      pred_anomaly: 1,
      anomaly_type: "INTERRUPTION",
      severity: "critical",
      primary_signal: "s4_interruption",
      explanation_summary: "0 transactions recorded against a usual 15.5 per day.",
      recommended_action: "Check TPE terminal connectivity with acquiring bank.",
    },
    {
      merchant_id: "MER-2729",
      day: "2026-11-05",
      split: "test",
      tx_count: 12,
      amount_sum: 112000,
      avg_ticket: 14000,
      reject_rate: 0.3333,
      cancel_rate: 0,
      max_gap_hours: 6,
      base_tx_count: 14.0,
      base_amount_sum: 165000,
      anomaly_score: 0.909,
      pred_anomaly: 1,
      anomaly_type: "SPIKE_DECLINED",
      severity: "critical",
      primary_signal: "s3_reject",
      explanation_summary: "Declined rate reached 33.3% against a usual 0.0% on 12 transactions.",
      recommended_action: "Inspect acquirer and switch decline codes for this merchant.",
    },
  ],
  hourly_series: [],
  anomalies: [
    {
      merchant_id: "MER-2729",
      day: "2026-11-05",
      split: "test",
      tx_count: 12,
      amount_sum: 112000,
      avg_ticket: 14000,
      reject_rate: 0.3333,
      cancel_rate: 0,
      max_gap_hours: 6,
      base_tx_count: 14.0,
      base_amount_sum: 165000,
      anomaly_score: 0.909,
      pred_anomaly: 1,
      anomaly_type: "SPIKE_DECLINED",
      severity: "critical",
      primary_signal: "s3_reject",
      explanation_summary: "Declined rate reached 33.3% against a usual 0.0% on 12 transactions.",
      recommended_action: "Inspect acquirer and switch decline codes for this merchant.",
    },
  ],
  forecasts: [
    {
      merchant_id: "MER-2729",
      date: "2026-11-14",
      day_of_week: 5,
      is_weekend: true,
      is_holiday: false,
      expected_tx_count: 16.0,
      tx_lower: 11.5,
      tx_upper: 20.5,
      expected_amount_sum: 195000,
      amount_lower: 130000,
      amount_upper: 260000,
      forecast_source: "own_history",
    },
  ],
};

const MOCK_DETAIL_6060: MerchantDetailResponse = {
  profile: {
    merchant_id: "MER-6060",
    category: "Healthcare & Pharmacy",
    value_tier: "low",
    first_seen: "2026-11-03",
    last_seen: "2026-11-13",
    is_new_in_test: true,
  },
  health: MOCK_MERCHANTS[1],
  daily_series: [
    {
      merchant_id: "MER-6060",
      day: "2026-11-13",
      split: "test",
      tx_count: 8,
      amount_sum: 44000,
      avg_ticket: 5500,
      reject_rate: 0.0,
      cancel_rate: 0.0,
      max_gap_hours: 3,
      base_tx_count: 8.5,
      base_amount_sum: 42000,
      anomaly_score: 0.22,
      pred_anomaly: 0,
      anomaly_type: "NORMAL",
      severity: "none",
      primary_signal: "none",
    },
  ],
  hourly_series: [],
  anomalies: [],
  forecasts: [
    {
      merchant_id: "MER-6060",
      date: "2026-11-14",
      day_of_week: 5,
      is_weekend: true,
      is_holiday: false,
      expected_tx_count: 9.07,
      tx_lower: 5.74,
      tx_upper: 12.41,
      expected_amount_sum: 45619.24,
      amount_lower: 20416.6,
      amount_upper: 70821.87,
      forecast_source: "peer_blend",
    },
  ],
};

describe("MerchantsView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders merchant directory and applies status, category, and search filters", async () => {
    const requestedUrls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      requestedUrls.push(url);
      if (url.startsWith("/api/merchants")) {
        const items = url.includes("status=at_risk") ? [MOCK_MERCHANTS[0]] : MOCK_MERCHANTS;
        return Promise.resolve(
          new Response(JSON.stringify({ total: items.length, items }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });

    const { container } = render(<MerchantsView />);

    await waitFor(() => {
      expect(screen.getByText("MER-2729")).toBeInTheDocument();
    });
    expect(screen.getByText("MER-6060")).toBeInTheDocument();
    expect(screen.getByText("44.0")).toBeInTheDocument();
    expect(screen.getByText("98.5")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^At Risk$/i }));
    fireEvent.change(screen.getByLabelText(/Category filter/i), {
      target: { value: "Groceries & Supermarkets" },
    });
    fireEvent.change(screen.getByLabelText(/Search merchants/i), {
      target: { value: "MER-2729" },
    });

    await waitFor(() => {
      const lastUrl = requestedUrls[requestedUrls.length - 1] ?? "";
      expect(lastUrl).toContain("status=at_risk");
      expect(lastUrl).toContain("category=Groceries");
      expect(lastUrl).toContain("search=MER-2729");
    });

    const rendered = container.textContent ?? "";
    for (const pattern of DISALLOWED_PATTERNS) {
      expect(rendered).not.toMatch(pattern);
    }
  });

  it("drills into merchant detail, renders 7-day forecast badge, anomalies, and navigates back", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url === "/api/merchants/MER-2729") {
        return Promise.resolve(
          new Response(JSON.stringify(MOCK_DETAIL_2729), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      if (url === "/api/merchants/MER-6060") {
        return Promise.resolve(
          new Response(JSON.stringify(MOCK_DETAIL_6060), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      if (url.startsWith("/api/merchants")) {
        return Promise.resolve(
          new Response(JSON.stringify({ total: MOCK_MERCHANTS.length, items: MOCK_MERCHANTS }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });

    const { container } = render(<MerchantsView />);
    await waitFor(() => {
      expect(screen.getByText("MER-2729")).toBeInTheDocument();
    });

    // Click MER-2729 -> own_history + anomalies
    fireEvent.click(screen.getByText("MER-2729"));
    await waitFor(() => {
      expect(
        screen.getByText(/Declined rate reached 33.3% against a usual 0.0%/i)
      ).toBeInTheDocument();
    });
    expect(screen.getByText(/Own History Forecast/i)).toBeInTheDocument();
    expect(screen.getByText("4.80%")).toBeInTheDocument();

    // Back to directory
    fireEvent.click(screen.getByRole("button", { name: /Back to Merchants/i }));
    await waitFor(() => {
      expect(screen.getByText("MER-6060")).toBeInTheDocument();
    });

    // Click MER-6060 -> peer_blend cold-start badge
    fireEvent.click(screen.getByText("MER-6060"));
    await waitFor(() => {
      expect(screen.getByText(/Cold-Start Peer Blend/i)).toBeInTheDocument();
    });
    expect(screen.getByText("2026-11-14")).toBeInTheDocument();

    const rendered = container.textContent ?? "";
    for (const pattern of DISALLOWED_PATTERNS) {
      expect(rendered).not.toMatch(pattern);
    }
  });

  it("triggers window.print() when clicking Print Merchant Brief in detail view", async () => {
    const printSpy = vi.spyOn(window, "print").mockImplementation(() => {});
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url === "/api/merchants/MER-2729") {
        return Promise.resolve(
          new Response(JSON.stringify(MOCK_DETAIL_2729), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      if (url.startsWith("/api/merchants")) {
        return Promise.resolve(
          new Response(JSON.stringify({ total: MOCK_MERCHANTS.length, items: MOCK_MERCHANTS }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });

    const { container } = render(<MerchantsView initialMerchantId="MER-2729" />);

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Print Merchant Brief/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Print Merchant Brief/i }));
    expect(printSpy).toHaveBeenCalledTimes(1);

    const rendered = container.textContent ?? "";
    for (const pattern of DISALLOWED_PATTERNS) {
      expect(rendered).not.toMatch(pattern);
    }
  });
});
