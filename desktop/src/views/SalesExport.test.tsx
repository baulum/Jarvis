// @vitest-environment jsdom
// Kundensuche: lead export (Excel, CSV, PDF) – global "Alle Leads exportieren", Leads tab (filter, selection, row),
// lead file, campaigns (row and detail), save dialog, toast with "Öffnen" / "Im Finder zeigen", empty export, errors.
// The API and the file dialog are mocks; nothing is written.
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SalesCampaign, SalesLead, SalesLeadDetail, SalesStatus } from "../lib/sales";

const status: SalesStatus = {
  configured: true, enabled: true, connected: true, error: null, web_url: "http://127.0.0.1:3100",
  capabilities: { read: true, redraft: true, create_campaign: true, outbox_list: false },
  overview: { outreach_mode: "draft_only", review: 0, outbox_preview: 0, inbox: 0, campaigns_by_status: {}, workers: [] },
};
const campaign: SalesCampaign = {
  id: "c1", name: "Elektriker München", status: "done", status_label: "fertig", active: false, region: "München",
  industry: "Elektriker", target_count: 50, sources: ["osm"], last_error: null, created_at: "2026-11-12T09:00:00Z",
  leads_by_status: { DISCOVERED: 3 }, lead_count: 3, in_review: 0,
};
const mk = (id: string, name: string): SalesLead => ({
  id, status: "DISCOVERED", status_label: "Gefunden", stage: "found", last_error: null, campaign_id: "c1", campaign_name: "Elektriker München",
  name, website: null, phone: null, email: null, address: "München", score: 70, priority: "A",
});
const leads = [mk("l1", "Elektro Huber"), mk("l2", "Licht & Strom Maier"), mk("l3", "Müller Elektrotechnik")];
const detail: SalesLeadDetail = {
  id: "l1", campaign_name: "Elektriker München", status: "DISCOVERED", status_label: "Gefunden", stage: "found", last_error: null,
  company: { name: "Elektro Huber", industry: "Elektriker", website: null, phone: null, email: null, address: "München" },
  score: null, draft: null, evidence: [], history: [], can_redraft: false,
};

const { api, native } = vi.hoisted(() => ({
  api: {
    sales: {
      status: vi.fn(), statuses: vi.fn(), campaigns: vi.fn(), campaign: vi.fn(), leads: vi.fn(), lead: vi.fn(),
      review: vi.fn(), outbox: vi.fn(), analytics: vi.fn(), industries: vi.fn(), redraft: vi.fn(), createCampaign: vi.fn(), exportLeads: vi.fn(),
    },
  },
  native: { openExternal: vi.fn(), saveBytes: vi.fn(), revealPath: vi.fn(), openPath: vi.fn(), canReveal: vi.fn() },
}));
vi.mock("../store/app", async () => {
  const { create } = await import("zustand");
  const useApp = create(() => ({ pushToast: vi.fn(), token: "t", remote: false, versions: {} as Record<string, number> }));
  return { useApp, api };
});
vi.mock("../lib/native", () => native);

import { ApiError } from "../lib/api";
import { useApp } from "../store/app";
import { SalesView } from "./SalesView";

const pad = (n: number) => String(n).padStart(2, "0");
const now = new Date();
const TODAY = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;

const pushToast = () => useApp.getState().pushToast as ReturnType<typeof vi.fn>;

function file(name: string | null = "leads_2026-12-11.xlsx", count: number | null = 3) {
  return { blob: new Blob(["x"]), filename: name, count };
}

async function openLeads(total = 3) {
  api.sales.leads.mockResolvedValue({ total, offset: 0, count: leads.length, more: 0, leads });
  render(<SalesView />);
  fireEvent.click(await screen.findByRole("tab", { name: /Leads/ }));
  await screen.findByText("Elektro Huber");
}

