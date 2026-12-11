"""Lead export of the Kundensuche: CSV, Excel and PDF built from the Lead-Tool's own MCP answers.

Pure functions, no I/O: ``SalesService.export_bundle`` fetches (all pages, filters, lead files) and hands the raw
answers in. Nothing here is copied from the Lead-Tool's queries; the CSV dialect mirrors the Lead-Tool's own export
(``apps/mcp/src/export.ts``: semicolon, UTF-8 with BOM, CRLF, formula guard) and the columns add what Jarvis can derive.

Fields the Lead-Tool does not deliver stay empty instead of being invented:
* "Ansprechpartner" – the Lead-Tool stores no contact person; the column is there for Sir to fill in (CRM use).
* "Quelle" – the search sources of the lead's campaign (OpenStreetMap, Google Maps …); the Lead-Tool keeps no
  per-lead source in its MCP answers.
* "Erstellt am" – the lead file's history entry without a previous status (the Lead-Tool writes it when the lead is
  created); "Letzte Aktivität" – its newest history entry. Both need the lead file (``get_lead``).
* "Google Maps" is a search link built from name and address, not a stored place link.
"""

from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from urllib.parse import quote, quote_plus, urlsplit
from xml.sax.saxutils import escape as xml_escape

from jarvis.sales import pdf_brand as brand
from jarvis.sales import views

FORMATS = {
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"),
    "csv": ("text/csv; charset=utf-8", "csv"),
    "pdf": ("application/pdf", "pdf"),
}
PRIORITY_LABELS = {"HIGH": "Hoch", "MEDIUM": "Mittel", "LOW": "Niedrig"}
ACTION_LABELS = {"OUTREACH": "Ansprechen", "NURTURE": "Beobachten, später ansprechen", "DISCARD": "Aussortieren"}
SOURCE_LABELS = {"osm": "OpenStreetMap", "google_places": "Google Places", "gmaps_scraper": "Google Maps"}
CHANNEL_LABELS = {"email": "E-Mail", "phone": "Telefon", "letter": "Brief"}
EVIDENCE_IN_SUMMARY = 3
CRM_COLUMNS = ("Nächster Schritt", "Notiz", "Kontaktiert am")
SCOPES = ("lead", "campaign", "all", "selection")


# --------------------------------------------------------------------------- data
@dataclass
class ExportLead:
    id: str
    name: str = ""
    campaign: str = ""
    campaign_date: str = ""  # ISO
    industry: str = ""
    sources: str = ""  # search sources of the campaign, readable
    status: str = ""
    status_label: str = ""
    score: int | None = None
    priority: str = ""
    contact: str = ""  # the Lead-Tool has no contact person (yet): stays empty
    email: str = ""
    phone: str = ""
    website: str = ""
    street: str = ""
    postcode: str = ""
    city: str = ""
    last_error: str = ""
    created_at: str = ""  # ISO, from the lead file
    last_activity: str = ""  # ISO, from the lead file
    lead_url: str = ""  # the lead in the Lead-Tool's own interface
    evidence_summary: str = ""
    # lead file only (get_lead): kept for the single-lead PDF
    score_version: str = ""
    score_components: list[dict[str, Any]] = field(default_factory=list)
    score_disqualifiers: list[str] = field(default_factory=list)
    recommended_action: str = ""
    evidence: list[dict[str, Any]] = field(default_factory=list)
    history: list[dict[str, str]] = field(default_factory=list)
    draft_subject: str = ""
    draft_body: str = ""
    draft_channel: str = ""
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
    scope: str  # readable: "Alle Leads", "Kampagne Elektriker München", "Auswahl (3 Leads)", "Einzelner Lead"
    filter_text: str = ""  # "Status: Gefunden" or ""
    note: str = ""  # something the reader must know (e.g. leads that changed while exporting)
    kind: str = "all"  # one of SCOPES
    title: str = ""  # headline of the PDF: "Alle Leads", "Kampagne Elektriker München", company name
    campaign_name: str = ""  # for the file name of a campaign export
    campaign_line: str = ""  # "Elektriker · München · gestartet 12.11.2026 · OpenStreetMap, Google Maps"
    status_label: str = ""  # the active status filter, readable


