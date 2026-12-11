"""Lead export of the Kundensuche: column mapping, CSV/Excel/PDF content, paging through every page of the Lead-Tool,
the three scopes (lead, campaign, all) plus selection, file names and the endpoint. Nothing here touches the Lead-Tool
or its data."""

from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from jarvis.sales import export, pdf_brand, service
from jarvis.sales.export import ExportLead, ExportMeta

from .conftest import CAMPAIGN_A, CAMPAIGN_B, LEAD_1, LEAD_2, campaigns_answer, lead_answer, lead_rows

WHEN = datetime(2026, 12, 11, 11, 46).astimezone()
META = ExportMeta(exported_at=WHEN, scope="Alle Leads", filter_text="Kampagne: Elektriker München", title="Alle Leads")
MISSING = "99999999-9999-4999-8999-999999999999"
TODAY = datetime.now().astimezone().strftime("%Y-%m-%d")


def lead(**kw: Any) -> ExportLead:
    base: dict[str, Any] = {
        "id": "id-1",
        "name": "Elektro Müller",
        "campaign": "Elektriker München",
        "status": "DISCOVERED",
        "status_label": "Gefunden",
    }
    return ExportLead(**{**base, **kw})


def col(name: str) -> int:
    return export.ALL_HEADERS.index(name)


# ------------------------------------------------------------------ column mapping
def test_headers_cover_the_required_columns_in_a_crm_friendly_order() -> None:
    required = ["Firma", "Kampagne", "Status", "Score", "Priorität", "Ansprechpartner", "E-Mail", "Telefon", "Website",
                "Straße", "PLZ", "Ort", "Branche", "Quelle", "Erstellt am", "Letzte Aktivität", "Lead-Akte"]  # fmt: skip
    for h in required:
        assert h in export.HEADERS, h
    assert export.HEADERS[0] == "Firma"
    assert export.ALL_HEADERS[-3:] == ("Nächster Schritt", "Notiz", "Kontaktiert am")
    assert len(export.row_of(lead())) == len(export.HEADERS)


def test_list_row_and_lead_file_map_to_the_right_columns() -> None:
    camps = {c["id"]: c for c in (_view(c) for c in campaigns_answer())}
    row = export.lead_from_row(lead_rows()[0], camps, "http://127.0.0.1:3100/")
    export.apply_detail(row, lead_answer(LEAD_1))
    values = dict(zip(export.HEADERS, export.row_of(row), strict=True))
    assert values["Firma"] == "Elektro Huber GmbH" and values["Kampagne"] == "Elektriker München"
    assert values["Status"] == "Wartet auf Freigabe" and values["Score"] == 78 and values["Priorität"] == "A"
    assert values["Ansprechpartner"] == ""  # the Lead-Tool stores none: nothing invented
    assert values["E-Mail"] == "info@elektro-huber.example" and values["Telefon"] == "+49 89 000000"
    assert values["Straße"] == "Hauptstraße 5" and values["PLZ"] == "80331" and values["Ort"] == "München"
    assert values["Branche"] == "Elektriker" and values["Quelle"] == "OpenStreetMap, Google Maps"
    assert isinstance(values["Erstellt am"], datetime)  # history entry without previous status
    assert values["Erstellt am"] == datetime.fromisoformat("2026-11-12T09:00:00+00:00").astimezone().replace(
        tzinfo=None
    )
    assert values["Letzte Aktivität"] == datetime.fromisoformat("2026-11-12T10:00:00+00:00").astimezone().replace(
        tzinfo=None
    )
    assert values["Kampagne vom"] == date(2026, 11, 12)
    assert values["Lead-Akte"] == f"http://127.0.0.1:3100/leads/{LEAD_1}"
    assert values["Belege (Kurzfassung)"] == "Die Website nutzt kein HTTPS."
    assert row.draft_subject == "Ihre Website" and row.draft_channel == "E-Mail"


def _view(raw: dict[str, Any]) -> dict[str, Any]:
    from jarvis.sales import views

    return views.campaign(raw)


