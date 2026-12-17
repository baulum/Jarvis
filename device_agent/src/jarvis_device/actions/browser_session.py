"""Browser sessions for the Core's UpTik connector (action ``browser.session``): a real browser on this computer that
stays open across several commands – open, go to, click, fill, insert text, press a key, choose a file, read text,
storage state, close.

Like ``browser.automate``: declarative steps only, no caller-supplied JavaScript, http(s) addresses only, files only
from the agent's allowed folders. The one fixed script is ``tag``: it sets the marker attribute ``data-uptik`` on
matched elements (so fields whose own attributes change while typing stay addressable) – nothing else. ``box`` only
measures (bounding box of an element and the viewport). The browser
is the installed Google Chrome (else Edge on Windows, else Playwright's Chromium) with its defaults – no stealth
switches, no changed user agent, no proxy. The login state arrives from the Core with ``open`` and goes back with
``storage_state``; the context is not persistent, nothing of it is written to disk here. Idle sessions close after
15 minutes, at most two run at once.
"""

from __future__ import annotations

import asyncio
import os
import re
import secrets
import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jarvis_device.actions.browser import available

OPS = (
    "open",
    "goto",
    "url",
    "text",
    "exists",
    "wait_for",
    "click",
    "mouse_click",
    "press_on",
    "fill",
    "insert_text",
    "press",
    "upload",
    "choose_files",
    "count",
    "attr",
    "attrs",
    "texts",
    "input_value",
    "html",
    "tag",
    "scroll_into_view",
    "wheel",
    "box",
    "statuses",
    "storage_state",
    "close",
)
MAX_SESSIONS = 2
IDLE_S = 900
MAX_TEXT = 20_000
MAX_LIST = 200
MAX_FILES = 10
TAG_RE = re.compile(r"^[a-z0-9-]{1,24}$")
TAG_SCRIPT = (
    "(els, t) => { for (const e of els) { if (!e.hasAttribute('data-uptik')) e.setAttribute('data-uptik', t); } }"
)
# Phone profile for ``open`` with ``mobile: true`` (Instagram stories/highlights need the mobile web view) – the same
# values as the Core's ``jarvis.uptik.runners.MOBILE_CONTEXT``.
MOBILE_CONTEXT: dict[str, Any] = {
    "viewport": {"width": 390, "height": 844},
    "screen": {"width": 390, "height": 844},
    "user_agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/17.5 Mobile/15E148 Safari/604.1",
    "device_scale_factor": 3,
    "is_mobile": True,
    "has_touch": True,
}
# ``open`` with ``mobile`` and ``story: true``: the same phone, but exactly 9:16 – Instagram's web story editor draws
# the picture cover-fitted on a canvas of the viewport's size, so only a 9:16 screen shows a 9:16 story whole (the
# Core's ``jarvis.uptik.runners.STORY_CONTEXT``).
STORY_VIEWPORT = {"width": 360, "height": 640}
STORY_CONTEXT: dict[str, Any] = {**MOBILE_CONTEXT, "viewport": STORY_VIEWPORT, "screen": STORY_VIEWPORT}


