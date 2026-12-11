"""PJE-Systems look of the lead-export PDFs: colours, type, the word mark and the page frame (header with logo on
every page, footer with "Seite X von Y").

Everything comes from PJE's own sources (see ``assets/README.md``): colours are the CSS tokens of pje-systems.de, the
type is the site's Archivo and Geist Mono, the logo is the site's vector word mark. If the bundled fonts are missing
(a stripped install), reportlab's own Vera stands in so a PDF is still produced; the logo then falls back to the
word "PJE Systems" set in the brand type – never to an invented mark.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

ASSETS = Path(__file__).with_name("assets")
LOGO_SVG = ASSETS / "pje-systems-logo.svg"
FONT_DIR = ASSETS / "fonts"

# CSS tokens of pje-systems.de (light surfaces)
INK = "#121211"
GRAPHITE = "#262522"
SLATE = "#57534C"
ASH = "#A29D93"
LINE = "#D4CEC2"
FOG = "#E7E3DA"
MIST = "#F4F2ED"
PAPER = "#FBFAF7"
ACCENT = "#B23C0B"  # accent on light ground (ember-deep)
ACCENT_SOFT = "#F6E3D8"

BRAND = "PJE Systems"


@dataclass(frozen=True)
class Fonts:
    regular: str
    medium: str
    semibold: str
    mono: str
    branded: bool  # False: Vera fallback


@cache
def fonts() -> Fonts:
    """Registers Archivo and Geist Mono once (embedded subsets: umlauts, ß, € render on every system)."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    files = {
        "PJE-Archivo": "Archivo-Regular.ttf",
        "PJE-Archivo-Medium": "Archivo-Medium.ttf",
        "PJE-Archivo-SemiBold": "Archivo-SemiBold.ttf",
        "PJE-GeistMono": "GeistMono-Regular.ttf",
    }
    try:
        for name, file in files.items():
            pdfmetrics.registerFont(TTFont(name, str(FONT_DIR / file)))
        pdfmetrics.registerFontFamily(
            "PJE-Archivo",
            normal="PJE-Archivo",
            bold="PJE-Archivo-SemiBold",
            italic="PJE-Archivo",
            boldItalic="PJE-Archivo-SemiBold",
        )
        return Fonts("PJE-Archivo", "PJE-Archivo-Medium", "PJE-Archivo-SemiBold", "PJE-GeistMono", True)
    except Exception as e:  # missing/corrupt font file: still deliver the PDF
        logger.warning("lead export: brand fonts unavailable (%s), using Vera", type(e).__name__)
        import reportlab

        base = Path(reportlab.__file__).with_name("fonts")
        pdfmetrics.registerFont(TTFont("PJE-Fallback", str(base / "Vera.ttf")))
        pdfmetrics.registerFont(TTFont("PJE-Fallback-Bold", str(base / "VeraBd.ttf")))
        pdfmetrics.registerFont(TTFont("PJE-Fallback-Mono", str(base / "VeraMono.ttf")))
        pdfmetrics.registerFontFamily("PJE-Fallback", normal="PJE-Fallback", bold="PJE-Fallback-Bold")
        return Fonts("PJE-Fallback", "PJE-Fallback-Bold", "PJE-Fallback-Bold", "PJE-Fallback-Mono", False)


# --------------------------------------------------------------------------- logo
_NUM = r"-?\d*\.?\d+(?:[eE][-+]?\d+)?"
_TOKEN = re.compile(rf"[A-Za-z]|{_NUM}")  # every command letter, so curves are noticed


@dataclass(frozen=True)
class Logo:
    width: float
    height: float
    loops: tuple[tuple[tuple[float, float], ...], ...]