def test_sort_groups_by_campaign_then_best_score() -> None:
    leads = [
        lead(id="1", name="B", campaign="Kfz", score=10),
        lead(id="2", name="A", campaign="Elektro", score=None),
        lead(id="3", name="C", campaign="Elektro", score=90),
        lead(id="4", name="D", campaign="Elektro", score=90),
    ]
    assert [x.id for x in export.sort_leads(leads)] == ["3", "4", "2", "1"]


# ------------------------------------------------------------------ CSV
def test_csv_semicolon_bom_crlf_quoting_and_umlauts() -> None:
    tricky = lead(
        name='Müller; "Strom" & Söhne',
        street="Straße 1\nHinterhof",
        city="Düsseldorf",
        email="info@mueller.example",
        score=78,
        priority="Hoch",
    )
    data = export.build_csv([tricky, lead(id="id-2", name="Zweite GmbH")])
    assert data.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM for German Excel
    text = data.decode("utf-8-sig")
    assert text.split("\r\n")[0] == ";".join(export.ALL_HEADERS)
    assert '"Müller; ""Strom"" & Söhne"' in text  # semicolon and quotes quoted, quotes doubled
    assert '"Straße 1\nHinterhof"' in text  # line break inside a field stays inside the quotes
    assert "Düsseldorf" in text and "Straße" in text  # umlauts and ß as UTF-8, not mangled
    assert text.endswith("\r\n")
    rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=";"))
    assert len(rows) == 3 and all(len(r) == len(export.ALL_HEADERS) for r in rows)
    assert rows[1][col("Firma")] == 'Müller; "Strom" & Söhne'
    assert rows[1][col("Straße")] == "Straße 1\nHinterhof" and rows[1][col("Score")] == "78"


def test_csv_dates_are_german_and_formulas_are_blocked() -> None:
    row = export.build_csv(
        [lead(name='=HYPERLINK("http://x")', phone="+49 89 123456", street="-12", campaign_date="2026-11-12")]
    ).decode("utf-8-sig")
    assert "'=HYPERLINK" in row
    assert ";+49 89 123456;" in row  # not mangled
    assert ";-12;" in row  # a plain number stays a number
    assert ";12.11.2026;" in row
    assert export.csv_safe("@SUM(A1)") == "'@SUM(A1)"
    assert export.csv_safe("+cmd|' /C calc'!A0").startswith("'")


def test_csv_without_leads_has_only_the_header() -> None:
    assert export.build_csv([]).decode("utf-8-sig") == ";".join(export.ALL_HEADERS) + "\r\n"


# ------------------------------------------------------------------ Excel
def test_xlsx_header_filter_freeze_links_dates_and_crm_columns() -> None:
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
            created_at="2026-11-12T09:00:00.000Z",
            last_activity="2026-11-13T15:30:00.000Z",
            campaign_date="2026-11-12",
            lead_url="http://127.0.0.1:3100/leads/id-1",
        ),
        lead(id="id-2", name="=SUM(1+1)", status="AWAITING_APPROVAL", status_label="Wartet auf Freigabe"),
        lead(id="id-3", name="Dritte", campaign="Kfz Augsburg", website="javascript:alert(1)"),
    ]
    wb = load_workbook(io.BytesIO(export.build_xlsx(leads, META)))
    assert wb.sheetnames == ["Leads", "Übersicht"]
    ws = wb["Leads"]
    headers = [c.value for c in ws[1]]
    assert headers == list(export.ALL_HEADERS)
    assert all(c.font.bold for c in ws[1])
    assert ws[1][0].fill.fgColor.rgb.endswith("121211")  # PJE ink
    assert ws.freeze_panes == "B2"  # header row and company column fixed
    last = ws.cell(1, len(headers)).column_letter
    assert ws.auto_filter.ref == f"A1:{last}4"
    assert ws.max_row == 4  # header + 3 leads
    c = {h: i + 1 for i, h in enumerate(headers)}
    assert ws.cell(2, c["Website"]).hyperlink.target == "https://mueller.example"
    assert ws.cell(2, c["E-Mail"]).hyperlink.target == "mailto:info@mueller.example"
    assert ws.cell(2, c["Google Maps"]).hyperlink.target.startswith("https://www.google.com/maps/search/")
    assert ws.cell(2, c["Lead-Akte"]).hyperlink.target == "http://127.0.0.1:3100/leads/id-1"
    assert ws.cell(2, c["Score"]).value == 78
    created = ws.cell(2, c["Erstellt am"])
    assert isinstance(created.value, datetime) and created.number_format == "DD.MM.YYYY HH:MM"  # a real date
    assert ws.cell(2, c["Kampagne vom"]).value == datetime(2026, 11, 12)
    assert ws.cell(2, c["Kampagne vom"]).number_format == "DD.MM.YYYY"
    assert ws.cell(3, c["Kontaktiert am"]).number_format == "DD.MM.YYYY"  # typed CRM dates stay dates
    assert ws.cell(3, c["Firma"]).value == "=SUM(1+1)" and ws.cell(3, c["Firma"]).data_type == "s"  # no formula
    assert ws.cell(4, c["Website"]).hyperlink is None  # only http(s) links are clickable
    assert ws.column_dimensions["A"].width >= 30 and ws.column_dimensions["D"].width < 12  # Firma wide, Score narrow

    ov = wb["Übersicht"]
    flat = [[x.value for x in r] for r in ov.iter_rows()]
    assert ov["A1"].value == "PJE Systems · Lead-Export"
    assert ["Anzahl Leads", 3] in flat and ["Exportiert am", "11.12.2026 11:46"] in flat
    assert ["Filter", "Kampagne: Elektriker München"] in flat
    assert ["Gefunden", 2] in flat and ["Wartet auf Freigabe", 1] in flat  # per status
    assert ["Elektriker München", 2] in flat and ["Kfz Augsburg", 1] in flat  # per campaign