def _s(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _d(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _l(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def de_date(iso: str, with_time: bool = False) -> str:
    """'2026-11-12T10:00:00.000Z' → '12.11.2026' (or '12.11.2026 11:00' in local time); unparseable text stays."""
    if with_time and (dt := parse_when(iso)) is not None and isinstance(dt, datetime):
        return dt.strftime("%d.%m.%Y %H:%M")
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", iso)
    if not m:
        return iso
    y, mo, d = m.groups()
    return f"{d}.{mo}.{y}"


def parse_when(iso: str) -> datetime | date | None:
    """An ISO timestamp of the Lead-Tool as local, naive datetime (what Excel stores); a bare date as date."""
    text = iso.strip()
    if not text:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt


def priority_label(value: Any) -> str:
    return PRIORITY_LABELS.get(_s(value).upper(), _s(value))


def sources_label(value: Any) -> str:
    return ", ".join(SOURCE_LABELS.get(_s(s), _s(s)) for s in _l(value) if _s(s))


def lead_url(base: str | None, lead_id: str) -> str:
    return f"{base.rstrip('/')}/leads/{quote(lead_id)}" if base and lead_id else ""


def _campaign_fields(lead: ExportLead, camp: dict[str, Any]) -> None:
    lead.campaign = lead.campaign or _s(camp.get("name"))
    lead.campaign_date = _s(camp.get("created_at"))[:10]
    lead.industry = lead.industry or _s(camp.get("industry"))
    lead.sources = sources_label(camp.get("sources"))


def _address_fields(lead: ExportLead, addr: dict[str, Any]) -> None:
    lead.street = " ".join(_s(addr.get(k)) for k in ("street", "houseNumber") if addr.get(k))
    lead.postcode = _s(addr.get("postcode"))
    lead.city = _s(addr.get("city"))


def lead_from_row(raw: Any, campaigns: dict[str, dict[str, Any]], web_url: str | None = None) -> ExportLead:
    """One entry of the Lead-Tool's ``list_leads`` answer (German keys) plus its campaign (``views.campaign`` shape)."""
    r = _d(raw)
    status = _s(r.get("status"))
    score = r.get("score")
    lead = ExportLead(
        id=_s(r.get("id")),
        name=_s(r.get("name")),
        campaign=_s(r.get("campaignName")),
        status=status,
        status_label=views.status_label(status) if status else "",
        score=score if isinstance(score, int) and not isinstance(score, bool) else None,
        priority=priority_label(r.get("priorität")),
        email=_s(r.get("email")),
        phone=_s(r.get("phone")),
        website=_s(r.get("website")),
        last_error=views.scrub(_s(r.get("lastError"))),
    )
    _address_fields(lead, _d(r.get("address")))
    _campaign_fields(lead, campaigns.get(_s(r.get("campaignId")), {}))
    lead.lead_url = lead_url(web_url, lead.id)
    return lead


def lead_from_detail(
    lead_id: str, raw: Any, campaigns_by_name: dict[str, dict[str, Any]], web_url: str | None = None
) -> ExportLead:
    """A lead built from its lead file alone (``get_lead``) – the single-lead export needs no list paging."""
    r = _d(raw)
    company = _d(r.get("firma"))
    lead = ExportLead(
        id=_s(r.get("id")) or lead_id,
        name=_s(company.get("name")),
        campaign=_s(r.get("kampagne")),
        email=_s(company.get("email")),
        phone=_s(company.get("telefon")),
        website=_s(company.get("website")),
    )
    _address_fields(lead, _d(company.get("adresse")))
    _campaign_fields(lead, campaigns_by_name.get(lead.campaign, {}))
    lead.lead_url = lead_url(web_url, lead.id)
    apply_detail(lead, r)
    return lead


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
    events = list(map(_d, _l(r.get("verlauf"))))  # newest first, the Lead-Tool's last 15
    lead.history = [
        {
            "at": _s(h.get("am")),
            "to": views.status_label(_s(h.get("nach"))) if h.get("nach") else "",
            "reason": _s(h.get("grund")),
        }
        for h in events
    ]
    lead.last_activity = lead.history[0]["at"] if lead.history else ""
    created = next((h for h in events if h.get("von") is None and h.get("am")), None)
    lead.created_at = _s(created.get("am")) if created else ""
    draft = _d(r.get("ausgewählterEntwurf"))
    lead.draft_subject = _s(draft.get("betreff"))
    lead.draft_body = _s(draft.get("text"))
    lead.draft_channel = CHANNEL_LABELS.get(_s(draft.get("kanal")), _s(draft.get("kanal")))
    lead.last_error = views.scrub(_s(r.get("letzterFehler"))) or lead.last_error
    lead.detailed = True


def sort_leads(leads: list[ExportLead]) -> list[ExportLead]:
    """Campaign, then best score first, then name – the order Sir works through a list in."""
    return sorted(
        leads, key=lambda x: (x.campaign.casefold(), -(x.score if x.score is not None else -1), x.name.casefold())
    )


# --------------------------------------------------------------------------- names
def slug(text: str, fallback: str = "lead") -> str:
    """ASCII file-name part: umlauts become ae/oe/ue/ss, everything else non-alphanumeric a single hyphen."""
    t = text.strip().lower()
    for src, dst in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        t = t.replace(src, dst)
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:60].strip("-")
    return t or fallback


def filename(leads: list[ExportLead], fmt: str, meta: ExportMeta) -> str:
    """``lead_<firma>_<datum>``, ``leads_<kampagne>[_<status>]_<datum>``, ``leads_alle[_<status>]_<datum>``,
    ``leads_auswahl_<datum>`` – the date is the export day."""
    ext = FORMATS[fmt][1]
    day = meta.exported_at.strftime("%Y-%m-%d")
    status = f"_{slug(meta.status_label)}" if meta.status_label else ""
    if meta.kind == "lead" or (meta.kind == "selection" and len(leads) == 1):
        return f"lead_{slug(leads[0].name if leads else '')}_{day}.{ext}"
    if meta.kind == "campaign":
        return f"leads_{slug(meta.campaign_name, 'kampagne')}{status}_{day}.{ext}"
    if meta.kind == "selection":
        return f"leads_auswahl_{day}.{ext}"
    return f"leads_alle{status}_{day}.{ext}"


def content_disposition(name: str) -> str:
    return f"attachment; filename=\"{name}\"; filename*=UTF-8''{quote_plus(name)}"


# --------------------------------------------------------------------------- tabular layout shared by CSV and Excel
HEADERS = (
    "Firma",
    "Kampagne",
    "Status",
    "Score",
    "Priorität",
    "Ansprechpartner",
    "E-Mail",
    "Telefon",
    "Website",
    "Straße",
    "PLZ",
    "Ort",
    "Branche",
    "Quelle",
    "Erstellt am",
    "Letzte Aktivität",
    "Kampagne vom",
    "Belege (Kurzfassung)",
    "Google Maps",
    "Lead-Akte",
    "Fehler",
    "Lead-ID",
)
ALL_HEADERS = (*HEADERS, *CRM_COLUMNS)
DATE_COLUMNS = {"Kampagne vom": "DD.MM.YYYY", "Erstellt am": "DD.MM.YYYY HH:MM", "Letzte Aktivität": "DD.MM.YYYY HH:MM"}


def row_of(lead: ExportLead) -> list[str | int | datetime | date | None]:
    """One lead in ``HEADERS`` order; dates as date/datetime (Excel writes real dates, CSV German text)."""
    return [
        lead.name,
        lead.campaign,
        lead.status_label or lead.status,
        lead.score,
        lead.priority,
        lead.contact,
        lead.email,
        lead.phone,
        lead.website,
        lead.street,
        lead.postcode,
        lead.city,
        lead.industry,
        lead.sources,
        parse_when(lead.created_at),
        parse_when(lead.last_activity),
        parse_when(lead.campaign_date),
        lead.evidence_summary,
        lead.maps_url,
        lead.lead_url,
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
    if isinstance(value, datetime):
        text = value.strftime("%d.%m.%Y %H:%M")
    elif isinstance(value, date):
        text = value.strftime("%d.%m.%Y")
    else:
        text = "" if value is None else str(value)
    text = csv_safe(text)
    if re.search(r'[";\r\n]', text):
        return '"' + text.replace('"', '""') + '"'
    return text


def build_csv(leads: list[ExportLead]) -> bytes:
    """German Excel: semicolon, UTF-8 with BOM, CRLF; dates as 12.11.2026 (10:00), which German Excel reads as dates.
    The CRM columns stay empty for Sir to fill in."""
    lines = [";".join(ALL_HEADERS)]
    lines += [";".join(csv_field(c) for c in [*row_of(lead), *([""] * len(CRM_COLUMNS))]) for lead in leads]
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
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    hexc = {k: v.lstrip("#") for k, v in {"ink": brand.INK, "paper": brand.PAPER, "accent": brand.ACCENT}.items()}
    wb = Workbook()
    wb.properties.creator = f"{brand.BRAND} (Jarvis)"
    wb.properties.title = f"Lead-Export – {meta.title or meta.scope}"
    ws = wb.active
    assert ws is not None
    ws.title = "Leads"
    ws.sheet_properties.tabColor = hexc["accent"]
    head_font = Font(bold=True, color=hexc["paper"])
    head_fill = PatternFill("solid", fgColor=hexc["ink"])
    head_border = Border(bottom=Side(style="medium", color=hexc["accent"]))
    link_font = Font(color="0563C1", underline="single")
    headers = list(ALL_HEADERS)
    for col, text in enumerate(headers, start=1):
        c = ws.cell(row=1, column=col, value=text)
        c.font, c.fill, c.border = head_font, head_fill, head_border
        c.alignment = Alignment(vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 24
    idx = {h: i + 1 for i, h in enumerate(headers)}
    date_cols = {idx[h]: fmt for h, fmt in DATE_COLUMNS.items()}
    date_cols[idx["Kontaktiert am"]] = "DD.MM.YYYY"
    for r, lead in enumerate(leads, start=2):
        for col, value in enumerate(row_of(lead), start=1):
            if value is None or value == "":
                continue
            c = ws.cell(row=r, column=col)
            c.value = value
            if isinstance(value, datetime | date):
                c.number_format = date_cols.get(col, "DD.MM.YYYY")
            elif isinstance(value, str):
                c.data_type = "s"  # never a formula, whatever the text starts with
        if (url := _web_url(lead.website)) and len(url) <= 2000:
            c = ws.cell(row=r, column=idx["Website"])
            c.hyperlink, c.font = url, link_font
        if lead.maps_url and len(lead.maps_url) <= 2000:
            c = ws.cell(row=r, column=idx["Google Maps"])
            c.value, c.data_type = "Karte öffnen", "s"
            c.hyperlink, c.font = lead.maps_url, link_font
        if _web_url(lead.lead_url):
            c = ws.cell(row=r, column=idx["Lead-Akte"])
            c.value, c.data_type = "Im Lead-Tool öffnen", "s"
            c.hyperlink, c.font = lead.lead_url, link_font
        if re.match(r"^[^@\s]+@[^@\s]+$", lead.email):
            c = ws.cell(row=r, column=idx["E-Mail"])
            c.hyperlink, c.font = f"mailto:{lead.email}", link_font
        ws.cell(row=r, column=idx["Kontaktiert am"]).number_format = "DD.MM.YYYY"  # typed dates stay dates
        ws.cell(row=r, column=idx["Belege (Kurzfassung)"]).alignment = Alignment(wrap_text=True, vertical="top")
    widths = {
        "Firma": 32, "Kampagne": 26, "Status": 22, "Score": 8, "Priorität": 10, "Ansprechpartner": 22, "E-Mail": 30,
        "Telefon": 18, "Website": 32, "Straße": 26, "PLZ": 8, "Ort": 18, "Branche": 20, "Quelle": 24,
        "Erstellt am": 17, "Letzte Aktivität": 17, "Kampagne vom": 13, "Belege (Kurzfassung)": 50,
        "Google Maps": 14, "Lead-Akte": 19, "Fehler": 26, "Lead-ID": 38, "Nächster Schritt": 24, "Notiz": 36,
        "Kontaktiert am": 15,
    }  # fmt: skip
    for h, i in idx.items():
        ws.column_dimensions[get_column_letter(i)].width = widths.get(h, 16)
    ws.freeze_panes = "B2"  # header row and company name stay in view
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(1, len(leads) + 1)}"

    ov = wb.create_sheet("Übersicht")
    bold = Font(bold=True)
    ov["A1"], ov["A1"].font = f"{brand.BRAND} · Lead-Export", Font(bold=True, size=14, color=hexc["ink"])
    ov["A2"], ov["A2"].font = meta.title or meta.scope, Font(size=11, color=brand.SLATE.lstrip("#"))
    info: list[tuple[str, Any]] = [
        ("Exportiert am", meta.exported_at.strftime("%d.%m.%Y %H:%M")),
        ("Umfang", meta.scope),
        ("Filter", meta.filter_text or "keiner"),
        ("Anzahl Leads", len(leads)),
    ]
    if meta.campaign_line:
        info.insert(2, ("Kampagne", meta.campaign_line))
    if meta.note:
        info.append(("Hinweis", meta.note))
    row = 4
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
        for col, text in ((1, title), (2, "Anzahl")):
            c = ov.cell(row=row, column=col, value=text)
            c.font, c.fill = head_font, head_fill
        row += 1
        for name, n in items:
            c = ov.cell(row=row, column=1, value=name)
            c.data_type = "s"
            ov.cell(row=row, column=2, value=n)
            row += 1
    ov.column_dimensions["A"].width = 36
    ov.column_dimensions["B"].width = 56
    for line in ov.iter_rows(min_row=4, max_col=2):
        for c in line:
            c.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# --------------------------------------------------------------------------- PDF
def _p(text: Any) -> str:
    """Escaped text for a reportlab Paragraph (it parses a small XML dialect)."""
    return xml_escape(_s(text)).replace("\n", "<br/>")


class _Markup(str):
    """Text that is already Paragraph markup (a link) and must not be escaped again."""


def _link(url: str, text: str, color: str = brand.ACCENT) -> _Markup:
    """Paragraph markup: a clickable link for http(s)/mailto addresses; anything else the escaped text."""
    if not re.match(r"^(https?://\S+|mailto:[^@\s]+@[^@\s]+)$", url, re.IGNORECASE):
        return _Markup(_p(text))
    return _Markup(f'<a href="{xml_escape(url, {chr(34): "&quot;"})}" color="{color}">{_p(text)}</a>')


def _host(url: str, path: bool = True) -> str:
    """'https://www.mueller.example/kontakt/' → 'mueller.example/kontakt' (or 'mueller.example'): readable in a
    narrow column; the link itself keeps the full address."""
    try:
        parts = urlsplit(url if "://" in url else f"http://{url}")
    except ValueError:
        return url
    host = (parts.hostname or "").removeprefix("www.")
    rest = parts.path.rstrip("/") if path else ""
    return (host + rest) if host else url


def _styles() -> dict[str, Any]:
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle

    f = brand.fonts()
    ink, slate = colors.HexColor(brand.INK), colors.HexColor(brand.SLATE)
    wrap = {"uriWasteReduce": 0.3, "embeddedHyphenation": 1}  # long addresses break at / . - instead of mid-word
    return {
        "kicker": ParagraphStyle(
            "k", fontName=f.mono, fontSize=7.5, leading=10, textColor=colors.HexColor(brand.ACCENT)
        ),
        "title": ParagraphStyle("t", fontName=f.semibold, fontSize=22, leading=26, textColor=ink, spaceBefore=3),
        "lede": ParagraphStyle("l", fontName=f.regular, fontSize=9.5, leading=13.5, textColor=slate),
        "meta": ParagraphStyle("m", fontName=f.regular, fontSize=8.5, leading=12, textColor=slate),
        "h2": ParagraphStyle(
            "h2", fontName=f.semibold, fontSize=11, leading=14, textColor=ink, spaceBefore=16, spaceAfter=6
        ),
        "cell": ParagraphStyle("c", **wrap, fontName=f.regular, fontSize=7.8, leading=10, textColor=ink),
        "cell_dim": ParagraphStyle("cd", **wrap, fontName=f.regular, fontSize=7.8, leading=10, textColor=slate),
        "cell_strong": ParagraphStyle("cs", fontName=f.medium, fontSize=8, leading=10.2, textColor=ink),
        "cell_mono": ParagraphStyle("cm", fontName=f.mono, fontSize=7.6, leading=10, textColor=ink),
        "head": ParagraphStyle(
            "h", fontName=f.medium, fontSize=7.4, leading=9.5, textColor=colors.HexColor(brand.PAPER)
        ),
        "body": ParagraphStyle("b", **wrap, fontName=f.regular, fontSize=9.2, leading=13.2, textColor=ink),
        "label": ParagraphStyle("lb", fontName=f.regular, fontSize=8.2, leading=12, textColor=slate),
        "small": ParagraphStyle("s", fontName=f.regular, fontSize=7.8, leading=11, textColor=slate),
        "figure": ParagraphStyle("fg", fontName=f.semibold, fontSize=30, leading=32, textColor=ink),
        "figure_label": ParagraphStyle("fl", fontName=f.regular, fontSize=8.5, leading=11, textColor=slate),
    }


_NO_PADDING = [(k, (0, 0), (-1, -1), 0) for k in ("LEFTPADDING", "RIGHTPADDING", "TOPPADDING", "BOTTOMPADDING")]


def _bar(width: float, fraction: float, height: float = 4.0) -> Any:
    """A thin proportional bar (track in fog, value in ink) – the only chart the summary needs."""
    from reportlab.graphics.shapes import Drawing, Rect
    from reportlab.lib import colors

    d = Drawing(width, height)
    d.add(Rect(0, 0, width, height, fillColor=colors.HexColor(brand.FOG), strokeColor=None))
    if fraction > 0:
        d.add(
            Rect(
                0,
                0,
                max(1.2, width * min(1.0, fraction)),
                height,
                fillColor=colors.HexColor(brand.INK),
                strokeColor=None,
            )
        )
    return d


def _status_summary(leads: list[ExportLead], st: dict[str, Any], width: float) -> Any:
    """Counts per status as rows of label, bar, count, share – two columns when there are many statuses."""
    from reportlab.lib import colors
    from reportlab.platypus import Paragraph, Table, TableStyle

    counts = _count([lead.status_label or lead.status or "–" for lead in leads])
    total = max(1, len(leads))
    top = max([n for _, n in counts] or [1])
    groups = 2 if len(counts) > 5 else 1
    per = -(-len(counts) // groups)
    gap = 18.0
    col_w = (width - gap * (groups - 1)) / groups
    label_w, count_w, pct_w = col_w * 0.44, 34.0, 34.0
    bar_w = col_w - label_w - count_w - pct_w - 8

    def block(items: list[tuple[str, int]]) -> Any:
        rows = [
            [
                Paragraph(_p(name), st["cell"]),
                _bar(bar_w, n / top),  # longest bar = most frequent status; the share stands beside it
                Paragraph(f"{n}", st["cell_mono"]),
                Paragraph(f"{round(100 * n / total)} %", st["cell_dim"]),
            ]
            for name, n in items
        ]
        t = Table(rows, colWidths=[label_w, bar_w + 8, count_w, pct_w])
        t.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("ALIGN", (2, 0), (3, -1), "RIGHT"),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.35, colors.HexColor(brand.LINE)),
                    ("TOPPADDING", (0, 0), (-1, -1), 3.2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        return t

    blocks = [block(counts[i * per : (i + 1) * per]) for i in range(groups)]
    if groups == 1:
        return blocks[0]
    outer = Table([[blocks[0], "", blocks[1]]], colWidths=[col_w, gap, col_w])
    outer.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), *_NO_PADDING]))
    return outer


