"""Lead export of the Kundensuche: CSV/Excel/PDF content, paging through every page of the Lead-Tool, and the endpoint
(format check, filters, selection, file names). Nothing here touches the Lead-Tool or its data."""

from __future__ import annotations

import io
import json
from datetime import datetime
from types import SimpleNamespace
from typing import Any

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from jarvis.sales import export, service
from jarvis.sales.export import ExportLead, ExportMeta

from .conftest import CAMPAIGN_A, CAMPAIGN_B, LEAD_1, LEAD_2, campaigns_answer, lead_answer, lead_rows

WHEN = datetime(2026, 12, 11, 11, 46).astimezone()
META = ExportMeta(exported_at=WHEN, scope="Alle Leads", filter_text="Kampagne: Elektriker München")
MISSING = "99999999-9999-4999-8999-999999999999"


def lead(**kw: Any) -> ExportLead:
    base: dict[str, Any] = {
        "id": "id-1",
        "name": "Elektro Müller",
        "campaign": "Elektriker München",
        "status": "DISCOVERED",
        "status_label": "Gefunden",
    }
    return ExportLead(**{**base, **kw})


# ------------------------------------------------------------------ CSV
def test_csv_semicolon_bom_crlf_and_quoting() -> None:
    tricky = lead(
        name='Müller; "Strom" & Söhne',
        street="Straße 1\nHinterhof",
        email="info@mueller.example",
        score=78,
        priority="Hoch",
    )
    data = export.build_csv([tricky, lead(id="id-2", name="Zweite GmbH")])
    assert data.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM for German Excel
    text = data.decode("utf-8-sig")
    assert text.split("\r\n")[0] == ";".join(export.HEADERS)
    assert '"Müller; ""Strom"" & Söhne"' in text  # semicolon and quotes quoted, quotes doubled
    assert '"Straße 1\nHinterhof"' in text  # line break inside a field stays inside the quotes
    assert text.endswith("\r\n")
    import csv

    rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=";"))
    assert len(rows) == 3 and all(len(r) == len(export.HEADERS) for r in rows)
    assert rows[1][1] == 'Müller; "Strom" & Söhne' and rows[1][9] == "Straße 1\nHinterhof" and rows[1][4] == "78"


def test_csv_blocks_formulas_but_keeps_phone_numbers_and_numbers() -> None:
    row = export.build_csv([lead(name='=HYPERLINK("http://x")', phone="+49 89 123456", street="-12")]).decode(
        "utf-8-sig"
    )
    assert "'=HYPERLINK" in row
    assert ";+49 89 123456;" in row  # not mangled
    assert ";-12;" in row  # a plain number stays a number
    assert export.csv_safe("@SUM(A1)") == "'@SUM(A1)"
    assert export.csv_safe("+cmd|' /C calc'!A0").startswith("'")


def test_csv_empty_export_has_only_the_header() -> None:
    assert export.build_csv([]).decode("utf-8-sig") == ";".join(export.HEADERS) + "\r\n"


# ------------------------------------------------------------------ Excel
def test_xlsx_sheets_header_filter_links_and_crm_columns() -> None:
    leads = [
        lead(
            website="https://mueller.example",
            email="info@mueller.example",
            street="Hauptstraße 5",
            postcode="80331",
            city="München",
            score=78,
            priority="Hoch",
            evidence_summary="Kein HTTPS",
        ),
        lead(id="id-2", name="=SUM(1+1)", status="AWAITING_APPROVAL", status_label="Wartet auf Freigabe"),
        lead(id="id-3", name="Dritte", campaign="Kfz Augsburg", website="javascript:alert(1)"),
    ]
    wb = load_workbook(io.BytesIO(export.build_xlsx(leads, META)))
    assert wb.sheetnames == ["Leads", "Übersicht"]
    ws = wb["Leads"]
    headers = [c.value for c in ws[1]]
    assert headers[: len(export.HEADERS)] == list(export.HEADERS)
    assert headers[-3:] == ["Nächster Schritt", "Notiz", "Kontaktiert am"]
    assert all(c.font.bold for c in ws[1])
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref == f"A1:{chr(64 + len(headers))}4"
    assert ws.max_row == 4  # header + 3 leads
    col = {h: i + 1 for i, h in enumerate(headers)}
    assert ws.cell(2, col["Website"]).hyperlink.target == "https://mueller.example"
    assert ws.cell(2, col["E-Mail"]).hyperlink.target == "mailto:info@mueller.example"
    assert ws.cell(2, col["Google Maps"]).hyperlink.target.startswith("https://www.google.com/maps/search/")
    assert ws.cell(2, col["Score"]).value == 78
    assert (
        ws.cell(3, col["Firma"]).value == "=SUM(1+1)" and ws.cell(3, col["Firma"]).data_type == "s"
    )  # text, no formula
    assert ws.cell(4, col["Website"]).hyperlink is None  # only http(s) links are clickable
    assert all(ws.column_dimensions[c].width > 5 for c in "ABCDEF")

    ov = wb["Übersicht"]
    flat = [[c.value for c in r] for r in ov.iter_rows()]
    assert ["Anzahl Leads", 3] in flat and ["Exportiert am", "11.12.2026 11:46"] in flat
    assert ["Filter", "Kampagne: Elektriker München"] in flat
    assert ["Gefunden", 2] in flat and ["Wartet auf Freigabe", 1] in flat  # per status
    assert ["Elektriker München", 2] in flat and ["Kfz Augsburg", 1] in flat  # per campaign


