import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import * as apiClient from "../api/client";
import type {
  ModelComparisonResponse,
  ThresholdSimulationResponse,
} from "../api/types";
import { SimulatorView } from "./SimulatorView";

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
    {
      model_name: "lightgbm",
      selected: false,
      threshold: 0.65,
      episode_precision: 0.583333,
      episode_recall: 0.5,
      episode_f1: 0.538462,
      day_precision: 0.512821,
      day_recall: 0.454545,
      day_f1: 0.481928,
      pr_auc: 0.5184,
      false_alarm_rate: 0.00894,
      mean_detection_delay_days: 0.8,
      n_true_days: 44,
      n_pred_days: 39,
      n_true_episodes: 14,
      n_pred_episodes: 12,
      passes_precision_guardrail: false,
    },
    {
      model_name: "isolation_forest",
      selected: false,
      threshold: 0.55,
      episode_precision: 0.411765,
      episode_recall: 0.5,
      episode_f1: 0.451613,
      day_precision: 0.355556,
      day_recall: 0.363636,
      day_f1: 0.359551,
      pr_auc: 0.3912,
      false_alarm_rate: 0.0146,
      mean_detection_delay_days: 1.1,
      n_true_days: 44,
      n_pred_days: 45,
      n_true_episodes: 14,
      n_pred_episodes: 17,
      passes_precision_guardrail: false,
    },
  ],
};