def build_pdf(leads: list[ExportLead], meta: ExportMeta) -> bytes:
    """One lead: the lead file (portrait). Several: summary and table (landscape)."""
    if meta.kind == "lead" or (len(leads) == 1 and meta.kind == "selection"):
        return _lead_pdf(leads[0], meta)
    return _list_pdf(leads, meta)


def _doc(buf: io.BytesIO, pagesize: tuple[float, float], mx: float, top: float, bottom: float, title: str) -> Any:
    """A document whose text frame starts exactly at the margin – flush with the logo and the header rule."""
    from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate

    w, h = pagesize
    doc = BaseDocTemplate(
        buf, pagesize=pagesize, leftMargin=mx, rightMargin=mx, topMargin=top, bottomMargin=bottom,
        title=title, author=brand.BRAND, creator="Jarvis",
    )  # fmt: skip
    frame = Frame(
        mx, bottom, w - 2 * mx, h - top - bottom, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0
    )
    doc.addPageTemplates([PageTemplate(id="page", frames=[frame])])
    return doc


def _stamp(meta: ExportMeta) -> str:
    return meta.exported_at.strftime("%d.%m.%Y, %H:%M")


def _list_pdf(leads: list[ExportLead], meta: ExportMeta) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    st = _styles()
    page_w, _page_h = landscape(A4)
    mx = 36.0
    width = page_w - 2 * mx
    title = meta.title or meta.scope or "Leads"
    buf = io.BytesIO()
    doc = _doc(buf, landscape(A4), mx, 72, 50, f"Lead-Export – {title}")
    n = len(leads)
    campaigns = {lead.campaign for lead in leads if lead.campaign}
    figure_label = "Lead" if n == 1 else "Leads"
    if meta.kind != "campaign" and len(campaigns) > 1:
        figure_label += f" aus {len(campaigns)} Kampagnen"
    facts = [f"Exportiert am {_stamp(meta)} Uhr"]
    facts.append(f"Filter: {meta.filter_text}" if meta.filter_text else "ohne Filter")
    story: list[Any] = [
        Paragraph("LEAD-EXPORT", st["kicker"]),
        Paragraph(_p(title), st["title"]),
    ]
    if meta.campaign_line:
        story.append(Paragraph(_p(meta.campaign_line), st["lede"]))
    story.append(Spacer(1, 2))
    story.append(Paragraph(_p(" · ".join(facts)), st["meta"]))
    if meta.note:
        story.append(Paragraph(_p(f"Hinweis: {meta.note}"), st["meta"]))
    story.append(Spacer(1, 14))

    left_w = 150.0
    figure = Table(
        [[Paragraph(f"{n}", st["figure"])], [Paragraph(_p(figure_label), st["figure_label"])]],
        colWidths=[left_w],
    )
    figure.setStyle(TableStyle(_NO_PADDING))
    summary = Table(
        [[figure, _status_summary(leads, st, width - left_w - 24)]],
        colWidths=[left_w + 24, width - left_w - 24],
    )
    summary.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEABOVE", (0, 0), (-1, 0), 0.6, colors.HexColor(brand.INK)),
                ("TOPPADDING", (0, 0), (-1, -1), 10),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    story += [summary, Spacer(1, 18)]

    show_campaign = meta.kind != "campaign" or len(campaigns) > 1
    show_contact = any(lead.contact for lead in leads)
    cols: list[tuple[str, float]] = [("Firma", 1.55)]
    if show_campaign:
        cols.append(("Kampagne", 1.15))
    cols += [("Status", 0.95), ("Score", 0.55)]
    if show_contact:
        cols.append(("Ansprechpartner", 0.95))
    cols += [("E-Mail", 1.35), ("Telefon", 0.9), ("Ort", 0.8), ("Website", 1.25)]
    total_w = sum(w for _, w in cols)
    col_widths = [width * w / total_w for _, w in cols]

    def cells(lead: ExportLead) -> list[Any]:
        score = Paragraph(
            "–"
            if lead.score is None
            else f'{lead.score}<font name="{brand.fonts().regular}" color="{brand.SLATE}" size="7">'
            + (f"  {_p(lead.priority)}" if lead.priority else "")
            + "</font>",
            st["cell_mono"],
        )
        out: dict[str, Any] = {
            "Firma": Paragraph(_p(lead.name) or "–", st["cell_strong"]),
            "Kampagne": Paragraph(_p(lead.campaign) or "–", st["cell_dim"]),
            "Status": Paragraph(_p(lead.status_label or lead.status) or "–", st["cell"]),
            "Score": score,
            "Ansprechpartner": Paragraph(_p(lead.contact) or "–", st["cell"]),
            "E-Mail": Paragraph(
                _link(f"mailto:{lead.email}", lead.email, brand.INK) if lead.email else "–", st["cell"]
            ),
            "Telefon": Paragraph(_p(lead.phone) or "–", st["cell_mono"]),
            "Ort": Paragraph(_p(" ".join(x for x in (lead.postcode, lead.city) if x)) or "–", st["cell"]),
            "Website": Paragraph(
                _link(lead.website, _host(lead.website, path=False), brand.INK) if lead.website else "–", st["cell"]
            ),
        }
        return [out[name] for name, _ in cols]

    data: list[list[Any]] = [[Paragraph(name, st["head"]) for name, _ in cols]]
    data += [cells(lead) for lead in leads]
    table = Table(data, colWidths=col_widths, repeatRows=1, splitByRow=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(brand.INK)),
                ("VALIGN", (0, 0), (-1, 0), "MIDDLE"),
                ("VALIGN", (0, 1), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(brand.MIST)]),
                ("LINEBELOW", (0, 1), (-1, -1), 0.35, colors.HexColor(brand.LINE)),
                ("TOPPADDING", (0, 0), (-1, 0), 6),
                ("BOTTOMPADDING", (0, 0), (-1, 0), 6),
                ("TOPPADDING", (0, 1), (-1, -1), 4.5),
                ("BOTTOMPADDING", (0, 1), (-1, -1), 4.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(table)
    if not leads:
        story.append(Spacer(1, 10))
        story.append(Paragraph("Keine Leads für diesen Filter.", st["body"]))
    frame = brand.Frame(kicker="Lead-Export", stamp=_stamp(meta), footer=f"Lead-Export · {title}"[:110], margin_x=mx)
    doc.build(story, canvasmaker=brand.frame_canvas(frame))
    return buf.getvalue()


def _kv_table(rows: list[tuple[str, str]], st: dict[str, Any], width: float, label_share: float = 0.3) -> Any:
    from reportlab.lib import colors
    from reportlab.platypus import Paragraph, Table, TableStyle

    def cell(v: str) -> str:
        return v if isinstance(v, _Markup) else (_p(v) or "–")

    data = [[Paragraph(_p(k), st["label"]), Paragraph(cell(v), st["body"])] for k, v in rows]
    t = Table(data, colWidths=[width * label_share, width * (1 - label_share)], splitByRow=1)
    t.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, -1), 0.35, colors.HexColor(brand.LINE)),
                ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    return t


