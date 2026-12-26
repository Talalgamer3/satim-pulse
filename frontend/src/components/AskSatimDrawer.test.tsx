import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import * as apiClient from "../api/client";
import type { AskResponse } from "../api/types";
import { AskSatimDrawer } from "./AskSatimDrawer";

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

const MOCK_MERCHANT_ANSWER: AskResponse = {
  question: "Why was MER-2729 flagged?",
  intent: "merchant_detail",
  answer:
    "MER-2729 (Groceries & Supermarkets, medium tier) currently has a health score of 44.0/100 (at_risk). Flagged on 4 day(s) (INTERRUPTION, SPIKE_DECLINED); most recent on 2026-11-05.",
  highlights: [
    { label: "Health Score", value: "44.0 (at_risk)" },
    { label: "Flagged Days", value: "4" },
  ],
  citations: [
    {
      source: "merchant_detail",
      ref: "/api/merchants/MER-2729",
      label: "Merchant MER-2729 health & anomaly profile",
    },
    {
      source: "forecasts",
      ref: "/api/forecasts?merchant_id=MER-2729",
      label: "7-day forecast for MER-2729",
    },
  ],
  suggested_followups: ["Show open P1 incidents", "Which merchants are at risk?"],
  grounded: true,
};

const MOCK_FOLLOWUP_ANSWER: AskResponse = {
  question: "Show open P1 incidents",
  intent: "triage_incidents",
  answer: "Found 18 triage incident(s) (priority_band=P1, status=open).",
  highlights: [{ label: "Matching Incidents", value: "18" }],
  citations: [
    {
      source: "triage",
      ref: "/api/triage?priority_band=P1&status=open",
      label: "Live triage queue (priority_band=P1, status=open)",
    },
  ],
  suggested_followups: ["What is the overall network status?"],
  grounded: true,
};

describe("AskSatimDrawer", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders starter chips, grounding badge, grounded answers, citations, followups, and supports merchant deep-link", async () => {
    const askSpy = vi
      .spyOn(apiClient, "askSatim")
      .mockResolvedValueOnce(MOCK_MERCHANT_ANSWER)
      .mockResolvedValueOnce(MOCK_FOLLOWUP_ANSWER);
    const onClose = vi.fn();
    const onSelectMerchant = vi.fn();

    const { container } = render(
      <AskSatimDrawer isOpen onClose={onClose} onSelectMerchant={onSelectMerchant} />
    );

    const dialog = screen.getByRole("dialog", { name: /Ask SATIM/i });
    expect(dialog).toHaveTextContent(/100% Grounded · Live Artifacts Only/i);
    expect(screen.getByRole("button", { name: /Why was MER-2729 flagged\?/i })).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /What is the forecast for MER-6060\?/i })
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Which merchants are at risk\?/i })).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Why was hybrid_engine selected\?/i })
    ).toBeInTheDocument();

    // Click starter chip
    fireEvent.click(screen.getByRole("button", { name: /Why was MER-2729 flagged\?/i }));

    await waitFor(() => {
      expect(askSpy).toHaveBeenCalledWith("Why was MER-2729 flagged?");
      expect(dialog).toHaveTextContent(/health score of 44\.0\/100/i);
    });

    // Highlights & citations rendered
    expect(dialog).toHaveTextContent("44.0 (at_risk)");
    expect(dialog).toHaveTextContent("Merchant MER-2729 health & anomaly profile");

    // Click follow-up chip
    fireEvent.click(within(dialog).getByRole("button", { name: /Show open P1 incidents/i }));
    await waitFor(() => {
      expect(askSpy).toHaveBeenCalledWith("Show open P1 incidents");
      expect(dialog).toHaveTextContent(/Found 18 triage incident/i);
    });

    // Click merchant citation to deep-link and close drawer
    fireEvent.click(
      within(dialog).getByRole("button", { name: /Merchant MER-2729 health & anomaly profile/i })
    );
    expect(onSelectMerchant).toHaveBeenCalledWith("MER-2729");
    expect(onClose).toHaveBeenCalledTimes(1);

    const text = container.textContent ?? "";
    for (const pattern of DISALLOWED_PATTERNS) {
      expect(text).not.toMatch(pattern);
    }
  });

  it("displays inline RFC 7807 error banner without losing conversation history and closes via Close or Escape", async () => {
    vi.spyOn(apiClient, "askSatim")
      .mockResolvedValueOnce(MOCK_MERCHANT_ANSWER)
      .mockRejectedValueOnce(
        new apiClient.ApiError({
          type: "about:blank",
          title: "Validation error",
          status: 422,
          detail: "PAN-like digit pattern blocked from operational assistant.",
        })
      );
    const onClose = vi.fn();

    render(<AskSatimDrawer isOpen onClose={onClose} />);

    fireEvent.click(screen.getByRole("button", { name: /Why was MER-2729 flagged\?/i }));
    await waitFor(() => {
      expect(screen.getByText(/health score of 44\.0\/100/i)).toBeInTheDocument();
    });

    const input = screen.getByRole("textbox", { name: /Ask an operational question/i });
    fireEvent.change(input, { target: { value: "Check card input policy" } });
    fireEvent.submit(input.closest("form") as HTMLFormElement);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        /PAN-like digit pattern blocked from operational assistant/i
      );
    });

    // Previous answer preserved
    expect(screen.getByText(/health score of 44\.0\/100/i)).toBeInTheDocument();

    // Closes via Escape and Close button
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: /Close assistant/i }));
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});