# ------------------------------------------------------------------ PDF
def pdf_text(data: bytes) -> tuple[PdfReader, list[str]]:
    reader = PdfReader(io.BytesIO(data))
    return reader, [p.extract_text() for p in reader.pages]


def page_has_logo(page: Any) -> bool:
    """The vector word mark is one even-odd filled path of ~1,000 line segments; nothing else on a page comes close."""
    import re

    content = page.get_contents().get_data()
    return b"f*" in content and len(re.findall(rb"[\d.]+ [\d.]+ l\b", content)) > 800


def test_pdf_list_multipage_with_logo_footer_and_header_on_every_page() -> None:
    leads = [
        lead(id=f"id-{i}", name=f"Größe & Söhne Nr. {i}", city="Düsseldorf", score=50 + i % 40) for i in range(120)
    ]
    data = export.build_pdf(leads, META)
    assert data.startswith(b"%PDF-") and len(data) > 5000
    reader, pages = pdf_text(data)
    n = len(reader.pages)
    assert n > 2  # the table breaks across pages
    assert float(reader.pages[0].mediabox.width) > float(reader.pages[0].mediabox.height)  # landscape A4
    for i, (page, text) in enumerate(zip(reader.pages, pages, strict=True), start=1):
        assert page_has_logo(page), f"logo missing on page {i}"
        assert "PJE Systems" in text and f"Seite {i} von {n}" in text, i  # footer on every page
        assert "LEAD-EXPORT" in text and "11.12.2026" in text, i  # header line on every page
        assert "Firma" in text and "Website" in text, i  # table header repeats
    full = "\n".join(pages)
    assert "Alle Leads" in full and "120" in full and "Kampagne: Elektriker München" in full
    assert "Größe & Söhne Nr. 0" in full and "Düsseldorf" in full  # umlauts survive
    assert "Nr. 119" in full  # nothing cut off at the end
    assert "Gefunden" in full and "100 %" in full  # status summary


def test_pdf_rows_are_never_cut_and_long_text_wraps() -> None:
    long = "Sehr lange Firmenbezeichnung mit vielen Wörtern und Zusätzen GmbH & Co. KG " * 3
    leads = [lead(id=f"id-{i}", name=f"{long}{i}", website=f"https://www.{'x' * 60}-{i}.example/") for i in range(60)]
    reader, pages = pdf_text(export.build_pdf(leads, META))
    full = "\n".join(pages)
    for i in range(60):  # every company's last word is on some page, so no row was dropped or clipped
        assert f"KG {i}" in full.replace("\n", " "), i
    assert len(reader.pages) > 3