def _section(title: str, st: dict[str, Any]) -> Any:
    from reportlab.platypus import Paragraph

    return Paragraph(_p(title), st["h2"])


def _lead_pdf(lead: ExportLead, meta: ExportMeta) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import CondPageBreak, KeepTogether, Paragraph, Spacer, Table, TableStyle

    st = _styles()
    mx = 46.0
    width = A4[0] - 2 * mx
    buf = io.BytesIO()
    name = lead.name or "Ohne Namen"
    doc = _doc(buf, A4, mx, 78, 54, f"Lead-Akte – {name}")
    lede = " · ".join(x for x in (lead.industry, lead.address) if x)
    story: list[Any] = [
        Paragraph("LEAD-AKTE", st["kicker"]),
        Paragraph(_p(name), st["title"]),
    ]
    if lede:
        story.append(Paragraph(_p(lede), st["lede"]))
    story.append(Spacer(1, 14))

    # key figures: score, priority, status, campaign
    def fig(label: str, value: str, big: bool = False) -> list[Any]:
        style = st["figure"] if big else st["body"]
        return [Paragraph(_p(label), st["figure_label"]), Spacer(1, 3), Paragraph(value, style)]

    score_val = (
        "–"
        if lead.score is None
        else f'{lead.score}<font name="{brand.fonts().regular}" size="11" color="{brand.SLATE}"> / 100</font>'
    )
    figures = Table(
        [
            [
                fig("Score", score_val, big=True),
                fig("Priorität", _p(lead.priority) or "–"),
                fig("Status", _p(lead.status_label or lead.status) or "–"),
                fig("Kampagne", _p(lead.campaign) or "–"),
            ]
        ],
        colWidths=[width * 0.22, width * 0.16, width * 0.26, width * 0.36],
    )
    figures.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEABOVE", (0, 0), (-1, 0), 0.6, colors.HexColor(brand.INK)),
                ("LINEBELOW", (0, 0), (-1, 0), 0.35, colors.HexColor(brand.LINE)),
                ("TOPPADDING", (0, 0), (-1, -1), 9),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 11),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    story.append(figures)
    if lead.recommended_action:
        action = ACTION_LABELS.get(lead.recommended_action, lead.recommended_action)
        story.append(Spacer(1, 6))
        story.append(Paragraph(_p(f"Empfehlung des Lead-Tools: {action}"), st["small"]))
    if lead.last_error:
        story.append(Spacer(1, 4))
        story.append(Paragraph(_p(f"Letzter Fehler: {lead.last_error}"), st["small"]))

    story.append(_section("Kontakt und Stammdaten", st))
    kv: list[tuple[str, str]] = []
    if lead.contact:
        kv.append(("Ansprechpartner", lead.contact))
    kv += [
        ("E-Mail", _link(f"mailto:{lead.email}", lead.email) if lead.email else ""),
        ("Telefon", lead.phone),
        ("Website", _link(lead.website, lead.website) if lead.website else ""),
        ("Adresse", lead.address),
        ("Google Maps", _link(lead.maps_url, "Karte öffnen (Suche nach Name und Adresse)") if lead.maps_url else ""),
        ("Branche", lead.industry),
        ("Quelle", lead.sources),
        ("Kampagne vom", de_date(lead.campaign_date)),
        ("Erstellt am", de_date(lead.created_at, with_time=True)),
        ("Letzte Aktivität", de_date(lead.last_activity, with_time=True)),
        ("Lead-Akte", _link(lead.lead_url, "Im Lead-Tool öffnen") if lead.lead_url else ""),
        ("Lead-ID", lead.id),
    ]
    story.append(_kv_table(kv, st, width))

    if lead.score_components or lead.score_disqualifiers or lead.score_version:
        story.append(CondPageBreak(120))
        heading = "Bewertung im Detail" + (f" · Regeln {lead.score_version}" if lead.score_version else "")
        story.append(_section(heading, st))
        if lead.score_components:
            rows: list[list[Any]] = [
                [Paragraph(h, st["head"]) for h in ("Kriterium", "Wert", "", "Gewicht", "Begründung")]
            ]
            for c in lead.score_components:
                value = c.get("value")
                v = value if isinstance(value, int | float) else None
                weight = c.get("weight")
                rows.append(
                    [
                        Paragraph(_p(c["label"]) or "–", st["cell_strong"]),
                        Paragraph("–" if v is None else f"{v:g}", st["cell_mono"]),
                        _bar(56, (v or 0) / 100),
                        Paragraph("–" if not isinstance(weight, int | float) else f"{weight:g}", st["cell_mono"]),
                        Paragraph(_p(c["reason"]) or "–", st["cell"]),
                    ]
                )
            t = Table(
                rows, colWidths=[width * 0.24, 30, 64, 44, width - width * 0.24 - 138], repeatRows=1, splitByRow=1
            )
            t.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(brand.INK)),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("VALIGN", (2, 1), (2, -1), "MIDDLE"),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(brand.MIST)]),
                        ("LINEBELOW", (0, 1), (-1, -1), 0.35, colors.HexColor(brand.LINE)),
                        ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
                        ("LEFTPADDING", (0, 0), (-1, -1), 5),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ]
                )
            )
            story.append(t)
        for reason in lead.score_disqualifiers:
            story.append(Spacer(1, 4))
            story.append(Paragraph(_p(f"Ausschlussgrund: {reason}"), st["body"]))
    elif lead.score is None:
        story.append(_section("Bewertung", st))
        story.append(Paragraph("Noch nicht bewertet.", st["body"]))

    if lead.draft_subject or lead.draft_body:
        story.append(CondPageBreak(110))
        story.append(_section("Ausgewählter Entwurf" + (f" · {lead.draft_channel}" if lead.draft_channel else ""), st))
        if lead.draft_subject:
            story.append(Paragraph(f"<b>{_p(lead.draft_subject)}</b>", st["body"]))
            story.append(Spacer(1, 4))
        if lead.draft_body:
            story.append(Paragraph(_p(lead.draft_body), st["body"]))

    if lead.evidence:
        story.append(CondPageBreak(110))
        story.append(_section(f"Belege ({len(lead.evidence)})", st))
        rows = [[Paragraph(h, st["head"]) for h in ("Aussage", "Quelle", "Sicherheit")]]
        for e in lead.evidence:
            src = e["source"]
            source = _link(src, _host(src)) if src else ""
            parts = [x for x in (_p(e["key"]), source) if x]
            conf = e.get("confidence")
            rows.append(
                [
                    Paragraph(_p(e["claim"]) or "–", st["cell"]),
                    Paragraph("<br/>".join(parts) or "–", st["cell_dim"]),
                    Paragraph("–" if not isinstance(conf, int | float) else f"{round(conf * 100)} %", st["cell_mono"]),
                ]
            )
        t = Table(rows, colWidths=[width * 0.58, width * 0.3, width * 0.12], repeatRows=1, splitByRow=1)
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(brand.INK)),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(brand.MIST)]),
                    ("LINEBELOW", (0, 1), (-1, -1), 0.35, colors.HexColor(brand.LINE)),
                    ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(t)

    if lead.history:
        story.append(CondPageBreak(90))
        story.append(_section("Verlauf", st))
        rows = [
            [
                Paragraph(_p(de_date(h["at"], with_time=True)) or "–", st["cell_mono"]),
                Paragraph(_p(h["to"]) or "–", st["cell_strong"]),
                Paragraph(_p(h["reason"]) or "", st["cell_dim"]),
            ]
            for h in lead.history
        ]
        t = Table(rows, colWidths=[86, width * 0.3, width - 86 - width * 0.3], splitByRow=1)
        t.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.35, colors.HexColor(brand.LINE)),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        story.append(t)
    if not lead.detailed:
        story.append(Spacer(1, 10))
        story.append(Paragraph("Zu diesem Lead konnten keine Details (Belege, Verlauf) geladen werden.", st["small"]))
    story.append(Spacer(1, 14))
    story.append(
        KeepTogether([Paragraph(_p(f"Exportiert am {_stamp(meta)} Uhr aus der Kundensuche von Jarvis."), st["small"])])
    )
    frame = brand.Frame(kicker="Lead-Akte", stamp=_stamp(meta), footer=f"Lead-Akte · {name}"[:90], margin_x=mx)
    doc.build(story, canvasmaker=brand.frame_canvas(frame))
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
