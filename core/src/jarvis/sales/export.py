"""Lead export of the Kundensuche: CSV, Excel and PDF built from the Lead-Tool's own MCP answers.

Pure functions, no I/O: ``SalesService.export_bundle`` fetches (all pages, filters, details) and hands the raw answers
in. Nothing here is copied from the Lead-Tool's queries; the column set mirrors the Lead-Tool's own CSV export
(``apps/mcp/src/export.ts``: semicolon, UTF-8 with BOM, CRLF, formula guard) and adds what Jarvis can derive.

Fields the Lead-Tool does not deliver stay empty instead of being invented: it stores no contact person, and its lead
list has neither an industry nor a change date (those come from the campaign and, where fetched, the lead file).
The Google Maps column is a search link built from name and address, not a stored place link.
"""

from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import quote_plus
from xml.sax.saxutils import escape as xml_escape

from jarvis.sales import views

FORMATS = {
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"),
    "csv": ("text/csv; charset=utf-8", "csv"),
    "pdf": ("application/pdf", "pdf"),
}
PRIORITY_LABELS = {"HIGH": "Hoch", "MEDIUM": "Mittel", "LOW": "Niedrig"}
ACTION_LABELS = {"OUTREACH": "Ansprechen", "NURTURE": "Beobachten, später ansprechen", "DISCARD": "Aussortieren"}
EVIDENCE_IN_SUMMARY = 3
CRM_COLUMNS = ("Nächster Schritt", "Notiz", "Kontaktiert am")


# --------------------------------------------------------------------------- data
@dataclass
class ExportLead:
    id: str
    name: str = ""
    campaign: str = ""
    campaign_date: str = ""
    industry: str = ""
    status: str = ""
    status_label: str = ""
    score: int | None = None
    priority: str = ""
    email: str = ""
    phone: str = ""
    website: str = ""
    street: str = ""
    postcode: str = ""
    city: str = ""
    last_error: str = ""
    changed_at: str = ""
    evidence_summary: str = ""
    # lead file only (get_lead): kept for the single-lead datasheet
    score_version: str = ""
    score_components: list[dict[str, Any]] = field(default_factory=list)
    score_disqualifiers: list[str] = field(default_factory=list)
    recommended_action: str = ""
    evidence: list[dict[str, Any]] = field(default_factory=list)
    history: list[dict[str, str]] = field(default_factory=list)
    detailed: bool = False

    @property
    def address(self) -> str:
        return ", ".join(p for p in (self.street, " ".join(x for x in (self.postcode, self.city) if x)) if p)

    @property
    def maps_url(self) -> str:
        """A Google Maps search for name and address. Empty when there is nothing to search for."""
        if not self.name or not (self.street or self.city):
            return ""
        return "https://www.google.com/maps/search/?api=1&query=" + quote_plus(f"{self.name}, {self.address}")


@dataclass
class ExportMeta:
    exported_at: datetime
    scope: str  # "Alle Leads", "Auswahl (3 Leads)" …
    filter_text: str = ""  # "Kampagne: X · Status: Y" or ""
    note: str = ""  # something the reader must know (e.g. details skipped)