class SessionError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def chrome_path() -> str | None:
    if sys.platform == "darwin":
        app = "Google Chrome.app/Contents/MacOS/Google Chrome"
        cands = [Path("/Applications") / app, Path.home() / "Applications" / app]
    elif sys.platform == "win32":
        rel = Path("Google/Chrome/Application/chrome.exe")
        cands = [
            Path(r) / rel
            for r in (os.environ.get(k) for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"))
            if r
        ]
    else:
        cands = [Path(p) for p in (shutil.which(n) for n in ("google-chrome", "google-chrome-stable", "chromium")) if p]
    return next((str(p) for p in cands if p.is_file()), None)


@dataclass
class _Session:
    pw: Any
    browser: Any
    context: Any
    page: Any
    statuses: list[int] = field(default_factory=list)
    used: float = field(default_factory=time.monotonic)

    async def close(self) -> None:
        for closer in (self.context.close, self.browser.close, self.pw.stop):
            try:
                await closer()
            except Exception:  # noqa: S112 - best effort, the window may be gone already
                continue


def _sel(a: dict[str, Any]) -> str:
    v = a.get("selector")
    if not isinstance(v, str) or not v or len(v) > 500:
        raise SessionError("invalid", "selector fehlt oder ist zu lang")
    return v


async def _mouse_click(page: Any, selector: str) -> dict[str, Any]:
    """Real mouse input at the centre of the element's box (scrolled into view first); ``ok: False`` if it has none."""
    loc = page.locator(selector).first
    try:
        await loc.scroll_into_view_if_needed(timeout=10_000)
        box = await loc.bounding_box(timeout=5_000)
    except Exception as e:
        return {"ok": False, "reason": type(e).__name__}
    if not box or box["width"] < 1 or box["height"] < 1:
        return {"ok": False, "reason": "keine sichtbare Fläche"}
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    await page.mouse.move(x, y, steps=4)
    await asyncio.sleep(0.08)
    await page.mouse.down()
    await asyncio.sleep(0.06)
    await page.mouse.up()
    return {"ok": True}


class BrowserSessions:
    def __init__(self) -> None:
        self._sessions: dict[str, _Session] = {}
        self._lock = asyncio.Lock()

    async def _reap(self) -> None:
        now = time.monotonic()
        for sid, s in list(self._sessions.items()):
            if now - s.used > IDLE_S:
                self._sessions.pop(sid, None)
                await s.close()

    async def close_all(self) -> None:
        for sid in list(self._sessions):
            s = self._sessions.pop(sid)
            await s.close()

    async def handle(self, a: dict[str, Any], check_file: Any) -> Any:
        op = a.get("op")
        if op not in OPS:
            raise SessionError("invalid", f"Unbekannte Operation {op!r}")
        async with self._lock:
            await self._reap()
            if op == "open":
                return await self._open(a)
            sid = str(a.get("session") or "")
            s = self._sessions.get(sid)
            if s is None:
                raise SessionError("invalid", "Browser-Sitzung nicht (mehr) offen")
            s.used = time.monotonic()
        return await self._op(op, s, sid, a, check_file)

    async def _open(self, a: dict[str, Any]) -> dict[str, Any]:
        ok, reason = available()
        if not ok:
            raise SessionError("unavailable", reason)
        if len(self._sessions) >= MAX_SESSIONS:
            raise SessionError("failed", "Zu viele offene Browser-Sitzungen")
        from playwright.async_api import async_playwright

        headless = bool(a.get("headless", False))
        state = a.get("state") if isinstance(a.get("state"), dict) else None
        pw = await async_playwright().start()
        try:
            exe = chrome_path()
            if exe:
                browser = await pw.chromium.launch(executable_path=exe, headless=headless)
            elif sys.platform == "win32":
                browser = await pw.chromium.launch(channel="msedge", headless=headless)
            else:
                browser = await pw.chromium.launch(headless=headless)
            if a.get("mobile") is True:
                opts = dict(STORY_CONTEXT if a.get("story") is True else MOBILE_CONTEXT)
            else:
                opts = {"viewport": {"width": 1440, "height": 900}}
            context = await browser.new_context(storage_state=state, **opts)
            page = await context.new_page()
        except Exception as e:
            await pw.stop()
            raise SessionError("failed", f"Browser konnte nicht starten ({type(e).__name__})") from None
        sess = _Session(pw, browser, context, page)
        page.on("response", lambda r: sess.statuses.append(r.status) if r.status == 429 else None)
        sid = secrets.token_hex(8)
        self._sessions[sid] = sess
        return {"session": sid}

    async def _op(self, op: str, s: _Session, sid: str, a: dict[str, Any], check_file: Any) -> Any:
        page = s.page
        try:
            if op == "goto":
                url = str(a.get("url") or "")
                if not url.startswith(("https://", "http://")):
                    raise SessionError("invalid", "Nur http(s)-Adressen")
                await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
                return {"ok": True}
            if op == "url":
                return {"url": page.url}
            if op == "text":
                try:
                    txt = await page.locator(_sel(a)).first.inner_text(timeout=5_000)
                except SessionError:
                    raise
                except Exception:
                    txt = ""
                return {"text": str(txt)[:MAX_TEXT]}
            if op == "exists":
                return {"exists": bool(await page.locator(_sel(a)).count())}
            if op == "wait_for":
                ms = int(min(max(int(a.get("timeout_ms") or 15_000), 0), 600_000))
                try:
                    await page.locator(_sel(a)).first.wait_for(state="attached", timeout=ms)
                    return {"found": True}
                except Exception:
                    return {"found": False}
            if op == "click":
                await page.locator(_sel(a)).first.click(timeout=15_000)
                return {"ok": True}
            if op == "mouse_click":
                return await _mouse_click(page, _sel(a))
            if op == "press_on":
                key = str(a.get("key") or "")
                if not key or len(key) > 40:
                    raise SessionError("invalid", "key fehlt")
                await page.locator(_sel(a)).first.focus(timeout=10_000)
                await page.keyboard.press(key)
                return {"ok": True}
            if op in ("fill", "insert_text"):
                value = a.get("value")
                if not isinstance(value, str) or len(value) > 10_000:
                    raise SessionError("invalid", "value fehlt oder ist zu lang")
                loc = page.locator(_sel(a)).first
                if op == "fill":
                    await loc.fill(value, timeout=15_000)
                else:
                    await loc.click(timeout=15_000)
                    await page.keyboard.insert_text(value)
                return {"ok": True}
            if op == "press":
                key = str(a.get("key") or "")
                if not key or len(key) > 40:
                    raise SessionError("invalid", "key fehlt")
                await page.keyboard.press(key)
                return {"ok": True}
            if op == "upload":
                if isinstance(a.get("paths"), list):
                    files = [str(check_file(str(x))) for x in a["paths"][:MAX_FILES]]
                    await page.locator(_sel(a)).first.set_input_files(files, timeout=60_000)
                    return {"ok": True}
                path = check_file(str(a.get("path") or ""))
                await page.locator(_sel(a)).first.set_input_files(str(path), timeout=30_000)
                return {"ok": True}
            if op == "choose_files":
                raw = a.get("paths") if isinstance(a.get("paths"), list) else []
                files = [str(check_file(str(x))) for x in raw[:MAX_FILES]]
                if not files:
                    raise SessionError("invalid", "paths fehlt")
                ms = int(min(max(int(a.get("timeout_ms") or 10_000), 0), 60_000))
                try:
                    async with page.expect_file_chooser(timeout=ms) as info:
                        clicked = await _mouse_click(page, _sel(a))
                    chooser = await info.value
                except SessionError:
                    raise
                except Exception:
                    return {"ok": False}
                if not clicked.get("ok"):
                    return {"ok": False}
                await chooser.set_files(files if chooser.is_multiple() else files[:1], timeout=60_000)
                return {"ok": True}
            if op == "count":
                return {"count": int(await page.locator(_sel(a)).count())}
            if op in ("attr", "attrs"):
                name = str(a.get("name") or "")
                if not name or len(name) > 60:
                    raise SessionError("invalid", "name fehlt")
                loc = page.locator(_sel(a))
                if op == "attr":
                    try:
                        return {"value": await loc.first.get_attribute(name, timeout=3_000)}
                    except Exception:
                        return {"value": None}
                values = []
                for i in range(min(int(await loc.count()), MAX_LIST)):
                    v = await loc.nth(i).get_attribute(name, timeout=3_000)
                    if v is not None:
                        values.append(str(v)[:2_000])
                return {"values": values}
            if op == "texts":
                texts = await page.locator(_sel(a)).all_inner_texts()
                return {"texts": [str(t)[:2_000] for t in texts[:MAX_LIST]]}
            if op == "input_value":
                try:
                    return {"value": await page.locator(_sel(a)).first.input_value(timeout=3_000)}
                except Exception:
                    return {"value": None}
            if op == "html":
                try:
                    return {"html": str(await page.locator(_sel(a)).first.inner_html(timeout=3_000))[:MAX_TEXT]}
                except Exception:
                    return {"html": ""}
            if op == "tag":
                tag = str(a.get("tag") or "")
                if not TAG_RE.match(tag):
                    raise SessionError("invalid", "tag: 1–24 Zeichen a-z, 0-9, -")
                await page.locator(_sel(a)).evaluate_all(TAG_SCRIPT, tag)
                return {"count": int(await page.locator(f'[data-uptik="{tag}"]').count())}
            if op == "scroll_into_view":
                try:
                    await page.locator(_sel(a)).first.scroll_into_view_if_needed(timeout=5_000)
                except SessionError:
                    raise
                except Exception:
                    return {"ok": False}
                return {"ok": True}
            if op == "wheel":
                try:
                    box = await page.locator(_sel(a)).first.bounding_box(timeout=3_000)
                except SessionError:
                    raise
                except Exception:
                    box = None
                if not box:
                    return {"ok": False}
                dy = max(-2_000, min(2_000, int(a.get("dy") or 0)))
                await page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=2)
                await page.mouse.wheel(0, dy)
                return {"ok": True}
            if op == "box":
                try:
                    b = await page.locator(_sel(a)).first.bounding_box(timeout=3_000)
                except SessionError:
                    raise
                except Exception:
                    b = None
                if not b:
                    return {"box": None}
                vp = page.viewport_size or {}
                box = {k: float(b[k]) for k in ("x", "y", "width", "height")}
                return {"box": {**box, "vw": vp.get("width"), "vh": vp.get("height")}}
            if op == "statuses":
                out, s.statuses = s.statuses, []
                return {"statuses": out}
            if op == "storage_state":
                return {"state": await s.context.storage_state()}
            if op == "close":
                self._sessions.pop(sid, None)
                await s.close()
                return {"ok": True}
        except SessionError:
            raise
        except Exception as e:
            raise SessionError("failed", f"{op}: {type(e).__name__}") from None
        raise SessionError("invalid", op)