def test_xlsx_with_no_leads_is_still_a_valid_workbook() -> None:
    wb = load_workbook(io.BytesIO(export.build_xlsx([], META)))
    assert wb["Leads"].max_row == 1 and wb["Übersicht"]["B6"].value == 0


# ------------------------------------------------------------------ PDF
def pdf_text(data: bytes) -> tuple[PdfReader, str]:
    reader = PdfReader(io.BytesIO(data))
    return reader, "\n".join(p.extract_text() for p in reader.pages)


def test_pdf_list_is_valid_with_umlauts_header_and_page_numbers() -> None:
    leads = [
        lead(id=f"id-{i}", name=f"Größe & Söhne Nr. {i}", city="Düsseldorf", score=50 + i % 40) for i in range(120)
    ]
    data = export.build_pdf(leads, META)
    assert data.startswith(b"%PDF-") and len(data) > 5000
    reader, text = pdf_text(data)
    assert len(reader.pages) > 1  # the table breaks across pages
    assert float(reader.pages[0].mediabox.width) > float(reader.pages[0].mediabox.height)  # landscape
    assert "Lead-Export" in text and "11.12.2026" in text and "120 Leads" in text
    assert "Kampagne: Elektriker München" in text
    assert "Größe & Söhne Nr. 0" in text and "Düsseldorf" in text
    assert f"Seite 1 von {len(reader.pages)}" in text and f"Seite {len(reader.pages)} von {len(reader.pages)}" in text
    assert text.count("Firma") == len(reader.pages)  # header row repeats on every page
    assert "Nr. 119" in text  # nothing cut off at the end


def test_pdf_single_lead_datasheet_has_all_sections() -> None:
    l1 = lead(
        name="Elektro Müller",
        email="info@mueller.example",
        street="Hauptstraße 5",
        postcode="80331",
        city="München",
        industry="Elektriker",
        score=78,
        priority="Hoch",
        score_version="v3",
        score_components=[{"label": "Chance", "value": 90, "weight": 40, "reason": "Website ohne HTTPS"}],
        evidence=[
            {
                "claim": "Die Website nutzt kein HTTPS.",
                "key": "website.https",
                "source": "http://m.example",
                "confidence": 0.9,
            }
        ],
        history=[{"at": "2026-11-12T10:00:00.000Z", "to": "Wartet auf Freigabe", "reason": "Entwurf fertig"}],
        detailed=True,
    )
    reader, text = pdf_text(export.build_pdf([l1], META))
    assert float(reader.pages[0].mediabox.width) < float(reader.pages[0].mediabox.height)  # portrait
    for needle in ("Elektro Müller", "Lead-Datenblatt", "Hauptstraße 5, 80331 München", "info@mueller.example", "Elektriker",
                   "78 von 100", "Chance 90/100", "Website ohne HTTPS", "Belege (1)", "Die Website nutzt kein HTTPS.",
                   "Verlauf", "Entwurf fertig", "Seite 1 von 1"):  # fmt: skip
        assert needle in text, needle


