import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import * as apiClient from "../api/client";
import type { AuditLogResponse, PlaybooksResponse } from "../api/types";
import { PlaybooksAuditView } from "./PlaybooksAuditView";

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

const MOCK_PLAYBOOKS: PlaybooksResponse = {
  total: 4,
  items: {
    INTERRUPTION: {
      title: "Service interruption",
      recommended_action:
        "Check TPE terminal and gateway connectivity for this merchant and open an incident with the acquiring bank.",
      checklist: [
        "Confirm the last successful authorisation timestamp received by the switch.",
        "Check TPE terminal heartbeat, network link, and gateway status.",
        "Call merchant support to confirm terminals are powered on.",
      ],
      sla_hours: 2,
    },
    SPIKE_AMOUNT: {
      title: "Unusual ticket amounts",
      recommended_action:
        "Review the high-amount transactions with the acquiring bank and confirm terminal settings.",
      checklist: [
        "List the largest transactions of the day and their terminals.",
        "Check terminal amount-entry configuration and currency settings.",
      ],
      sla_hours: 4,
    },
    DROP_VOLUME: {
      title: "Merchant activity drop",
      recommended_action:
        "Contact the merchant and acquiring bank to confirm whether TPE terminals are operating normally.",
      checklist: [
        "Compare hourly volume with the same weekday over the previous four weeks.",
        "Check terminal connectivity history on the switch.",
      ],
      sla_hours: 8,
    },
    COLD_START_DEVIATION: {
      title: "New merchant deviating from category benchmark",
      recommended_action:
        "Contact the newly onboarded merchant to confirm terminal installation and expected trading volume.",
      checklist: [
        "Confirm terminal installation date and activation status with the acquiring bank.",
        "Compare activity with similar merchants in the same category.",
      ],
      sla_hours: 24,
    },
  },
};

const MOCK_AUDIT_LOG: AuditLogResponse = {
  total: 2,
  items: [
    {
      id: 102,
      triage_id: "TRG-MER-2729-2026-11-05",
      action: "status_update",
      old_status: "open",
      new_status: "acknowledged",
      assignee: "ops_amina",
      note: "Verified TPE heartbeat with acquiring bank.",
      created_at: "2026-11-14T09:15:00Z",
    },
    {
      id: 101,
      triage_id: "TRG-MER-3964-2026-11-06",
      action: "status_update",
      old_status: "acknowledged",
      new_status: "resolved",
      assignee: "ops_karim",
      note: "Acquirer gateway parameter restored; authorisations normal.",
      created_at: "2026-11-14T08:40:00Z",
    },
  ],
};

