import { describe, expect, it } from "vitest";
import {
  actionMessage,
  campaignTone,
  exportScopeLabel,
  fallbackExportName,
  isEmptyExport,
  fileSlug,
  filenameFromDisposition,
  formatScore,
  leadToolLink,
  newRequestId,
  orderedCounts,
  stageTone,
} from "./sales";

describe("leadToolLink", () => {
  it("links into the Lead-Tool on the Core's own computer", () => {
    expect(leadToolLink("http://127.0.0.1:3100/", false, "/review?lead=x")).toBe("http://127.0.0.1:3100/review?lead=x");
    expect(leadToolLink("http://127.0.0.1:3100", false)).toBe("http://127.0.0.1:3100");
    expect(leadToolLink("http://127.0.0.1:3100", false, "outbox")).toBe("http://127.0.0.1:3100/outbox");
  });
  it("hides a loopback address on a remote client, keeps a reachable one", () => {
    expect(leadToolLink("http://127.0.0.1:3100", true, "/outbox")).toBeNull();
    expect(leadToolLink("http://localhost:3100", true)).toBeNull();
    expect(leadToolLink("https://leads.pje.example", true, "/outbox")).toBe("https://leads.pje.example/outbox");
    expect(leadToolLink(null, false)).toBeNull();
    expect(leadToolLink("kein url", true)).toBeNull();
  });
});

describe("actionMessage", () => {
  it("says when an approval is pending instead of claiming success", () => {
    const m = actionMessage({ status: "approval_required", tool: "ext_pje_sales_ai_request_redraft", summary: "Neu formulieren" }, "Erledigt");
    expect(m.tone).toBe("warn");
    expect(m.title).toBe("Freigabe nötig");
    expect(m.body).toContain("Neu formulieren");
    expect(actionMessage({ status: "ok", tool: "t" }, "Erledigt")).toEqual({ tone: "ok", title: "Erledigt" });
    expect(actionMessage({ status: "duplicate", tool: "t" }, "Erledigt").title).toBe("Schon erledigt");
  });
});

describe("helpers", () => {
  it("tones follow the Lead-Tool's colour meaning", () => {
    expect(stageTone("review")).toBe("warn");
    expect(stageTone("error")).toBe("bad");
    expect(stageTone("contact")).toBe("ok");
    expect(stageTone(null)).toBe("idle");
    expect(campaignTone({ status: "failed", active: false })).toBe("bad");
    expect(campaignTone({ status: "processing", active: true })).toBe("info");
  });
  it("formats scores and orders counts in pipeline order", () => {
    expect(formatScore(null)).toBe("–");
    expect(formatScore(78, "A")).toBe("78 · A");
    const order = [
      { id: "DISCOVERED", label: "Gefunden", stage: "found" as const },
      { id: "AWAITING_APPROVAL", label: "Wartet auf Freigabe", stage: "review" as const },
    ];
    expect(orderedCounts({ NEW_X: 1, AWAITING_APPROVAL: 2, DISCOVERED: 3, DRAFTING: 0 }, order).map((c) => [c.id, c.count])).toEqual([
      ["DISCOVERED", 3],
      ["AWAITING_APPROVAL", 2],
      ["NEW_X", 1],
    ]);
  });
  it("request ids are unique and valid for the Core", () => {
    const a = newRequestId();
    expect(a).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    expect(newRequestId()).not.toBe(a);
  });
});

describe("export helpers", () => {
  it("reads the file name from the Core's Content-Disposition (plain and RFC 5987)", () => {
    expect(filenameFromDisposition('attachment; filename="leads_2026-12-11.xlsx"; filename*=UTF-8\'\'leads_2026-12-11.xlsx')).toBe("leads_2026-12-11.xlsx");
    expect(filenameFromDisposition('attachment; filename="lead_a.pdf"')).toBe("lead_a.pdf");
    expect(filenameFromDisposition("attachment; filename*=UTF-8''lead_m%C3%BCller.csv")).toBe("lead_müller.csv");
    expect(filenameFromDisposition('attachment; filename="../../etc/passwd"')).toBe("passwd"); // never a path
    expect(filenameFromDisposition(null)).toBeNull();
    expect(filenameFromDisposition("inline")).toBeNull();
  });

  it("builds file names like the Core does", () => {
    expect(fileSlug("Müller & Söhne GmbH")).toBe("mueller-soehne-gmbh");
    expect(fileSlug("  ")).toBe("lead");
    const now = new Date(2026, 11, 11);
    expect(fallbackExportName("xlsx", { now })).toBe("leads_alle_2026-12-11.xlsx");
    expect(fallbackExportName("xlsx", { scope: "all", statusName: "Wartet auf Freigabe", now })).toBe("leads_alle_wartet-auf-freigabe_2026-12-11.xlsx");
    expect(fallbackExportName("pdf", { scope: "lead", leadName: "Strauß Elektro", now })).toBe("lead_strauss-elektro_2026-12-11.pdf");
    expect(fallbackExportName("csv", { scope: "campaign", campaignName: "Elektriker München", now })).toBe("leads_elektriker-muenchen_2026-12-11.csv");
    expect(fallbackExportName("xlsx", { scope: "selection", now })).toBe("leads_auswahl_2026-12-11.xlsx");
  });

  it("recognises an empty export (the Core sends no empty file)", () => {
    expect(isEmptyExport(404, "Keine Leads in der Kundensuche – es gibt nichts zu exportieren.")).toBe(true);
    expect(isEmptyExport(404, "Lead nicht gefunden.")).toBe(false);
    expect(isEmptyExport(502, "nichts zu exportieren")).toBe(false);
  });

  it("names what 'all' covers, including the filter", () => {
    expect(exportScopeLabel(166, {})).toBe("Alle 166 Leads (ohne Filter)");
    expect(exportScopeLabel(12, { campaign: "Elektriker München" })).toBe("Alle 12 Leads (Filter: Kampagne Elektriker München)");
    expect(exportScopeLabel(3, { campaign: "X", status: "Gefunden" })).toBe("Alle 3 Leads (Filter: Kampagne X · Status Gefunden)");
    expect(exportScopeLabel(1, { status: "Gefunden" })).toBe("Der 1 Lead (Filter: Status Gefunden)");
  });
});