def test_pdf_datasheet_uses_german_dates_clickable_links_and_a_readable_recommendation() -> None:
    l1 = lead(
        name="Elektro Müller",
        website="https://mueller.example/a?b=1&c=2",
        street="Hauptstraße 5",
        city="München",
        campaign_date="2026-11-12",
        changed_at="2026-11-12",
        recommended_action="DISCARD",
        history=[{"at": "2026-11-12T10:00:00.000Z", "to": "Aussortiert", "reason": ""}],
        detailed=True,
    )
    reader, text = pdf_text(export.build_pdf([l1], META))
    assert "12.11.2026" in text and "12.11.2026 10:00" in text and "2026-11-12" not in text
    assert "Empfehlung des Lead-Tools: Aussortieren" in text and "DISCARD" not in text
    assert "Karte öffnen" in text and "https://www.google.com/maps/search/?api=1&query=" not in text  # no raw URL noise
    uris = [a.get_object()["/A"]["/URI"] for a in reader.pages[0].get("/Annots", [])]
    assert "https://mueller.example/a?b=1&c=2" in uris and any(
        u.startswith("https://www.google.com/maps/search/") for u in uris
    )


def test_de_date() -> None:
    assert export.de_date("2026-11-12T10:00:00.000Z") == "12.11.2026"
    assert export.de_date("2026-11-12T10:05:00Z", with_time=True) == "12.11.2026 10:05"
    assert export.de_date("2026-11-12", with_time=True) == "12.11.2026"
    assert export.de_date("gestern") == "gestern" and export.de_date("") == ""


def test_pdf_escapes_markup_in_data_and_handles_no_leads() -> None:
    _r, text = pdf_text(export.build_pdf([lead(name="<b>Fett</b> & <i>x</i>"), lead(id="2", name="B")], META))
    assert "<b>Fett</b> & <i>x</i>" in text
    _r, empty = pdf_text(export.build_pdf([], META))
    assert "Keine Leads für diesen Filter." in empty


def test_names_slug_and_disposition() -> None:
    assert export.slug("Müller & Söhne GmbH") == "mueller-soehne-gmbh"
    assert export.slug("   ", "lead") == "lead"
    assert export.filename([lead(), lead(id="2")], "xlsx", WHEN) == "leads_2026-12-11.xlsx"
    assert export.filename([lead(name="Strauß Elektro")], "pdf", WHEN) == "lead_strauss-elektro.pdf"
    assert export.content_disposition("lead_x.pdf").startswith('attachment; filename="lead_x.pdf"')


# ------------------------------------------------------------------ paging against the (fake) Lead-Tool
def big_lead_tool(sales: SimpleNamespace, n: int) -> list[dict[str, Any]]:
    """Makes the fake Lead-Tool hold n leads and deliver them in pages of the requested size."""
    rows = [
        {
            **lead_rows()[1],
            "id": f"{i:08d}-0000-4000-8000-000000000000",
            "name": f"Betrieb {i:04d}",
            "campaignId": CAMPAIGN_B,
        }
        for i in range(n)
    ]
    original = sales.fake.call

    async def call(name: str, args: dict[str, Any]) -> str:
        if name == "list_leads":
            sales.fake.calls.append((name, args))
            off, lim = args.get("offset", 0), args.get("limit", 50)
            page = rows[off : off + lim]
            return json.dumps(
                {"gesamt": n, "offset": off, "anzahl": len(page), "weitere": max(0, n - off - len(page)), "leads": page}
            )
        if name == "get_lead":
            sales.fake.calls.append((name, args))
            return json.dumps({**lead_answer(LEAD_2), "id": args["leadId"]})
        return await original(name, args)

    sales.fake.call = call
    return rows


async def test_export_pages_through_every_page(sales: SimpleNamespace) -> None:
    rows = big_lead_tool(sales, 450)
    r = await sales.client.get("/api/sales/leads/export", params={"format": "csv"})
    assert r.status_code == 200, r.text
    assert r.headers["x-lead-count"] == "450"
    lines = r.content.decode("utf-8-sig").split("\r\n")
    assert len(lines) == 450 + 2  # header, 450 leads, trailing newline
    assert {ln.split(";")[1] for ln in lines[1:-1]} == {x["name"] for x in rows}
    assert [a["offset"] for a in sales.fake.calls_of("list_leads")] == [0, 200, 400]  # three pages of 200, no cut-off