const SIM_BY_THRESHOLD: Record<string, ThresholdSimulationResponse> = {
  "0.82": {
    threshold: 0.82,
    train_metrics: {
      day_precision: 0.727273,
      day_recall: 0.568182,
      day_f1: 0.637993,
      false_alarm_rate: 0.004125,
      n_pred_days: 34,
      n_true_days: 44,
      episode_precision: 0.857143,
      episode_recall: 0.714286,
      episode_f1: 0.779221,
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
  },
  "0.70": {
    threshold: 0.7,
    train_metrics: {
      day_precision: 0.541667,
      day_recall: 0.795455,
      day_f1: 0.644444,
      false_alarm_rate: 0.0112,
      n_pred_days: 65,
      n_true_days: 44,
      episode_precision: 0.619048,
      episode_recall: 0.928571,
      episode_f1: 0.742857,
      n_pred_episodes: 21,
      n_true_episodes: 14,
      passes_precision_guardrail: true,
    },
    test_summary: {
      total_rows: 711,
      n_pred_days: 42,
      pct_flagged: 5.91,
      n_pred_episodes: 17,
    },
  },
  "0.90": {
    threshold: 0.9,
    train_metrics: {
      day_precision: 0.909091,
      day_recall: 0.454545,
      day_f1: 0.606061,
      false_alarm_rate: 0.00105,
      n_pred_days: 22,
      n_true_days: 44,
      episode_precision: 0.916667,
      episode_recall: 0.571429,
      episode_f1: 0.704225,
      n_pred_episodes: 8,
      n_true_episodes: 14,
      passes_precision_guardrail: true,
    },
    test_summary: {
      total_rows: 711,
      n_pred_days: 11,
      pct_flagged: 1.55,
      n_pred_episodes: 5,
    },
  },
};

describe("SimulatorView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("loads model comparison and default 0.82 simulation on mount with read-only notice and clean copy", async () => {
    const compSpy = vi
      .spyOn(apiClient, "fetchModelComparison")
      .mockResolvedValue(MOCK_MODEL_COMPARISON);
    const simSpy = vi
      .spyOn(apiClient, "fetchThresholdSimulation")
      .mockImplementation(async (tau) => SIM_BY_THRESHOLD[tau.toFixed(2)] ?? SIM_BY_THRESHOLD["0.82"]);

    const { container } = render(<SimulatorView />);

    await waitFor(() => {
      expect(screen.getByTestId("model-comparison-table")).toBeInTheDocument();
    });

    expect(compSpy).toHaveBeenCalledTimes(1);
    expect(simSpy).toHaveBeenCalledWith(0.82);

    // Read-only notice ensuring submission lock clarity
    expect(screen.getByTestId("readonly-simulation-notice")).toHaveTextContent(
      /Read-only simulation/i
    );
    expect(screen.getByTestId("readonly-simulation-notice")).toHaveTextContent(
      /outputs\/y_pred_anomalies\.csv/i
    );

    // Selected hybrid_engine row and competing baselines rendered with tabular-nums metrics
    const table = screen.getByTestId("model-comparison-table");
    const hybridRow = within(table).getByTestId("model-row-hybrid_engine");
    expect(hybridRow).toHaveTextContent("Selected");
    expect(hybridRow).toHaveTextContent("72.7%"); // day_precision
    expect(hybridRow).toHaveTextContent("56.8%"); // day_recall
    expect(hybridRow).toHaveTextContent("63.8%"); // day_f1
    expect(hybridRow).toHaveTextContent("85.7%"); // episode_precision
    expect(hybridRow).toHaveTextContent("77.9%"); // episode_f1
    expect(hybridRow).toHaveTextContent("0.634"); // pr_auc
    expect(hybridRow).toHaveTextContent("0.41%"); // false_alarm_rate
    expect(hybridRow).toHaveTextContent(/Pass/i);

    expect(within(table).getByTestId("model-row-lightgbm")).toBeInTheDocument();
    expect(within(table).getByTestId("model-row-isolation_forest")).toBeInTheDocument();

    // Initial test summary readouts for τ = 0.82
    const testCard = screen.getByTestId("sim-test-summary");
    expect(testCard).toHaveTextContent("20");
    expect(testCard).toHaveTextContent("2.81%");
    expect(testCard).toHaveTextContent("9");

    // Zero disallowed non-operational wording
    const text = container.textContent ?? "";
    for (const pattern of DISALLOWED_PATTERNS) {
      expect(text).not.toMatch(pattern);
    }
  });

  it("updates simulated train metrics and test alert volume via preset chips and threshold slider", async () => {
    vi.spyOn(apiClient, "fetchModelComparison").mockResolvedValue(MOCK_MODEL_COMPARISON);
    const simSpy = vi
      .spyOn(apiClient, "fetchThresholdSimulation")
      .mockImplementation(async (tau) => SIM_BY_THRESHOLD[tau.toFixed(2)] ?? SIM_BY_THRESHOLD["0.82"]);

    render(<SimulatorView />);

    await waitFor(() => {
      expect(screen.getByTestId("sim-test-summary")).toHaveTextContent("2.81%");
    });

    // Click High Recall 0.70 preset
    fireEvent.click(screen.getByRole("button", { name: /High Recall 0\.70/i }));

    await waitFor(() => {
      expect(simSpy).toHaveBeenCalledWith(0.7);
      expect(screen.getByTestId("sim-test-summary")).toHaveTextContent("42");
      expect(screen.getByTestId("sim-test-summary")).toHaveTextContent("5.91%");
      expect(screen.getByTestId("sim-train-metrics")).toHaveTextContent("54.2%");
      expect(screen.getByTestId("sim-train-metrics")).toHaveTextContent("79.5%");
    });

    // Move slider directly to 0.90
    const slider = screen.getByRole("slider", { name: /Anomaly score threshold/i });
    fireEvent.change(slider, { target: { value: "0.90" } });

    await waitFor(() => {
      expect(simSpy).toHaveBeenCalledWith(0.9);
      expect(screen.getByTestId("sim-test-summary")).toHaveTextContent("11");
      expect(screen.getByTestId("sim-test-summary")).toHaveTextContent("1.55%");
      expect(screen.getByTestId("sim-train-metrics")).toHaveTextContent("90.9%");
    });
  });

  it("handles API errors gracefully with a Retry button and recovers", async () => {
    vi.spyOn(apiClient, "fetchModelComparison")
      .mockRejectedValueOnce(new Error("Backend unavailable"))
      .mockResolvedValueOnce(MOCK_MODEL_COMPARISON);
    vi.spyOn(apiClient, "fetchThresholdSimulation").mockResolvedValue(SIM_BY_THRESHOLD["0.82"]);

    render(<SimulatorView />);

    await waitFor(() => {
      expect(screen.getByText(/Backend unavailable/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Retry/i }));

    await waitFor(() => {
      expect(screen.getByTestId("model-comparison-table")).toBeInTheDocument();
      expect(screen.getByTestId("sim-test-summary")).toHaveTextContent("2.81%");
    });
  });
});