beforeEach(() => {
  api.sales.status.mockResolvedValue(status);
  api.sales.analytics.mockResolvedValue({ basis: "", lead_total: 3, by_status: [], stages: [], off_track: { out: 0, error: 0 }, campaigns: { total: 1, by_status: [] }, per_campaign: [], tasks: null });
  api.sales.campaigns.mockResolvedValue([campaign]);
  api.sales.statuses.mockResolvedValue([{ id: "DISCOVERED", label: "Gefunden", stage: "found" }]);
  api.sales.lead.mockResolvedValue(detail);
  api.sales.exportLeads.mockResolvedValue(file());
  native.saveBytes.mockResolvedValue("/Users/sir/Downloads/leads_2026-12-11.xlsx");
  native.canReveal.mockReturnValue(true);
  native.openPath.mockResolvedValue(true);
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("Kundensuche export", () => {
  it("'Alle exportieren' names the scope and exports every lead as Excel into Downloads", async () => {
    await openLeads(166);
    fireEvent.click(screen.getByRole("button", { name: "Leads exportieren" }));
    const menu = await screen.findByRole("menu", { name: "Leads exportieren" });
    expect(within(menu).getByText("Alle 166 Leads (ohne Filter)")).toBeTruthy();
    expect(within(menu).getAllByRole("menuitem").map((i) => (i as HTMLButtonElement).disabled)).toEqual([false, false, false, true, true, true]);

    fireEvent.click(within(menu).getAllByRole("menuitem", { name: /Excel/ })[0]!);
    await waitFor(() => expect(native.saveBytes).toHaveBeenCalledTimes(1));
    expect(api.sales.exportLeads).toHaveBeenCalledWith({ format: "xlsx", scope: "all" }); // no filter: really all of them
    const [name, bytes, filter, opts] = native.saveBytes.mock.calls[0]!;
    expect(name).toBe("leads_2026-12-11.xlsx");
    expect(bytes).toBeInstanceOf(Uint8Array);
    expect(filter).toMatchObject({ extensions: ["xlsx"] });
    expect(opts).toEqual({ startInDownloads: true });
    await waitFor(() => expect(pushToast()).toHaveBeenCalled());
    const toast = pushToast().mock.calls[0]![0];
    expect(toast).toMatchObject({ tone: "ok", title: "Export gespeichert", body: "3 Leads · leads_2026-12-11.xlsx" });
    expect(toast.runs.map((r: { label: string }) => r.label)).toEqual(["Öffnen", "Im Finder zeigen"]);
    toast.runs[0].onClick();
    expect(native.openPath).toHaveBeenCalledWith("/Users/sir/Downloads/leads_2026-12-11.xlsx");
    toast.runs[1].onClick();
    expect(native.revealPath).toHaveBeenCalledWith("/Users/sir/Downloads/leads_2026-12-11.xlsx");
  });

  it("respects the active filter in the label and in the request", async () => {
    await openLeads(12);
    await screen.findByRole("option", { name: "Elektriker München" });
    fireEvent.change(screen.getByLabelText("Nach Kampagne filtern"), { target: { value: "c1" } });
    fireEvent.change(screen.getByLabelText("Nach Status filtern"), { target: { value: "DISCOVERED" } });
    await waitFor(() => expect(api.sales.leads).toHaveBeenLastCalledWith({ campaign_id: "c1", status: "DISCOVERED", limit: 50 }));
    fireEvent.click(screen.getByRole("button", { name: "Leads exportieren" }));
    const menu = await screen.findByRole("menu");
    expect(within(menu).getByText("Alle 12 Leads (Filter: Kampagne Elektriker München · Status Gefunden)")).toBeTruthy();
    fireEvent.click(within(menu).getAllByRole("menuitem", { name: /CSV/ })[0]!);
    await waitFor(() => expect(api.sales.exportLeads).toHaveBeenCalledWith({ format: "csv", scope: "campaign", id: "c1", status: "DISCOVERED" }));
  });

  it("selection: checkboxes, select all, and 'Auswahl exportieren (n)' sends only those ids", async () => {
    await openLeads();
    fireEvent.click(screen.getByRole("checkbox", { name: "Elektro Huber auswählen" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Müller Elektrotechnik auswählen" }));
    expect(screen.getByText(/2 ausgewählt/)).toBeTruthy();
    expect((screen.getByRole("checkbox", { name: "Alle auswählen" }) as HTMLInputElement).indeterminate).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: "Leads exportieren" }));
    const menu = await screen.findByRole("menu");
    expect(within(menu).getByText("Auswahl exportieren (2)")).toBeTruthy();
    fireEvent.click(within(menu).getAllByRole("menuitem", { name: /PDF/ })[1]!);
    await waitFor(() => expect(api.sales.exportLeads).toHaveBeenCalledWith({ format: "pdf", scope: "selection", lead_ids: ["l1", "l3"] }));

    fireEvent.click(screen.getByRole("checkbox", { name: "Alle auswählen" }));
    expect(screen.getByText(/3 ausgewählt/)).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox", { name: "Alle auswählen" }));
    expect(screen.queryByText(/ausgewählt/)).toBeNull();
  });

  it("a single lead from its row menu: scope lead with its id, named after the company", async () => {
    api.sales.exportLeads.mockResolvedValue(file(null, 1)); // header not readable: the app names the file itself
    native.saveBytes.mockResolvedValue("/tmp/lead_licht-strom-maier.pdf");
    await openLeads();
    fireEvent.click(screen.getByRole("button", { name: "Licht & Strom Maier exportieren" }));
    const menu = await screen.findByRole("menu");
    fireEvent.click(within(menu).getByRole("menuitem", { name: /PDF/ }));
    await waitFor(() => expect(api.sales.exportLeads).toHaveBeenCalledWith({ format: "pdf", scope: "lead", id: "l2" }));
    await waitFor(() => expect(native.saveBytes).toHaveBeenCalled());
    expect(native.saveBytes.mock.calls[0]![0]).toBe(`lead_licht-strom-maier_${TODAY}.pdf`);
    await waitFor(() => expect(pushToast().mock.calls[0]![0].body).toBe("1 Lead · lead_licht-strom-maier.pdf"));
  });

  it("the lead file has its own export", async () => {
    await openLeads();
    fireEvent.click(screen.getByText("Elektro Huber"));
    const file_ = await screen.findByRole("article", { name: /Elektro Huber/ });
    fireEvent.click(within(file_).getByRole("button", { name: "Lead exportieren" }));
    const menu = await screen.findByRole("menu", { name: "Lead exportieren" });
    fireEvent.click(within(menu).getByRole("menuitem", { name: /CSV/ }));
    await waitFor(() => expect(api.sales.exportLeads).toHaveBeenCalledWith({ format: "csv", scope: "lead", id: "l1" }));
  });

  it("an error toast replaces the success message and nothing is saved", async () => {
    api.sales.exportLeads.mockRejectedValue(new Error("Das Lead-Tool ist nicht erreichbar."));
    await openLeads();
    fireEvent.click(screen.getByRole("button", { name: "Leads exportieren" }));
    fireEvent.click(within(await screen.findByRole("menu")).getAllByRole("menuitem", { name: /Excel/ })[0]!);
    await waitFor(() => expect(pushToast()).toHaveBeenCalledWith({ tone: "bad", title: "Export fehlgeschlagen", body: "Das Lead-Tool ist nicht erreichbar." }));
    expect(native.saveBytes).not.toHaveBeenCalled();
    // and the button is usable again
    expect((screen.getByRole("button", { name: "Leads exportieren" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("cancelling the save dialog is silent; without a file manager there is no 'Im Finder zeigen'", async () => {
    native.saveBytes.mockResolvedValueOnce(null);
    await openLeads();
    fireEvent.click(screen.getByRole("button", { name: "Leads exportieren" }));
    fireEvent.click(within(await screen.findByRole("menu")).getAllByRole("menuitem", { name: /Excel/ })[0]!);
    await waitFor(() => expect(native.saveBytes).toHaveBeenCalledTimes(1));
    expect(pushToast()).not.toHaveBeenCalled();

    native.canReveal.mockReturnValue(false);
    native.saveBytes.mockResolvedValueOnce("leads_2026-12-11.xlsx");
    fireEvent.click(screen.getByRole("button", { name: "Leads exportieren" }));
    fireEvent.click(within(await screen.findByRole("menu")).getAllByRole("menuitem", { name: /Excel/ })[0]!);
    await waitFor(() => expect(pushToast()).toHaveBeenCalledTimes(1));
    expect(pushToast().mock.calls[0]![0].runs).toBeUndefined();
  });

  it("the menu closes with Escape and shows no export button for an empty list", async () => {
    await openLeads();
    fireEvent.click(screen.getByRole("button", { name: "Leads exportieren" }));
    await screen.findByRole("menu");
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("menu")).toBeNull());
    cleanup();
    api.sales.leads.mockResolvedValue({ total: 0, offset: 0, count: 0, more: 0, leads: [] });
    render(<SalesView />);
    fireEvent.click(await screen.findByRole("tab", { name: /Leads/ }));
    await screen.findByText("Keine Leads für diesen Filter.");
    expect(screen.queryByRole("button", { name: "Leads exportieren" })).toBeNull();
  });

  it("'Alle Leads exportieren' at the top exports every campaign and names an active status filter", async () => {
    await openLeads();
    fireEvent.click(screen.getByRole("button", { name: "Alle Leads exportieren" }));
    let menu = await screen.findByRole("menu", { name: "Alle Leads exportieren" });
    expect(within(menu).getByText("Alle Leads aller Kampagnen")).toBeTruthy();
    fireEvent.click(within(menu).getByRole("menuitem", { name: /PDF/ }));
    await waitFor(() => expect(api.sales.exportLeads).toHaveBeenCalledWith({ format: "pdf", scope: "all" }));
    await waitFor(() => expect(pushToast()).toHaveBeenCalledTimes(1));

    await screen.findByRole("option", { name: "Gefunden" });
    fireEvent.change(screen.getByLabelText("Nach Status filtern"), { target: { value: "DISCOVERED" } });
    fireEvent.click(screen.getByRole("button", { name: "Alle Leads exportieren" }));
    menu = await screen.findByRole("menu", { name: "Alle Leads exportieren" });
    expect(within(menu).getByText("Alle Leads mit Status „Gefunden“")).toBeTruthy();
    expect(within(menu).getByText("Alle Leads ohne Statusfilter")).toBeTruthy();
    fireEvent.click(within(menu).getAllByRole("menuitem", { name: /Excel/ })[0]!);
    await waitFor(() => expect(api.sales.exportLeads).toHaveBeenLastCalledWith({ format: "xlsx", scope: "all", status: "DISCOVERED" }));
    await waitFor(() => expect(pushToast()).toHaveBeenCalledTimes(2));
    fireEvent.click(screen.getByRole("button", { name: "Alle Leads exportieren" }));
    menu = await screen.findByRole("menu", { name: "Alle Leads exportieren" });
    fireEvent.click(within(menu).getAllByRole("menuitem", { name: /CSV/ })[1]!);
    await waitFor(() => expect(api.sales.exportLeads).toHaveBeenLastCalledWith({ format: "csv", scope: "all" }));
  });

  it("each campaign exports all its leads – from the row and from the opened campaign", async () => {
    api.sales.campaign.mockResolvedValue({ ...campaign, channel: "email", top_n: 10, budget_usd: null, cost_usd: 0, source_runs: [] });
    render(<SalesView />);
    fireEvent.click(await screen.findByRole("tab", { name: /Kampagnen/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Leads der Kampagne Elektriker München exportieren" }));
    const menu = await screen.findByRole("menu");
    expect(within(menu).getByText("Alle 3 Leads der Kampagne „Elektriker München“")).toBeTruthy();
    fireEvent.click(within(menu).getByRole("menuitem", { name: /^Excel/ }));
    await waitFor(() => expect(api.sales.exportLeads).toHaveBeenCalledWith({ format: "xlsx", scope: "campaign", id: "c1" }));
    await waitFor(() => expect(pushToast()).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByText("Elektriker München"));
    const buttons = await screen.findAllByRole("button", { name: "Leads der Kampagne Elektriker München exportieren" });
    expect(buttons).toHaveLength(2); // row and detail
    fireEvent.click(buttons[1]!);
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("menuitem", { name: /CSV/ }));
    await waitFor(() => expect(api.sales.exportLeads).toHaveBeenLastCalledWith({ format: "csv", scope: "campaign", id: "c1" }));
  });

  it("an empty export is reported as such, not as an error, and nothing is saved", async () => {
    api.sales.exportLeads.mockRejectedValue(new ApiError(404, "/sales/leads/export", "Keine Leads in der Kundensuche – es gibt nichts zu exportieren."));
    await openLeads();
    fireEvent.click(screen.getByRole("button", { name: "Alle Leads exportieren" }));
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("menuitem", { name: /^Excel/ }));
    await waitFor(() =>
      expect(pushToast()).toHaveBeenCalledWith({ tone: "info", title: "Nichts zu exportieren", body: "Keine Leads in der Kundensuche – es gibt nichts zu exportieren." }),
    );
    expect(native.saveBytes).not.toHaveBeenCalled();
  });

  it("'Öffnen' that the system refuses leaves a hint instead of failing silently", async () => {
    native.openPath.mockResolvedValue(false);
    await openLeads();
    fireEvent.click(screen.getByRole("button", { name: "Leads exportieren" }));
    fireEvent.click(within(await screen.findByRole("menu")).getAllByRole("menuitem", { name: /Excel/ })[0]!);
    await waitFor(() => expect(pushToast()).toHaveBeenCalledTimes(1));
    pushToast().mock.calls[0]![0].runs[0].onClick();
    await waitFor(() => expect(pushToast()).toHaveBeenCalledTimes(2));
    expect(pushToast().mock.calls[1]![0]).toMatchObject({ tone: "warn", title: "Datei nicht geöffnet" });
  });
});
