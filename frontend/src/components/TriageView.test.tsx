import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AuditLogResponse, TriageItem, TriageQueueResponse } from "../api/types";
import { TriageView } from "./TriageView";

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

const MOCK_ITEMS: TriageItem[] = [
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
    category: "Groceries & Supermarkets",
    value_tier: "medium",
    anomaly_type: "SPIKE_DECLINED",
    severity: "critical",
    anomaly_score: 0.909,
    primary_signal: "s3_reject",
    playbook_title: "Decline rate spike",
    explanation_summary:
      "Declined rate reached 33.3% against a usual 0.0% on 12 transactions.",
    recommended_action:
      "Inspect acquirer and switch decline codes for this merchant to identify the gateway issue.",
    top_drivers_json: "[]",
  },
  {
    triage_id: "TRG-MER-6434-2026-11-13",
    priority_score: 71.5,
    priority_band: "P2",
    sla_hours: 8,
    status: "acknowledged",
    assignee: "ops_karim",
    note: "Checking gateway logs",
    updated_at: "2026-11-27T04:10:00+00:00",
    episode_id: "EP-MER-6434-2026-11-12",
    episode_length: 2,
    merchant_id: "MER-6434",
    date: "2026-11-13",
    split: "test",
    category: "Retail & Apparel",
    value_tier: "low",
    anomaly_type: "DROP_VOLUME",
    severity: "high",
    anomaly_score: 0.84,
    primary_signal: "s1_drop",
    playbook_title: "Merchant activity drop",
    explanation_summary: "Transactions fell to 3 against a usual 16 (-81%).",
    recommended_action: "Contact merchant support to verify TPE terminal availability.",
    top_drivers_json: "[]",
  },
];

function makeQueueResponse(items: TriageItem[]): TriageQueueResponse {
  return {
    total: items.length,
    counts: {
      P1: items.filter((i) => i.priority_band === "P1").length,
      P2: items.filter((i) => i.priority_band === "P2").length,
      P3: items.filter((i) => i.priority_band === "P3").length,
    },
    items,
  };
}