def parse_path(d: str) -> list[list[tuple[float, float]]]:
    """Closed polygons of an SVG path made of straight segments (M/L/H/V/Z, absolute or relative)."""
    loops: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = []
    x = y = 0.0
    cmd = ""
    tokens = _TOKEN.findall(d)
    i = 0

    def num() -> float:
        nonlocal i
        v = float(tokens[i])
        i += 1
        return v

    while i < len(tokens):
        t = tokens[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in "Zz":
                if cur:
                    x, y = cur[0]  # SVG: after closing, the pen is back at the start of the subpath
                    loops.append(cur)
                cur = []
                continue
        if cmd in "Mm":
            nx, ny = num(), num()
            x, y = (x + nx, y + ny) if cmd == "m" else (nx, ny)
            if cur:
                loops.append(cur)
            cur = [(x, y)]
            cmd = "l" if cmd == "m" else "L"  # further pairs after M are line-tos
        elif cmd in "Ll":
            nx, ny = num(), num()
            x, y = (x + nx, y + ny) if cmd == "l" else (nx, ny)
            cur.append((x, y))
        elif cmd in "Hh":
            nx = num()
            x = x + nx if cmd == "h" else nx
            cur.append((x, y))
        elif cmd in "Vv":
            ny = num()
            y = y + ny if cmd == "v" else ny
            cur.append((x, y))
        else:  # a curve or unknown command: not supported, stop instead of drawing garbage
            raise ValueError(f"unsupported path command {cmd!r}")
    if cur:
        loops.append(cur)
    return [lp for lp in loops if len(lp) >= 3]


@cache
def logo() -> Logo | None:
    """The word mark from ``assets/pje-systems-logo.svg``; None when the file is missing or unreadable."""
    try:
        svg = LOGO_SVG.read_text(encoding="utf-8")
        vb = re.search(r'viewBox="([^"]+)"', svg)
        d = re.search(r'\sd="([^"]+)"', svg)
        if not vb or not d:
            return None
        _x, _y, w, h = (float(v) for v in vb.group(1).replace(",", " ").split())
        loops = parse_path(d.group(1))
        if not loops or w <= 0 or h <= 0:
            return None
        return Logo(w, h, tuple(tuple(lp) for lp in loops))
    except (OSError, ValueError) as e:
        logger.warning("lead export: logo unreadable (%s)", e)
        return None


def draw_logo(c: Any, x: float, y: float, height: float, color: str = INK) -> float:
    """Draws the word mark with its bottom-left corner at (x, y); returns the width used. Without the SVG the brand
    name is set in Archivo instead (clearly the company name, not a substitute mark)."""
    from reportlab.lib import colors

    mark = logo()
    c.saveState()
    c.setFillColor(colors.HexColor(color))
    if mark is None:
        f = fonts()
        size = height * 0.9
        c.setFont(f.semibold, size)
        c.drawString(x, y + height * 0.12, BRAND)
        width = float(c.stringWidth(BRAND, f.semibold, size))
        c.restoreState()
        return width
    s = height / mark.height
    p = c.beginPath()
    for loop in mark.loops:
        (x0, y0), *rest = loop
        p.moveTo(x + x0 * s, y + (mark.height - y0) * s)
        for px, py in rest:
            p.lineTo(x + px * s, y + (mark.height - py) * s)
        p.close()
    c.drawPath(p, stroke=0, fill=1, fillMode=0)  # 0 = even-odd, as in the SVG (counters of P and E stay open)
    c.restoreState()
    return mark.width * s


# --------------------------------------------------------------------------- page frame
@dataclass(frozen=True)
class Frame:
    kicker: str  # "Lead-Export", "Lead-Akte"
    stamp: str  # "11.12.2026, 11:46"
    footer: str  # "PJE Systems · Lead-Export · Alle Leads"
    margin_x: float
    header_top: float = 26.0  # distance of the logo's top from the page top
    logo_height: float = 18.0
    footer_y: float = 24.0


def frame_canvas(frame: Frame) -> Callable[..., Any]:
    """A canvas class that draws the header (logo, kicker, date) and the footer (brand, page X of Y) on every page.
    The page count is only known at the end, so pages are buffered and decorated in ``save``."""
    from reportlab.lib import colors
    from reportlab.pdfgen import canvas

    f = fonts()

    class FramedCanvas(canvas.Canvas):  # type: ignore[misc]  # reportlab ships no type information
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
                self._decorate(self._pageNumber, total)
                super().showPage()
            super().save()

        def _decorate(self, page: int, total: int) -> None:
            width, height = self._pagesize
            mx = frame.margin_x
            top = height - frame.header_top
            draw_logo(self, mx, top - frame.logo_height, frame.logo_height)
            # right side: KICKER · date, mono, tracked
            self.setFillColor(colors.HexColor(SLATE))
            label = f"{frame.kicker.upper()}   {frame.stamp}"
            size = 7.0
            spacing = 0.6
            w = self.stringWidth(label, f.mono, size) + spacing * (len(label) - 1)
            t = self.beginText(width - mx - w, top - frame.logo_height + 1.5)
            t.setFont(f.mono, size)
            t.setCharSpace(spacing)
            t.textOut(label)
            self.drawText(t)
            rule_y = top - frame.logo_height - 10
            self.setStrokeColor(colors.HexColor(LINE))
            self.setLineWidth(0.5)
            self.line(mx, rule_y, width - mx, rule_y)
            self.setStrokeColor(colors.HexColor(ACCENT))
            self.setLineWidth(1.2)
            self.line(mx, rule_y, mx + 22, rule_y)  # the brand's accent, once per page, small
            # footer
            fy = frame.footer_y
            self.setStrokeColor(colors.HexColor(LINE))
            self.setLineWidth(0.5)
            self.line(mx, fy + 11, width - mx, fy + 11)
            self.setFont(f.medium, 7.5)
            self.setFillColor(colors.HexColor(INK))
            self.drawString(mx, fy, BRAND)
            self.setFont(f.regular, 7.5)
            self.setFillColor(colors.HexColor(SLATE))
            self.drawString(mx + self.stringWidth(BRAND, f.medium, 7.5), fy, f"  ·  {frame.footer}")
            self.setFont(f.mono, 7.5)
            self.drawRightString(width - mx, fy, f"Seite {page} von {total}")

    return FramedCanvas