def test_pdf_campaign_scope_leaves_out_the_repeated_campaign_column() -> None:
    meta = ExportMeta(
        exported_at=WHEN,
        scope="Kampagne Elektriker München",
        kind="campaign",
        title="Kampagne Elektriker München",
        campaign_line="Elektriker · München · gestartet am 12.11.2026",
    )
    _r, pages = pdf_text(export.build_pdf([lead(), lead(id="2", name="Zwei")], meta))
    first = pages[0]
    assert "Kampagne Elektriker München" in first and "gestartet am 12.11.2026" in first
    table_header = first[first.index("Firma") :]
    assert "Kampagne" not in table_header.split("\n")[0]


def test_pdf_single_lead_file_has_all_sections_and_the_frame() -> None:
    l1 = lead(
        name="Elektro Müller",
        email="info@mueller.example",
        street="Hauptstraße 5",
        postcode="80331",
        city="München",
        industry="Elektriker",
        sources="OpenStreetMap",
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
        created_at="2026-11-12T09:00:00.000Z",
        draft_subject="Ihre Website",
        draft_body="Guten Tag …",
        detailed=True,
    )
    meta = ExportMeta(exported_at=WHEN, scope="Einzelner Lead", kind="lead", title="Elektro Müller")
    reader, pages = pdf_text(export.build_pdf([l1], meta))
    text = "\n".join(pages)
    assert float(reader.pages[0].mediabox.width) < float(reader.pages[0].mediabox.height)  # portrait
    for needle in ("Elektro Müller", "LEAD-AKTE", "Hauptstraße 5, 80331 München", "info@mueller.example", "Elektriker",
                   "78", "/ 100", "Chance", "Website ohne HTTPS", "Belege (1)", "Die Website nutzt kein HTTPS.",
                   "90 %", "Verlauf", "Entwurf fertig", "Ihre Website", "Quelle", "OpenStreetMap", "Erstellt am",
                   "Seite 1 von"):  # fmt: skip
        assert needle in text, needle
    assert all(page_has_logo(p) for p in reader.pages)


def test_pdf_lead_file_uses_german_dates_clickable_links_and_a_readable_recommendation() -> None:
    l1 = lead(
        name="Elektro Müller",
        website="https://mueller.example/a?b=1&c=2",
        street="Hauptstraße 5",
        city="München",
        campaign_date="2026-11-12",
        last_activity="2026-11-12T10:00:00.000Z",
        recommended_action="DISCARD",
        history=[{"at": "2026-11-12T10:00:00", "to": "Aussortiert", "reason": ""}],
        detailed=True,
    )
    meta = ExportMeta(exported_at=WHEN, scope="Einzelner Lead", kind="lead")
    reader, pages = pdf_text(export.build_pdf([l1], meta))
    text = "\n".join(pages)
    assert "12.11.2026" in text and "12.11.2026 10:00" in text and "2026-11-12" not in text
    assert "Empfehlung des Lead-Tools: Aussortieren" in text and "DISCARD" not in text
    assert "Karte öffnen" in text and "https://www.google.com/maps/search/?api=1&query=" not in text
    uris = [a.get_object()["/A"]["/URI"] for p in reader.pages for a in p.get("/Annots", [])]
    assert "https://mueller.example/a?b=1&c=2" in uris
    assert any(u.startswith("https://www.google.com/maps/search/") for u in uris)


def test_pdf_escapes_markup_in_data() -> None:
    _r, pages = pdf_text(export.build_pdf([lead(name="<b>Fett</b> & <i>x</i>"), lead(id="2", name="B")], META))
    assert "<b>Fett</b> & <i>x</i>" in "\n".join(pages)