describe("PlaybooksAuditView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("loads playbooks and audit log on mount, supports keyword and severity filters, and stays wording-clean", async () => {
    const playbooksSpy = vi.spyOn(apiClient, "fetchPlaybooks").mockResolvedValue(MOCK_PLAYBOOKS);
    const auditSpy = vi.spyOn(apiClient, "fetchAuditLog").mockResolvedValue(MOCK_AUDIT_LOG);

    const { container } = render(<PlaybooksAuditView />);

    await waitFor(() => {
      expect(screen.getByTestId("playbooks-grid")).toBeInTheDocument();
    });

    expect(playbooksSpy).toHaveBeenCalledTimes(1);
    expect(auditSpy).toHaveBeenCalledTimes(1);

    const grid = screen.getByTestId("playbooks-grid");
    expect(within(grid).getByTestId("playbook-card-INTERRUPTION")).toBeInTheDocument();
    expect(within(grid).getByTestId("playbook-card-SPIKE_AMOUNT")).toBeInTheDocument();
    expect(within(grid).getByTestId("playbook-card-DROP_VOLUME")).toBeInTheDocument();
    expect(within(grid).getByTestId("playbook-card-COLD_START_DEVIATION")).toBeInTheDocument();

    // Check SLA badge, checklist, and recommended action inside a card
    const interruptionCard = within(grid).getByTestId("playbook-card-INTERRUPTION");
    expect(interruptionCard).toHaveTextContent("Service Interruption");
    expect(interruptionCard).toHaveTextContent(/Critical/i);
    expect(interruptionCard).toHaveTextContent(/SLA 2h/i);
    expect(interruptionCard).toHaveTextContent(/Check TPE terminal heartbeat/i);
    expect(interruptionCard).toHaveTextContent(/open an incident with the acquiring bank/i);

    // Filter by severity pill: Critical
    fireEvent.click(screen.getByRole("button", { name: /^Critical$/i }));
    expect(within(grid).getByTestId("playbook-card-INTERRUPTION")).toBeInTheDocument();
    expect(within(grid).queryByTestId("playbook-card-DROP_VOLUME")).not.toBeInTheDocument();

    // Reset to All and filter by search keyword
    fireEvent.click(screen.getByRole("button", { name: /^All$/i }));
    const searchInput = screen.getByRole("searchbox", { name: /Search playbooks/i });
    fireEvent.change(searchInput, { target: { value: "currency" } });

    expect(within(grid).getByTestId("playbook-card-SPIKE_AMOUNT")).toBeInTheDocument();
    expect(within(grid).queryByTestId("playbook-card-INTERRUPTION")).not.toBeInTheDocument();

    // Audit log table displays timestamp, triage_id, action, status transition, assignee, note
    const auditTable = screen.getByTestId("audit-log-table");
    expect(auditTable).toHaveTextContent("TRG-MER-2729-2026-11-05");
    expect(auditTable).toHaveTextContent("ops_amina");
    expect(auditTable).toHaveTextContent("open");
    expect(auditTable).toHaveTextContent("acknowledged");
    expect(auditTable).toHaveTextContent("Verified TPE heartbeat with acquiring bank.");
    expect(auditTable).toHaveTextContent("TRG-MER-3964-2026-11-06");
    expect(auditTable).toHaveTextContent("ops_karim");

    // Zero disallowed wording
    const text = container.textContent ?? "";
    for (const pattern of DISALLOWED_PATTERNS) {
      expect(text).not.toMatch(pattern);
    }
  });

  it("renders clean empty state when audit log is empty and refreshes when clicking Refresh", async () => {
    vi.spyOn(apiClient, "fetchPlaybooks").mockResolvedValue(MOCK_PLAYBOOKS);
    const auditSpy = vi
      .spyOn(apiClient, "fetchAuditLog")
      .mockResolvedValueOnce({ total: 0, items: [] })
      .mockResolvedValueOnce(MOCK_AUDIT_LOG);

    render(<PlaybooksAuditView />);

    await waitFor(() => {
      expect(screen.getByTestId("audit-log-empty")).toHaveTextContent(
        /No operator actions recorded yet/i
      );
    });

    fireEvent.click(screen.getByRole("button", { name: /Refresh/i }));

    await waitFor(() => {
      expect(auditSpy).toHaveBeenCalledTimes(2);
      expect(screen.getByTestId("audit-log-table")).toHaveTextContent("TRG-MER-2729-2026-11-05");
    });
  });

  it("handles API errors gracefully with a Retry button and recovers", async () => {
    vi.spyOn(apiClient, "fetchPlaybooks")
      .mockRejectedValueOnce(new Error("Playbooks service offline"))
      .mockResolvedValueOnce(MOCK_PLAYBOOKS);
    vi.spyOn(apiClient, "fetchAuditLog").mockResolvedValue({ total: 0, items: [] });

    render(<PlaybooksAuditView />);

    await waitFor(() => {
      expect(screen.getByText(/Playbooks service offline/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Retry/i }));

    await waitFor(() => {
      expect(screen.getByTestId("playbooks-grid")).toBeInTheDocument();
      expect(screen.getByTestId("playbook-card-INTERRUPTION")).toBeInTheDocument();
    });
  });
});