def _s(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _d(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _l(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def de_date(iso: str, with_time: bool = False) -> str:
    """'2026-11-12T10:00:00.000Z' → '12.11.2026' (or '12.11.2026 10:00'); anything unparseable is returned as is."""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?", iso)
    if not m:
        return iso
    y, mo, d, hh, mm = m.groups()
    return f"{d}.{mo}.{y}" + (f" {hh}:{mm}" if with_time and hh else "")


def priority_label(value: Any) -> str:
    return PRIORITY_LABELS.get(_s(value).upper(), _s(value))


def lead_from_row(raw: Any, campaigns: dict[str, dict[str, Any]]) -> ExportLead:
    """One entry of the Lead-Tool's ``list_leads`` answer (German keys) plus its campaign's industry and date."""
    r = _d(raw)
    addr = _d(r.get("address"))
    camp = campaigns.get(_s(r.get("campaignId")), {})
    status = _s(r.get("status"))
    score = r.get("score")
    return ExportLead(
        id=_s(r.get("id")),
        name=_s(r.get("name")),
        campaign=_s(r.get("campaignName")) or _s(camp.get("name")),
        campaign_date=_s(camp.get("created_at"))[:10],
        industry=_s(camp.get("industry")),
        status=status,
        status_label=views.status_label(status) if status else "",
        score=score if isinstance(score, int) and not isinstance(score, bool) else None,
        priority=priority_label(r.get("priorität")),
        email=_s(r.get("email")),
        phone=_s(r.get("phone")),
        website=_s(r.get("website")),
        street=" ".join(_s(addr.get(k)) for k in ("street", "houseNumber") if addr.get(k)),
        postcode=_s(addr.get("postcode")),
        city=_s(addr.get("city")),
        last_error=views.scrub(_s(r.get("lastError"))),
    )


def evidence_summary(evidence: list[dict[str, Any]], limit: int = EVIDENCE_IN_SUMMARY) -> str:
    claims = [_s(e.get("claim")) for e in evidence if _s(e.get("claim"))]
    out = " | ".join(claims[:limit])
    return out + (f" | … (+{len(claims) - limit})" if len(claims) > limit else "")


def apply_detail(lead: ExportLead, raw: Any) -> None:
    """Merges the Lead-Tool's ``get_lead`` answer (lead file) into the lead."""
    r = _d(raw)
    company = _d(r.get("firma"))
    score = _d(r.get("score"))
    details = _d(score.get("details"))
    lead.industry = _s(company.get("branche")) or lead.industry
    lead.status = _s(r.get("status")) or lead.status
    lead.status_label = views.status_label(lead.status) if lead.status else lead.status_label
    if score:
        lead.score = score["wert"] if isinstance(score.get("wert"), int) else lead.score
        lead.priority = priority_label(score.get("priorität")) or lead.priority
        lead.score_version = _s(score.get("version"))
    lead.score_components = [
        {"label": _s(c.get("label")), "value": c.get("value"), "weight": c.get("weight"), "reason": _s(c.get("reason"))}
        for c in map(_d, _l(details.get("components")))
    ]
    lead.score_disqualifiers = [
        _s(x.get("reason")) for x in map(_d, _l(details.get("disqualifiers"))) if x.get("reason")
    ]
    lead.recommended_action = _s(details.get("recommendedAction"))
    lead.evidence = [
        {
            "claim": _s(e.get("aussage")),
            "key": _s(e.get("schlüssel")),
            "source": _s(e.get("quelle")),
            "confidence": e.get("sicherheit"),
        }
        for e in map(_d, _l(r.get("belege")))
    ]
    lead.evidence_summary = evidence_summary([{"claim": e["claim"]} for e in lead.evidence])
    lead.history = [
        {
            "at": _s(h.get("am")),
            "to": views.status_label(_s(h.get("nach"))) if h.get("nach") else "",
            "reason": _s(h.get("grund")),
        }
        for h in map(_d, _l(r.get("verlauf")))
    ]
    lead.changed_at = lead.history[0]["at"][:10] if lead.history else ""
    lead.last_error = views.scrub(_s(r.get("letzterFehler"))) or lead.last_error
    lead.detailed = True


# --------------------------------------------------------------------------- names
def slug(text: str, fallback: str = "lead") -> str:
    """ASCII file-name part: umlauts become ae/oe/ue/ss, everything else non-alphanumeric a single hyphen."""
    t = text.strip().lower()
    for src, dst in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        t = t.replace(src, dst)
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:60].strip("-")
    return t or fallback


def filename(leads: list[ExportLead], fmt: str, when: datetime) -> str:
    ext = FORMATS[fmt][1]
    if len(leads) == 1:
        return f"lead_{slug(leads[0].name)}.{ext}"
    return f"leads_{when.strftime('%Y-%m-%d')}.{ext}"


def content_disposition(name: str) -> str:
    return f"attachment; filename=\"{name}\"; filename*=UTF-8''{quote_plus(name)}"


# --------------------------------------------------------------------------- tabular layout shared by CSV and Excel
HEADERS = (
    "Kampagne",
    "Firma",
    "Branche",
    "Status",
    "Score",
    "Priorität",
    "E-Mail",
    "Telefon",
    "Website",
    "Straße",
    "PLZ",
    "Ort",
    "Google Maps",
    "Kampagne vom",
    "Zuletzt geändert",
    "Belege (Kurzfassung)",
    "Fehler",
    "Lead-ID",
)


def row_of(lead: ExportLead) -> list[str | int | None]:
    return [
        lead.campaign,
        lead.name,
        lead.industry,
        lead.status_label or lead.status,
        lead.score,
        lead.priority,
        lead.email,
        lead.phone,
        lead.website,
        lead.street,
        lead.postcode,
        lead.city,
        lead.maps_url,
        lead.campaign_date,
        lead.changed_at,
        lead.evidence_summary,
        lead.last_error,
        lead.id,
    ]


# --------------------------------------------------------------------------- CSV
_FORMULA_START = re.compile(r"^[=+\-@\t\r]")
_PLAIN_NUMBER = re.compile(r"^-?\d+([.,]\d+)?$")
_PHONE = re.compile(r"^\+[\d\s()/.\-]+$")  # no letters: cannot form a function call, and a '+49 …' must stay readable


def csv_safe(text: str) -> str:
    """Excel reads cells starting with = + - @ as a formula; a leading apostrophe stops that (as in the Lead-Tool)."""
    if _FORMULA_START.match(text) and not _PLAIN_NUMBER.match(text) and not _PHONE.match(text):
        return "'" + text
    return text


def csv_field(value: Any) -> str:
    text = "" if value is None else str(value)
    text = csv_safe(text)
    if re.search(r'[";\r\n]', text):
        return '"' + text.replace('"', '""') + '"'
    return text


def build_csv(leads: list[ExportLead]) -> bytes:
    """German Excel: semicolon, UTF-8 with BOM, CRLF."""
    lines = [";".join(HEADERS)]
    lines += [";".join(csv_field(c) for c in row_of(lead)) for lead in leads]
    return ("﻿" + "\r\n".join(lines) + "\r\n").encode("utf-8")


# --------------------------------------------------------------------------- Excel
def _count(items: list[str]) -> list[tuple[str, int]]:
    counts: dict[str, int] = {}
    for i in items:
        counts[i] = counts.get(i, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def _web_url(url: str) -> str:
    return url if re.match(r"^https?://\S+$", url, re.IGNORECASE) else ""


def build_xlsx(leads: list[ExportLead], meta: ExportMeta) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Leads"
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor="1F2937")
    link_font = Font(color="0563C1", underline="single")
    headers = [*HEADERS, *CRM_COLUMNS]
    for col, text in enumerate(headers, start=1):
        c = ws.cell(row=1, column=col, value=text)
        c.font, c.fill = head_font, head_fill
        c.alignment = Alignment(vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 22
    idx = {h: i + 1 for i, h in enumerate(headers)}
    for r, lead in enumerate(leads, start=2):
        for col, value in enumerate(row_of(lead), start=1):
            if value is None or value == "":
                continue
            c = ws.cell(row=r, column=col)
            if isinstance(value, int):
                c.value = value
            else:
                c.value = value
                c.data_type = "s"  # never a formula, whatever the text starts with
        if (url := _web_url(lead.website)) and len(url) <= 2000:
            c = ws.cell(row=r, column=idx["Website"])
            c.hyperlink, c.font = url, link_font
        if lead.maps_url and len(lead.maps_url) <= 2000:
            c = ws.cell(row=r, column=idx["Google Maps"])
            c.value, c.data_type = "Karte öffnen", "s"
            c.hyperlink, c.font = lead.maps_url, link_font
        if re.match(r"^[^@\s]+@[^@\s]+$", lead.email):
            c = ws.cell(row=r, column=idx["E-Mail"])
            c.hyperlink, c.font = f"mailto:{lead.email}", link_font
        ws.cell(row=r, column=idx["Belege (Kurzfassung)"]).alignment = Alignment(wrap_text=True, vertical="top")
    widths = {
        "Kampagne": 26, "Firma": 32, "Branche": 20, "Status": 22, "Score": 8, "Priorität": 11, "E-Mail": 30,
        "Telefon": 18, "Website": 32, "Straße": 26, "PLZ": 8, "Ort": 18, "Google Maps": 14, "Kampagne vom": 13,
        "Zuletzt geändert": 14, "Belege (Kurzfassung)": 50, "Fehler": 26, "Lead-ID": 38,
        "Nächster Schritt": 24, "Notiz": 36, "Kontaktiert am": 15,
    }  # fmt: skip
    for h, i in idx.items():
        ws.column_dimensions[get_column_letter(i)].width = widths.get(h, 16)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(1, len(leads) + 1)}"

    ov = wb.create_sheet("Übersicht")
    bold = Font(bold=True)
    ov["A1"], ov["A1"].font = "Lead-Export", Font(bold=True, size=14)
    info = [
        ("Exportiert am", meta.exported_at.strftime("%d.%m.%Y %H:%M")),
        ("Umfang", meta.scope),
        ("Filter", meta.filter_text or "keiner"),
        ("Anzahl Leads", len(leads)),
    ]
    if meta.note:
        info.append(("Hinweis", meta.note))
    row = 3
    for k, v in info:
        ov.cell(row=row, column=1, value=k).font = bold
        c = ov.cell(row=row, column=2, value=v)
        if isinstance(v, str):
            c.data_type = "s"
        row += 1
    for title, items in (
        ("Leads je Status", _count([lead.status_label or lead.status or "–" for lead in leads])),
        ("Leads je Kampagne", _count([lead.campaign or "–" for lead in leads])),
    ):
        row += 1
        ov.cell(row=row, column=1, value=title).font = head_font
        ov.cell(row=row, column=1).fill = head_fill
        ov.cell(row=row, column=2, value="Anzahl").font = head_font
        ov.cell(row=row, column=2).fill = head_fill
        row += 1
        for name, n in items:
            c = ov.cell(row=row, column=1, value=name)
            c.data_type = "s"
            ov.cell(row=row, column=2, value=n)
            row += 1
    ov.column_dimensions["A"].width = 36
    ov.column_dimensions["B"].width = 44
    for line in ov.iter_rows(min_row=3, max_col=2):
        for c in line:
            c.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# --------------------------------------------------------------------------- PDF
_FONTS: dict[str, str] = {}


def _fonts() -> tuple[str, str]:
    """Embeds reportlab's bundled Bitstream Vera (Unicode: umlauts, ß, €) – no system font needed on any OS."""
    if not _FONTS:
        import os

        import reportlab
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont

        base = os.path.join(os.path.dirname(reportlab.__file__), "fonts")
        pdfmetrics.registerFont(TTFont("JarvisSans", os.path.join(base, "Vera.ttf")))
        pdfmetrics.registerFont(TTFont("JarvisSans-Bold", os.path.join(base, "VeraBd.ttf")))
        pdfmetrics.registerFontFamily("JarvisSans", normal="JarvisSans", bold="JarvisSans-Bold")
        _FONTS.update(regular="JarvisSans", bold="JarvisSans-Bold")
    return _FONTS["regular"], _FONTS["bold"]


def _p(text: Any) -> str:
    """Escaped text for a reportlab Paragraph (it parses a small XML dialect)."""
    return xml_escape(_s(text)).replace("\n", "<br/>")


def _styles() -> dict[str, Any]:
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle

    reg, bold = _fonts()
    ink = colors.HexColor("#111827")
    return {
        "title": ParagraphStyle("t", fontName=bold, fontSize=18, leading=22, textColor=ink, spaceAfter=2),
        "meta": ParagraphStyle("m", fontName=reg, fontSize=9, leading=12.5, textColor=colors.HexColor("#4B5563")),
        "h2": ParagraphStyle("h2", fontName=bold, fontSize=11, leading=14, textColor=ink, spaceBefore=12, spaceAfter=4),
        "cell": ParagraphStyle("c", fontName=reg, fontSize=8, leading=10, textColor=ink),
        "cellb": ParagraphStyle("cb", fontName=bold, fontSize=8, leading=10, textColor=ink),
        "head": ParagraphStyle("h", fontName=bold, fontSize=8, leading=10, textColor=colors.white),
        "body": ParagraphStyle("b", fontName=reg, fontSize=9.5, leading=13.5, textColor=ink),
        "small": ParagraphStyle("s", fontName=reg, fontSize=8, leading=11, textColor=colors.HexColor("#6B7280")),
    }


def _numbered_canvas_cls(footer: str) -> Any:
    from reportlab.lib import colors
    from reportlab.pdfgen import canvas

    reg, _bold = _fonts()

    class NumberedCanvas(canvas.Canvas):  # type: ignore[misc]  # reportlab ships no type information
        def __init__(self, *a: Any, **kw: Any) -> None:
            super().__init__(*a, **kw)
            self._pages: list[dict[str, Any]] = []

        def showPage(self) -> None:
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self) -> None:
            total = len(self._pages)
            for state in self._pages:
                self.__dict__.update(state)
                width, _h = self._pagesize
                self.setFont(reg, 7.5)
                self.setFillColor(colors.HexColor("#6B7280"))
                self.drawString(36, 22, footer)
                self.drawRightString(width - 36, 22, f"Seite {self._pageNumber} von {total}")
                super().showPage()
            super().save()

    return NumberedCanvas


def build_pdf(leads: list[ExportLead], meta: ExportMeta) -> bytes:
    """One lead: the datasheet (portrait). Several: header, status summary and a table (landscape)."""
    return _datasheet_pdf(leads[0], meta) if len(leads) == 1 else _list_pdf(leads, meta)


def _list_pdf(leads: list[ExportLead], meta: ExportMeta) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    st = _styles()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=36,
        rightMargin=36,
        topMargin=34,
        bottomMargin=40,
        title="Lead-Export",
        author="Jarvis",
    )
    story: list[Any] = [
        Paragraph("Lead-Export", st["title"]),
        Paragraph(
            _p(
                f"Exportiert am {meta.exported_at.strftime('%d.%m.%Y, %H:%M')} Uhr · {meta.scope} · "
                f"{len(leads)} {'Lead' if len(leads) == 1 else 'Leads'}"
            ),
            st["meta"],
        ),
        Paragraph(_p(f"Filter: {meta.filter_text or 'keiner'}"), st["meta"]),
    ]
    if meta.note:
        story.append(Paragraph(_p(f"Hinweis: {meta.note}"), st["meta"]))
    by_status = _count([lead.status_label or lead.status or "–" for lead in leads])
    if by_status:
        story.append(Spacer(1, 5))
        story.append(Paragraph(_p("Nach Status: " + " · ".join(f"{k} {n}" for k, n in by_status)), st["meta"]))
    story.append(Spacer(1, 10 * mm / 2))

    heads = ["Firma", "Kampagne", "Status", "Score", "E-Mail / Telefon", "Website", "Ort"]
    data: list[list[Any]] = [[Paragraph(h, st["head"]) for h in heads]]
    for lead in leads:
        contact = "<br/>".join(_p(x) for x in (lead.email, lead.phone) if x) or "–"
        score = "–" if lead.score is None else f"{lead.score}" + (f" · {lead.priority}" if lead.priority else "")
        data.append(
            [
                Paragraph(_p(lead.name) or "–", st["cellb"]),
                Paragraph(_p(lead.campaign) or "–", st["cell"]),
                Paragraph(_p(lead.status_label or lead.status) or "–", st["cell"]),
                Paragraph(_p(score), st["cell"]),
                Paragraph(contact, st["cell"]),
                Paragraph(_p(lead.website) or "–", st["cell"]),
                Paragraph(_p(" ".join(x for x in (lead.postcode, lead.city) if x)) or "–", st["cell"]),
            ]
        )
    width = landscape(A4)[0] - 72
    fractions = (0.21, 0.17, 0.12, 0.08, 0.2, 0.14, 0.08)
    table = Table(data, colWidths=[width * f for f in fractions], repeatRows=1, splitByRow=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F2937")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F4F6")]),
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#D1D5DB")),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(table)
    if not leads:
        story.append(Spacer(1, 8))
        story.append(Paragraph("Keine Leads für diesen Filter.", st["body"]))
    doc.build(story, canvasmaker=_numbered_canvas_cls(f"Lead-Export {meta.exported_at.strftime('%d.%m.%Y')}"))
    return buf.getvalue()