def test_pdf_without_the_logo_file_falls_back_to_the_brand_name(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    monkeypatch.setattr(pdf_brand, "LOGO_SVG", tmp_path / "fehlt.svg")
    pdf_brand.logo.cache_clear()
    try:
        reader, pages = pdf_text(export.build_pdf([lead(), lead(id="2")], META))
        assert all(t.count("PJE Systems") >= 2 for t in pages)  # name in the header and in the footer
        assert not page_has_logo(reader.pages[0])
    finally:
        pdf_brand.logo.cache_clear()


def test_logo_asset_is_the_real_word_mark() -> None:
    mark = pdf_brand.logo()
    assert mark is not None and (mark.width, mark.height) == (807, 308)
    assert len(mark.loops) >= 10  # P, J, E with counters plus S Y S T E M S
    assert pdf_brand.fonts().branded  # Archivo and Geist Mono are bundled


def test_parse_path_handles_absolute_relative_and_axis_commands() -> None:
    loops = pdf_brand.parse_path("M0 0L10 0L10 10Z m20 0 h5 v5 h-5 z")
    assert loops == [[(0, 0), (10, 0), (10, 10)], [(20, 0), (25, 0), (25, 5), (20, 5)]]
    with pytest.raises(ValueError):
        pdf_brand.parse_path("M0 0 C 1 1 2 2 3 3 Z")


def test_de_date() -> None:
    assert export.de_date("2026-11-12T10:00:00.000Z") == "12.11.2026"
    assert export.de_date("2026-11-12T10:05:00", with_time=True) == "12.11.2026 10:05"
    assert export.de_date("2026-11-12", with_time=True) == "12.11.2026"
    assert export.de_date("gestern") == "gestern" and export.de_date("") == ""


# ------------------------------------------------------------------ names
def test_file_names_per_scope() -> None:
    m = lambda **kw: ExportMeta(exported_at=WHEN, scope="x", **kw)  # noqa: E731
    assert export.slug("Müller & Söhne GmbH") == "mueller-soehne-gmbh"
    assert export.slug("   ", "lead") == "lead"
    two = [lead(), lead(id="2")]
    assert export.filename(two, "xlsx", m(kind="all")) == "leads_alle_2026-12-11.xlsx"
    assert export.filename(two, "pdf", m(kind="all", status_label="Gefunden")) == "leads_alle_gefunden_2026-12-11.pdf"
    assert (
        export.filename(two, "csv", m(kind="campaign", campaign_name="Elektriker München"))
        == "leads_elektriker-muenchen_2026-12-11.csv"
    )
    assert (
        export.filename([lead(name="Strauß Elektro")], "pdf", m(kind="lead")) == "lead_strauss-elektro_2026-12-11.pdf"
    )
    assert export.filename(two, "xlsx", m(kind="selection")) == "leads_auswahl_2026-12-11.xlsx"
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


async def test_export_pages_through_every_page_beyond_200(sales: SimpleNamespace) -> None:
    rows = big_lead_tool(sales, 450)
    r = await sales.client.get("/api/sales/leads/export", params={"format": "csv", "scope": "all"})
    assert r.status_code == 200, r.text
    assert r.headers["x-lead-count"] == "450"
    lines = r.content.decode("utf-8-sig").split("\r\n")
    assert len(lines) == 450 + 2  # header, 450 leads, trailing newline
    assert {ln.split(";")[0] for ln in lines[1:-1]} == {x["name"] for x in rows}
    assert [a["offset"] for a in sales.fake.calls_of("list_leads")] == [0, 200, 400]  # three pages of 200, no cut-off
    assert len(sales.fake.calls_of("get_lead")) == 450  # every lead file for dates and evidence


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


# ------------------------------------------------------------------ the three scopes
async def test_scope_all_exports_every_campaign(sales: SimpleNamespace) -> None:
    c = sales.client
    for fmt, ctype in (("xlsx", "spreadsheetml.sheet"), ("csv", "text/csv"), ("pdf", "application/pdf")):
        r = await c.get("/api/sales/leads/export", params={"format": fmt, "scope": "all"})
        assert r.status_code == 200, r.text
        assert ctype in r.headers["content-type"]
        assert f'filename="leads_alle_{TODAY}.{fmt}"' in r.headers["content-disposition"]
        assert r.headers["x-lead-count"] == "2" and r.headers["cache-control"] == "no-store"
    assert all("campaignId" not in a for a in sales.fake.calls_of("list_leads"))
    xl = load_workbook(io.BytesIO((await c.get("/api/sales/leads/export", params={"format": "xlsx"})).content))
    assert xl["Leads"].max_row == 3


async def test_scope_all_with_status_filter_names_and_states_the_filter(sales: SimpleNamespace) -> None:
    r = await sales.client.get(
        "/api/sales/leads/export", params={"format": "pdf", "scope": "all", "status": "AWAITING_APPROVAL"}
    )
    assert r.status_code == 200 and r.headers["x-lead-count"] == "1"
    assert f"leads_alle_wartet-auf-freigabe_{TODAY}.pdf" in r.headers["content-disposition"]
    assert sales.fake.calls_of("list_leads")[0]["status"] == "AWAITING_APPROVAL"
    _reader, pages = pdf_text(r.content)
    assert "Filter: Status: Wartet auf Freigabe" in pages[0]


async def test_scope_campaign_exports_only_that_campaign(sales: SimpleNamespace) -> None:
    r = await sales.client.get(
        "/api/sales/leads/export", params={"format": "xlsx", "scope": "campaign", "id": CAMPAIGN_B}
    )
    assert r.status_code == 200, r.text
    assert f"leads_elektriker-muenchen_{TODAY}.xlsx" in r.headers["content-disposition"]
    call = sales.fake.calls_of("list_leads")[0]
    assert call["campaignId"] == CAMPAIGN_B and call["limit"] == 200
    wb = load_workbook(io.BytesIO(r.content))
    flat = [[c.value for c in row] for row in wb["Übersicht"].iter_rows()]
    assert ["Umfang", "Kampagne Elektriker München"] in flat
    assert any(row[0] == "Kampagne" and "München" in str(row[1]) for row in flat)
    r = await sales.client.get(
        "/api/sales/leads/export", params={"format": "pdf", "scope": "campaign", "id": CAMPAIGN_B}
    )
    _reader, pages = pdf_text(r.content)
    assert "Kampagne Elektriker München" in pages[0] and "OpenStreetMap, Google Maps" in pages[0]


async def test_scope_campaign_needs_an_id(sales: SimpleNamespace) -> None:
    r = await sales.client.get("/api/sales/leads/export", params={"format": "csv", "scope": "campaign"})
    assert r.status_code == 422 and "Kampagnen-ID" in r.json()["detail"]


async def test_scope_lead_reads_only_the_lead_file(sales: SimpleNamespace) -> None:
    r = await sales.client.get("/api/sales/leads/export", params={"format": "pdf", "scope": "lead", "id": LEAD_1})
    assert r.status_code == 200, r.text
    assert f"lead_elektro-huber-gmbh_{TODAY}.pdf" in r.headers["content-disposition"]
    assert not sales.fake.calls_of("list_leads")  # no paging for a single lead
    _reader, pages = pdf_text(r.content)
    text = "\n".join(pages)
    for needle in ("Elektro Huber GmbH", "LEAD-AKTE", "Die Website nutzt kein HTTPS.", "Entwurf fertig", "Ihre Website",
                   "OpenStreetMap, Google Maps", "Im Lead-Tool öffnen"):  # fmt: skip
        assert needle in text, needle
    r = await sales.client.get("/api/sales/leads/export", params={"format": "xlsx", "scope": "lead", "id": LEAD_1})
    ws = load_workbook(io.BytesIO(r.content))["Leads"]
    row = {h.value: ws.cell(2, i + 1).value for i, h in enumerate(ws[1])}
    assert row["Firma"] == "Elektro Huber GmbH" and row["Branche"] == "Elektriker" and row["Score"] == 78
    assert row["Ort"] == "München" and row["PLZ"] == "80331" and row["Kampagne vom"] == datetime(2026, 11, 12)
    assert isinstance(row["Erstellt am"], datetime) and isinstance(row["Letzte Aktivität"], datetime)
    assert ws.max_row == 2


async def test_scope_lead_unknown_or_without_id(sales: SimpleNamespace) -> None:
    c = sales.client
    assert (await c.get("/api/sales/leads/export", params={"format": "csv", "scope": "lead"})).status_code == 422
    r = await c.get("/api/sales/leads/export", params={"format": "csv", "scope": "lead", "id": MISSING})
    assert r.status_code == 404


async def test_empty_export_is_reported_instead_of_an_empty_file(sales: SimpleNamespace) -> None:
    big_lead_tool(sales, 0)
    r = await sales.client.get("/api/sales/leads/export", params={"format": "xlsx", "scope": "all"})
    assert r.status_code == 404 and "nichts zu exportieren" in r.json()["detail"]
    r = await sales.client.get(
        "/api/sales/leads/export",
        params={"format": "pdf", "scope": "campaign", "id": CAMPAIGN_A, "status": "CONTACTED"},
    )
    assert r.status_code == 404 and "Kontaktiert" in r.json()["detail"]


# ------------------------------------------------------------------ endpoint
async def test_endpoint_validates_format_scope_and_ids(sales: SimpleNamespace) -> None:
    c = sales.client
    assert (await c.get("/api/sales/leads/export")).status_code == 422
    assert (await c.get("/api/sales/leads/export", params={"format": "docx"})).status_code == 422
    assert (await c.get("/api/sales/leads/export", params={"format": "csv", "scope": "everything"})).status_code == 422
    assert (
        await c.get("/api/sales/leads/export", params={"format": "csv", "scope": "lead", "id": "x"})
    ).status_code == 422
    assert (await c.get("/api/sales/leads/export", params={"format": "csv", "status": "drop table"})).status_code == 422
    assert (await c.get("/api/sales/leads/export", params={"format": "csv", "campaign_id": "x"})).status_code == 422
    assert (await c.get("/api/sales/leads/export", params={"format": "csv", "lead_ids": "nope"})).status_code == 422
    assert (await c.post("/api/sales/leads/export", json={"format": "csv", "lead_ids": ["nope"]})).status_code == 422
    assert (await c.post("/api/sales/leads/export", json={"format": "txt"})).status_code == 422
    assert not sales.fake.calls_of("list_leads")  # rejected before anything was read


async def test_legacy_filter_parameters_still_work(sales: SimpleNamespace) -> None:
    r = await sales.client.get(
        "/api/sales/leads/export", params={"format": "xlsx", "campaign_id": CAMPAIGN_B, "status": "AWAITING_APPROVAL"}
    )
    assert r.status_code == 200 and r.headers["x-lead-count"] == "1"
    call = sales.fake.calls_of("list_leads")[0]
    assert call["campaignId"] == CAMPAIGN_B and call["status"] == "AWAITING_APPROVAL"
    assert f"leads_elektriker-muenchen_wartet-auf-freigabe_{TODAY}.xlsx" in r.headers["content-disposition"]


async def test_selection_by_lead_ids_get_and_post(sales: SimpleNamespace) -> None:
    c = sales.client
    r = await c.get("/api/sales/leads/export", params={"format": "csv", "lead_ids": [LEAD_2]})
    assert r.headers["x-lead-count"] == "1" and "Licht & Strom Maier" in r.content.decode("utf-8-sig")
    assert f"lead_licht-strom-maier_{TODAY}.csv" in r.headers["content-disposition"]  # one lead: the company
    r = await c.post("/api/sales/leads/export", json={"format": "csv", "lead_ids": [LEAD_1, LEAD_2]})
    assert r.headers["x-lead-count"] == "2" and f"leads_auswahl_{TODAY}.csv" in r.headers["content-disposition"]
    r = await c.post("/api/sales/leads/export", json={"format": "pdf", "scope": "selection", "lead_ids": [LEAD_1]})
    assert r.status_code == 200 and "lead_elektro-huber-gmbh" in r.headers["content-disposition"]
    r = await c.post("/api/sales/leads/export", json={"format": "csv", "lead_ids": [MISSING]})
    assert r.status_code == 404
    r = await c.post("/api/sales/leads/export", json={"format": "csv", "scope": "selection"})
    assert r.status_code == 422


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


async def test_campaigns_outside_the_newest_50_are_looked_up(sales: SimpleNamespace) -> None:
    original = sales.fake.call

    async def short_list(name: str, args: dict[str, Any]) -> str:
        if name == "list_campaigns":
            sales.fake.calls.append((name, args))
            return json.dumps([c for c in campaigns_answer() if c["id"] != CAMPAIGN_B])  # B fell off the list
        return await original(name, args)

    sales.fake.call = short_list
    r = await sales.client.get("/api/sales/leads/export", params={"format": "csv", "scope": "all"})
    assert r.status_code == 200
    assert [a["campaignId"] for a in sales.fake.calls_of("get_campaign")] == [CAMPAIGN_B]
    assert "OpenStreetMap, Google Maps" in r.content.decode("utf-8-sig")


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