describe("TriageView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders triage rows, badges, scores, and applies filter query params", async () => {
    const requestedUrls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      requestedUrls.push(url);
      if (url.startsWith("/api/triage")) {
        const filtered = url.includes("priority_band=P1") ? [MOCK_ITEMS[0]] : MOCK_ITEMS;
        return Promise.resolve(
          new Response(JSON.stringify(makeQueueResponse(filtered)), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });

    const { container } = render(<TriageView />);

    await waitFor(() => {
      expect(screen.getByText("MER-2729")).toBeInTheDocument();
    });

    expect(screen.getByText("MER-6434")).toBeInTheDocument();
    expect(screen.getByText("92.0")).toBeInTheDocument();
    expect(screen.getByText("71.5")).toBeInTheDocument();
    expect(screen.getByText("2h")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Priority band/i), { target: { value: "P1" } });
    fireEvent.change(screen.getByLabelText(/Status filter/i), { target: { value: "open" } });
    fireEvent.change(screen.getByLabelText(/Anomaly type/i), {
      target: { value: "SPIKE_DECLINED" },
    });
    fireEvent.change(screen.getByLabelText(/Data split/i), { target: { value: "test" } });

    await waitFor(() => {
      const lastUrl = requestedUrls[requestedUrls.length - 1] ?? "";
      expect(lastUrl).toContain("priority_band=P1");
      expect(lastUrl).toContain("status=open");
      expect(lastUrl).toContain("anomaly_type=SPIKE_DECLINED");
      expect(lastUrl).toContain("split=test");
    });

    const rendered = container.textContent ?? "";
    for (const pattern of DISALLOWED_PATTERNS) {
      expect(rendered).not.toMatch(pattern);
    }
  });

  it("opens operator drawer on row click, submits PATCH, updates row and audit log", async () => {
    let auditEntries: AuditLogResponse["items"] = [];
    const onTriageUpdated = vi.fn();

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.startsWith("/api/triage/TRG-MER-2729-2026-11-05") && init?.method === "PATCH") {
        const body = JSON.parse(String(init.body ?? "{}"));
        const updated: TriageItem = {
          ...MOCK_ITEMS[0],
          status: body.status,
          assignee: body.assignee ?? null,
          note: body.note ?? null,
          updated_at: "2026-11-27T07:12:00+00:00",
        };
        auditEntries = [
          {
            id: 1,
            triage_id: updated.triage_id,
            action: "status_update",
            old_status: "open",
            new_status: updated.status,
            assignee: updated.assignee,
            note: updated.note,
            created_at: "2026-11-27T07:12:00+00:00",
          },
        ];
        return Promise.resolve(
          new Response(JSON.stringify(updated), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      if (url.startsWith("/api/triage")) {
        return Promise.resolve(
          new Response(JSON.stringify(makeQueueResponse(MOCK_ITEMS)), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      if (url.startsWith("/api/audit-log")) {
        return Promise.resolve(
          new Response(JSON.stringify({ total: auditEntries.length, items: auditEntries }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });

    const { container } = render(<TriageView onTriageUpdated={onTriageUpdated} />);

    await waitFor(() => {
      expect(screen.getByText("MER-2729")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText("MER-2729"));

    const drawer = await screen.findByRole("dialog", { name: /Operator Action Drawer/i });
    expect(within(drawer).getByText(/TRG-MER-2729-2026-11-05/)).toBeInTheDocument();
    expect(
      within(drawer).getByText(/Declined rate reached 33.3% against a usual 0.0%/i)
    ).toBeInTheDocument();
    expect(
      within(drawer).getByText(/Inspect acquirer and switch decline codes/i)
    ).toBeInTheDocument();

    fireEvent.change(within(drawer).getByLabelText(/^Status$/i), {
      target: { value: "acknowledged" },
    });
    fireEvent.change(within(drawer).getByLabelText(/Assignee/i), {
      target: { value: "ops_amina" },
    });
    fireEvent.change(within(drawer).getByLabelText(/Operator note/i), {
      target: { value: "Checked TPE heartbeat with acquiring bank" },
    });

    fireEvent.click(within(drawer).getByRole("button", { name: /Save update/i }));

    await waitFor(() => {
      expect(onTriageUpdated).toHaveBeenCalledTimes(1);
    });
    const auditList = within(within(drawer).getByRole("list"));
    expect(auditList.getByText(/open\s*→\s*acknowledged/i)).toBeInTheDocument();
    expect(
      auditList.getByText(/Checked TPE heartbeat with acquiring bank/i)
    ).toBeInTheDocument();

    const rendered = container.textContent ?? "";
    for (const pattern of DISALLOWED_PATTERNS) {
      expect(rendered).not.toMatch(pattern);
    }
  });

  it("shows inline 422 error banner without clearing form state when PATCH rejects", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.startsWith("/api/triage/") && init?.method === "PATCH") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              type: "about:blank",
              title: "Operational wording policy violation",
              status: 422,
              detail:
                "Input contains disallowed non-operational terminology; use operational wording.",
            }),
            { status: 422, headers: { "Content-Type": "application/problem+json" } }
          )
        );
      }
      if (url.startsWith("/api/triage")) {
        return Promise.resolve(
          new Response(JSON.stringify(makeQueueResponse(MOCK_ITEMS)), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      if (url.startsWith("/api/audit-log")) {
        return Promise.resolve(
          new Response(JSON.stringify({ total: 0, items: [] }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });

    render(<TriageView />);
    await waitFor(() => {
      expect(screen.getByText("MER-2729")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText("MER-2729"));
    const drawer = await screen.findByRole("dialog", { name: /Operator Action Drawer/i });
    const noteInput = within(drawer).getByLabelText(/Operator note/i) as HTMLTextAreaElement;

    fireEvent.change(noteInput, { target: { value: "Draft note awaiting wording adjustment" } });
    fireEvent.click(within(drawer).getByRole("button", { name: /Save update/i }));

    await waitFor(() => {
      expect(within(drawer).getByRole("alert")).toHaveTextContent(
        /disallowed non-operational terminology/i
      );
    });
    expect(noteInput.value).toBe("Draft note awaiting wording adjustment");
  });

  it("invokes onSelectMerchant when clicking merchant link or drawer inspect button", async () => {
    const onSelectMerchant = vi.fn();

    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.startsWith("/api/triage")) {
        return Promise.resolve(
          new Response(JSON.stringify(makeQueueResponse(MOCK_ITEMS)), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      if (url.startsWith("/api/audit-log")) {
        return Promise.resolve(
          new Response(JSON.stringify({ total: 0, items: [] }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });

    render(<TriageView onSelectMerchant={onSelectMerchant} />);

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Inspect merchant MER-2729/i })).toBeInTheDocument();
    });

    // Clicking the merchant link in the table navigates directly without opening drawer
    fireEvent.click(screen.getByRole("button", { name: /Inspect merchant MER-2729/i }));
    expect(onSelectMerchant).toHaveBeenCalledWith("MER-2729");
    expect(screen.queryByRole("dialog", { name: /Operator Action Drawer/i })).not.toBeInTheDocument();

    // Clicking a row cell opens the drawer, where Inspect Merchant & 7-Day Forecast triggers deep-link
    fireEvent.click(screen.getByText("2026-11-05"));
    const drawer = await screen.findByRole("dialog", { name: /Operator Action Drawer/i });
    fireEvent.click(
      within(drawer).getByRole("button", { name: /Inspect Merchant & 7-Day Forecast/i })
    );
    expect(onSelectMerchant).toHaveBeenCalledTimes(2);
    expect(onSelectMerchant).toHaveBeenLastCalledWith("MER-2729");
  });
});