async def test_export_deduplicates_leads_that_move_between_pages(sales: SimpleNamespace) -> None:
    rows = big_lead_tool(sales, 5)
    original = sales.fake.call

    async def shifting(name: str, args: dict[str, Any]) -> str:
        out = await original(name, args)
        if name == "list_leads" and args["offset"] == 0:
            d = json.loads(out)
            d["leads"], d["weitere"] = rows[:3], 2
            return json.dumps(d)
        if name == "list_leads":
            d = json.loads(out)
            d["leads"] = rows[2:]  # the third lead moved: it comes twice
            d["weitere"] = 0
            return json.dumps(d)
        return out

    sales.fake.call = shifting
    r = await sales.client.get("/api/sales/leads/export", params={"format": "csv"})
    assert r.headers["x-lead-count"] == "5"


async def test_export_stops_when_the_lead_tool_returns_an_empty_page(sales: SimpleNamespace) -> None:
    big_lead_tool(sales, 3)
    original = sales.fake.call

    async def liar(name: str, args: dict[str, Any]) -> str:
        out = await original(name, args)
        if name == "list_leads":
            d = json.loads(out)
            d["weitere"] = 99  # claims more, delivers nothing on the next page
            return json.dumps(d)
        return out

    sales.fake.call = liar
    r = await sales.client.get("/api/sales/leads/export", params={"format": "csv"})
    assert r.status_code == 200 and r.headers["x-lead-count"] == "3"
    assert len(sales.fake.calls_of("list_leads")) == 2


# ------------------------------------------------------------------ endpoint
async def test_endpoint_formats_names_and_content_types(sales: SimpleNamespace) -> None:
    c = sales.client
    today = datetime.now().astimezone().strftime("%Y-%m-%d")
    for fmt, ctype in (("xlsx", "spreadsheetml.sheet"), ("csv", "text/csv"), ("pdf", "application/pdf")):
        r = await c.get("/api/sales/leads/export", params={"format": fmt})
        assert r.status_code == 200, r.text
        assert ctype in r.headers["content-type"]
        assert f'filename="leads_{today}.{fmt}"' in r.headers["content-disposition"]
        assert r.headers["x-lead-count"] == "2"
    xl = load_workbook(io.BytesIO((await c.get("/api/sales/leads/export", params={"format": "xlsx"})).content))
    assert xl["Leads"].max_row == 3
    assert PdfReader(io.BytesIO((await c.get("/api/sales/leads/export", params={"format": "pdf"})).content)).pages


async def test_endpoint_validates_format_and_ids(sales: SimpleNamespace) -> None:
    c = sales.client
    assert (await c.get("/api/sales/leads/export")).status_code == 422
    assert (await c.get("/api/sales/leads/export", params={"format": "docx"})).status_code == 422
    assert (await c.get("/api/sales/leads/export", params={"format": "csv", "status": "drop table"})).status_code == 422
    assert (await c.get("/api/sales/leads/export", params={"format": "csv", "campaign_id": "x"})).status_code == 422
    assert (await c.get("/api/sales/leads/export", params={"format": "csv", "lead_ids": "nope"})).status_code == 422
    assert (await c.post("/api/sales/leads/export", json={"format": "csv", "lead_ids": ["nope"]})).status_code == 422
    assert (await c.post("/api/sales/leads/export", json={"format": "txt"})).status_code == 422
    assert not sales.fake.calls_of("list_leads")  # rejected before anything was read


async def test_endpoint_filters_reach_the_lead_tool_and_show_in_the_file(sales: SimpleNamespace) -> None:
    r = await sales.client.get(
        "/api/sales/leads/export", params={"format": "xlsx", "campaign_id": CAMPAIGN_B, "status": "AWAITING_APPROVAL"}
    )
    assert r.status_code == 200 and r.headers["x-lead-count"] == "1"
    call = sales.fake.calls_of("list_leads")[0]
    assert call["campaignId"] == CAMPAIGN_B and call["status"] == "AWAITING_APPROVAL" and call["limit"] == 200
    ov = load_workbook(io.BytesIO(r.content))["Übersicht"]
    flat = [[c.value for c in row] for row in ov.iter_rows()]
    assert ["Filter", "Kampagne: Elektriker München · Status: Wartet auf Freigabe"] in flat