class _Markup(str):
    """Text that is already Paragraph markup (a link) and must not be escaped again."""


def _link(url: str, text: str) -> str | _Markup:
    """A clickable link for http(s) addresses; anything else stays plain text."""
    if not re.match(r"^https?://\S+$", url, re.IGNORECASE):
        return text
    return _Markup(f'<a href="{xml_escape(url, {chr(34): "&quot;"})}" color="#0563C1">{xml_escape(text)}</a>')


def _kv_table(rows: list[tuple[str, str]], st: dict[str, Any], width: float) -> Any:
    from reportlab.lib import colors
    from reportlab.platypus import Paragraph, Table, TableStyle

    def cell(v: str) -> str:
        return v if isinstance(v, _Markup) else (_p(v) or "–")

    data = [[Paragraph(_p(k), st["cellb"]), Paragraph(cell(v), st["body"])] for k, v in rows]
    t = Table(data, colWidths=[width * 0.24, width * 0.76], splitByRow=1)
    t.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#E5E7EB")),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    return t


def _datasheet_pdf(lead: ExportLead, meta: ExportMeta) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer

    st = _styles()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=42,
        rightMargin=42,
        topMargin=40,
        bottomMargin=44,
        title=f"Lead-Datenblatt {lead.name}",
        author="Jarvis",
    )
    width = A4[0] - 84
    stamp = meta.exported_at.strftime("%d.%m.%Y, %H:%M")
    score = "noch nicht bewertet"
    if lead.score is not None:
        score = f"{lead.score} von 100" + (f" · Priorität {lead.priority}" if lead.priority else "")
        score += f" · Regeln {lead.score_version}" if lead.score_version else ""
    story: list[Any] = [
        Paragraph(_p(lead.name) or "Ohne Namen", st["title"]),
        Paragraph(
            _p(f"Lead-Datenblatt · Kampagne {lead.campaign or '–'} · exportiert am {stamp} Uhr"),
            st["meta"],
        ),
        Paragraph("Stammdaten", st["h2"]),
        _kv_table(
            [
                ("Status", lead.status_label or lead.status),
                ("Branche", lead.industry),
                ("Adresse", lead.address),
                ("E-Mail", lead.email),
                ("Telefon", lead.phone),
                ("Website", _link(lead.website, lead.website) if lead.website else ""),
                (
                    "Google Maps",
                    _link(lead.maps_url, "Karte öffnen (Suche nach Name und Adresse)") if lead.maps_url else "",
                ),
                ("Kampagne", lead.campaign),
                ("Kampagne vom", de_date(lead.campaign_date)),
                ("Zuletzt geändert", de_date(lead.changed_at)),
                ("Fehler", lead.last_error),
                ("Lead-ID", lead.id),
            ],
            st,
            width,
        ),
        Paragraph("Bewertung", st["h2"]),
        Paragraph(_p(score), st["body"]),
    ]
    for c in lead.score_components:
        value = c.get("value")
        text = f"<b>{_p(c['label'])}</b>" + (f" {value}/100" if isinstance(value, int | float) else "")
        story.append(Paragraph(text + (f": {_p(c['reason'])}" if c["reason"] else ""), st["body"]))
    for reason in lead.score_disqualifiers:
        story.append(Paragraph(_p(f"Ausschlussgrund: {reason}"), st["body"]))
    if lead.recommended_action:
        action = ACTION_LABELS.get(lead.recommended_action, lead.recommended_action)
        story.append(Paragraph(_p(f"Empfehlung des Lead-Tools: {action}"), st["small"]))
    if not lead.detailed:
        story.append(Paragraph("Zu diesem Lead konnten keine Details (Belege, Verlauf) geladen werden.", st["small"]))
    if lead.evidence:
        story.append(Paragraph(f"Belege ({len(lead.evidence)})", st["h2"]))
        for e in lead.evidence:
            parts = [x for x in (e["key"], e["source"]) if x]
            block = [Paragraph(_p(e["claim"]) or "–", st["body"])]
            if parts:
                block.append(Paragraph(_p(" · ".join(parts)), st["small"]))
            block.append(Spacer(1, 3))
            story.append(KeepTogether(block))
    if lead.history:
        story.append(Paragraph("Verlauf", st["h2"]))
        for h in lead.history:
            when = de_date(h["at"], with_time=True)
            line = f"{when} · {h['to'] or '–'}" + (f" · {h['reason']}" if h["reason"] else "")
            story.append(Paragraph(_p(line), st["body"]))
    doc.build(story, canvasmaker=_numbered_canvas_cls(f"Lead-Datenblatt {lead.name}"[:80]))
    return buf.getvalue()


# --------------------------------------------------------------------------- entry
def build(fmt: str, leads: list[ExportLead], meta: ExportMeta) -> bytes:
    if fmt == "csv":
        return build_csv(leads)
    if fmt == "xlsx":
        return build_xlsx(leads, meta)
    if fmt == "pdf":
        return build_pdf(leads, meta)
    raise ValueError(f"Unbekanntes Format: {fmt}")
