import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import * as apiClient from "../api/client";
import type {
  MerchantListResponse,
  ModelComparisonResponse,
  OverviewResponse,
  TriageQueueResponse,
} from "../api/types";
import { ExecutiveBriefModal } from "./ExecutiveBriefModal";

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
  daily_network_series: [],
  category_breakdown: [],
  anomaly_type_breakdown: [
    { anomaly_type: "SPIKE_DECLINED", count: 8, share: 0.4 },
    { anomaly_type: "INTERRUPTION", count: 6, share: 0.3 },
  ],
  triage_counts: { P1: 32, P2: 4, P3: 0, total: 36 },
  threshold: 0.82,
  test_window: ["2026-10-25", "2026-11-13"],
  forecast_window: ["2026-11-14", "2026-11-20"],
};

const MOCK_AT_RISK_MERCHANTS: MerchantListResponse = {
  total: 2,
  items: [
    {
      merchant_id: "MER-3964",
      category: "Groceries & Supermarkets",
      value_tier: "high",
      health_score: 41.5,
      health_status: "at_risk",
      total_tx_30d: 420,
      total_amount_30d: 6850000,
      avg_reject_rate: 0.082,
      anomaly_days_count: 5,
      open_p1_count: 3,
      last_anomaly_date: "2026-11-12",
      last_anomaly_type: "INTERRUPTION",
    },
    {
      merchant_id: "MER-2729",
      category: "Retail & Apparel",
      value_tier: "medium",
      health_score: 52.0,
      health_status: "at_risk",
      total_tx_30d: 310,
      total_amount_30d: 3920000,
      avg_reject_rate: 0.064,
      anomaly_days_count: 4,
      open_p1_count: 2,
      last_anomaly_date: "2026-11-05",
      last_anomaly_type: "SPIKE_DECLINED",
    },
  ],
};

const MOCK_P1_TRIAGE: TriageQueueResponse = {
  total: 1,
  counts: { P1: 1, P2: 0, P3: 0 },
  items: [
    {
      triage_id: "TRG-MER-2729-2026-11-05",
      priority_score: 92.0,
      priority_band: "P1",
      sla_hours: 2,
      status: "open",
      assignee: null,
      note: null,
      updated_at: null,
      episode_id: "EP-MER-2729-2026-11-02",
      episode_length: 4,
      merchant_id: "MER-2729",
      date: "2026-11-05",
      split: "test",
      category: "Retail & Apparel",
      value_tier: "medium",
      anomaly_type: "SPIKE_DECLINED",
      severity: "critical",
      anomaly_score: 0.909,
      primary_signal: "s3_reject",
      playbook_title: "Decline rate spike",
      explanation_summary:
        "Declined rate reached 33.3% against a usual 0.0% on 12 transactions.",
      recommended_action: "Inspect acquirer and switch decline codes for this merchant.",
      top_drivers_json: "[]",
    },
  ],
};

const MOCK_MODEL_COMPARISON: ModelComparisonResponse = {
  selected_model: "hybrid_engine",
  threshold: 0.82,
  models: [
    {
      model_name: "hybrid_engine",
      selected: true,
      threshold: 0.82,
      episode_precision: 0.857143,
      episode_recall: 0.714286,
      episode_f1: 0.779221,
      day_precision: 0.727273,
      day_recall: 0.568182,
      day_f1: 0.637993,
      pr_auc: 0.634112,
      false_alarm_rate: 0.004125,
      mean_detection_delay_days: 0.4,
      n_true_days: 44,
      n_pred_days: 34,
      n_true_episodes: 14,
      n_pred_episodes: 11,
      passes_precision_guardrail: true,
    },
  ],
};

function stubBriefApis() {
  const overviewSpy = vi.spyOn(apiClient, "fetchOverview").mockResolvedValue(MOCK_OVERVIEW);
  const merchantsSpy = vi
    .spyOn(apiClient, "fetchMerchants")
    .mockResolvedValue(MOCK_AT_RISK_MERCHANTS);
  const triageSpy = vi.spyOn(apiClient, "fetchTriageQueue").mockResolvedValue(MOCK_P1_TRIAGE);
  const modelsSpy = vi
    .spyOn(apiClient, "fetchModelComparison")
    .mockResolvedValue(MOCK_MODEL_COMPARISON);
  return { overviewSpy, merchantsSpy, triageSpy, modelsSpy };
}

describe("ExecutiveBriefModal", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("fetches live brief datasets, renders KPIs, at-risk merchants, P1 incidents, model benchmark, and clean copy", async () => {
    const { overviewSpy, merchantsSpy, triageSpy, modelsSpy } = stubBriefApis();
    const onClose = vi.fn();

    const { container } = render(<ExecutiveBriefModal isOpen onClose={onClose} />);

    await waitFor(() => {
      expect(screen.getByTestId("executive-brief-content")).toBeInTheDocument();
    });

    expect(overviewSpy).toHaveBeenCalledTimes(1);
    expect(merchantsSpy).toHaveBeenCalledWith({ status: "at_risk" });
    expect(triageSpy).toHaveBeenCalledWith({ split: "test", priority_band: "P1" });
    expect(modelsSpy).toHaveBeenCalledTimes(1);

    const dialog = screen.getByRole("dialog", { name: /SATIM Pulse — Executive Operations Brief/i });
    expect(dialog).toHaveTextContent("SATIM Pulse — Executive Operations Brief");
    expect(dialog).toHaveTextContent("36");
    expect(dialog).toHaveTextContent("33,003");
    expect(dialog).toHaveTextContent("18");
    expect(dialog).toHaveTextContent("MER-3964");
    expect(dialog).toHaveTextContent("MER-2729");
    expect(dialog).toHaveTextContent("TRG-MER-2729-2026-11-05");
    expect(dialog).toHaveTextContent("hybrid_engine");
    expect(dialog).toHaveTextContent("τ = 0.82");
    expect(dialog).toHaveTextContent("Zero PAN Exposure · Operational Wording Verified");

    const text = container.textContent ?? "";
    for (const pattern of DISALLOWED_PATTERNS) {
      expect(text).not.toMatch(pattern);
    }
  });

  it("invokes window.print() when clicking Print / Save PDF and closes via Close button or Escape", async () => {
    stubBriefApis();
    const printSpy = vi.spyOn(window, "print").mockImplementation(() => {});
    const onClose = vi.fn();

    render(<ExecutiveBriefModal isOpen onClose={onClose} />);

    await waitFor(() => {
      expect(screen.getByTestId("executive-brief-content")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Print \/ Save PDF/i }));
    expect(printSpy).toHaveBeenCalledTimes(1);

    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: /Close brief/i }));
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});