async def test_endpoint_selection_by_lead_ids_get_and_post(sales: SimpleNamespace) -> None:
    c = sales.client
    r = await c.get("/api/sales/leads/export", params={"format": "csv", "lead_ids": [LEAD_2]})
    assert r.headers["x-lead-count"] == "1" and "Licht & Strom Maier" in r.content.decode("utf-8-sig")
    assert "lead_licht-strom-maier.csv" in r.headers["content-disposition"]  # one lead: named after the company
    r = await c.post("/api/sales/leads/export", json={"format": "csv", "lead_ids": [LEAD_1, LEAD_2]})
    assert r.headers["x-lead-count"] == "2" and "leads_" in r.headers["content-disposition"]
    r = await c.post("/api/sales/leads/export", json={"format": "pdf", "lead_ids": [LEAD_1]})
    assert r.status_code == 200 and "lead_elektro-huber-gmbh.pdf" in r.headers["content-disposition"]
    _reader, text = pdf_text(r.content)
    assert "Elektro Huber GmbH" in text and "Die Website nutzt kein HTTPS." in text and "Entwurf fertig" in text
    r = await c.post("/api/sales/leads/export", json={"format": "csv", "lead_ids": [MISSING]})
    assert r.status_code == 404


async def test_single_lead_export_uses_the_lead_file(sales: SimpleNamespace) -> None:
    r = await sales.client.post("/api/sales/leads/export", json={"format": "xlsx", "lead_ids": [LEAD_1]})
    ws = load_workbook(io.BytesIO(r.content))["Leads"]
    headers = [c.value for c in ws[1]]
    row = {h: ws.cell(2, i + 1).value for i, h in enumerate(headers)}
    assert row["Branche"] == "Elektriker" and row["Belege (Kurzfassung)"] == "Die Website nutzt kein HTTPS."
    assert row["Score"] == 78 and row["Priorität"] == "A" and row["Zuletzt geändert"] == "2026-11-12"
    assert row["Kampagne vom"] == "2026-11-12" and row["Ort"] == "München" and row["PLZ"] == "80331"


async def test_large_exports_skip_lead_files_and_say_so(
    sales: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "EXPORT_DETAIL_MAX", 1)
    r = await sales.client.get("/api/sales/leads/export", params={"format": "xlsx"})
    assert r.status_code == 200
    assert not sales.fake.calls_of("get_lead")
    flat = [[c.value for c in row] for row in load_workbook(io.BytesIO(r.content))["Übersicht"].iter_rows()]
    assert any(row[0] == "Hinweis" and "nur bis 1 Leads" in str(row[1]) for row in flat)


async def test_export_survives_a_missing_lead_file_and_reports_it(sales: SimpleNamespace) -> None:
    original = sales.fake.call

    async def flaky(name: str, args: dict[str, Any]) -> str:
        if name == "get_lead" and args["leadId"] == LEAD_2:
            sales.fake.calls.append((name, args))
            raise service.ToolUserError("Lead nicht gefunden.")
        return await original(name, args)

    sales.fake.call = flaky
    r = await sales.client.get("/api/sales/leads/export", params={"format": "xlsx"})
    assert r.status_code == 200 and r.headers["x-lead-count"] == "2"
    flat = [[c.value for c in row] for row in load_workbook(io.BytesIO(r.content))["Übersicht"].iter_rows()]
    assert any(row[0] == "Hinweis" and "Zu 1 Leads fehlen" in str(row[1]) for row in flat)


async def test_export_errors_map_to_http_statuses(sales: SimpleNamespace) -> None:
    sales.fake.fail["list_leads"] = "Lead-Tool kaputt"
    assert (await sales.client.get("/api/sales/leads/export", params={"format": "csv"})).status_code == 502
    sales.fake.fail.clear()
    sales.fake.session = None
    assert (await sales.client.get("/api/sales/leads/export", params={"format": "csv"})).status_code == 503


async def test_export_does_not_shadow_or_break_the_lead_file_route(sales: SimpleNamespace) -> None:
    assert (await sales.client.get(f"/api/sales/leads/{LEAD_1}")).status_code == 200
    assert (await sales.client.get("/api/sales/leads", params={"limit": 1})).status_code == 200


def test_campaign_fixture_still_has_both_campaigns() -> None:  # guards the assumption the filter tests rely on
    assert {c["id"] for c in campaigns_answer()} == {CAMPAIGN_A, CAMPAIGN_B}
