"""Step log of one browser run: a screenshot after every step into ``<data_dir>/uptik/logs/<run>/`` and, on a
failure, the step it hung at, a last screenshot and a short DOM excerpt (scrubbed: no query strings, no long tokens,
no scripts or styles).

The log lives on the Core host only and is never sent anywhere; only the paths go into results and post events.
Old runs are pruned (``KEEP_RUNS`` newest stay).
"""

from __future__ import annotations

import contextlib
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

KEEP_RUNS = 60
DOM_EXCERPT = 1_500
_SLUG = re.compile(r"[^a-z0-9]+")
_SCRIPT = re.compile(r"<(script|style)\b.*?</\1>", re.IGNORECASE | re.DOTALL)
_SVG_PATH = re.compile(r'\sd="[^"]{40,}"')
_URL_QUERY = re.compile(r"(https?://[^\s?#\"']+)[?#][^\s\"']*")
_LONG_TOKEN = re.compile(r"[A-Za-z0-9_\-%]{40,}")
_SPACE = re.compile(r"\s+")
# Where the interesting part of the page usually is (first one that exists).
DOM_SCOPES = ('div[role="dialog"]', "main", "body")


def scrub(html: str, limit: int = DOM_EXCERPT) -> str:
    out = _SCRIPT.sub("", html or "")
    out = _SVG_PATH.sub("", out)
    out = _URL_QUERY.sub(r"\1", out)
    out = _LONG_TOKEN.sub("[…]", out)
    return _SPACE.sub(" ", out).strip()[:limit]


class StepTrace:
    """``await trace.step("name")`` after each step; ``await trace.failure(err)`` when the flow stops."""

    def __init__(self, session: Any, directory: Path | None) -> None:
        self.s = session
        self.dir = directory
        self.steps: list[dict[str, Any]] = []
        self.current = "start"

    @classmethod
    def for_run(cls, session: Any, base: Path, kind: str, ref: str, now: datetime | None = None) -> StepTrace:
        stamp = (now or datetime.now(UTC)).strftime("%Y%m%d-%H%M%S")
        name = f"{stamp}-{_SLUG.sub('-', kind.lower()).strip('-')}-{_SLUG.sub('', ref.lower())[:8]}"
        prune(base)
        return cls(session, base / name)

    async def _shot(self, name: str) -> str | None:
        if self.dir is None:
            return None
        fn = getattr(self.s, "screenshot", None)
        if fn is None:
            return None
        path = self.dir / f"{len(self.steps) + 1:02d}-{_SLUG.sub('-', name.lower()).strip('-')[:40]}.png"
        try:
            return await fn(str(path))  # type: ignore[no-any-return]
        except Exception:
            return None

    async def step(self, name: str) -> None:
        self.current = name
        shot = await self._shot(name)
        self.steps.append({"step": name, "screenshot": shot})

    async def dom_excerpt(self) -> str:
        exists, html = getattr(self.s, "exists", None), getattr(self.s, "html", None)
        if exists is None or html is None:
            return ""
        try:
            for scope in DOM_SCOPES:
                if await exists(scope):
                    return scrub(await html(scope))
        except Exception:
            return ""
        return ""

    async def failure(self, error: BaseException) -> dict[str, Any]:
        """Step, screenshot and DOM excerpt of the moment the flow stopped (for the result and the post log)."""
        step = self.current
        shot = await self._shot(f"fehler-{step}")
        self.steps.append({"step": f"Fehler bei „{step}“", "screenshot": shot})
        return {"step": step, "screenshot": shot, "dom_excerpt": await self.dom_excerpt(), "error": str(error)[:500]}

    def view(self) -> dict[str, Any]:
        return {"log_dir": str(self.dir) if self.dir else None, "steps": list(self.steps)}


def prune(base: Path, keep: int = KEEP_RUNS) -> None:
    """Drop the oldest run folders beyond ``keep`` (names start with the time stamp)."""
    if not base.is_dir():
        return
    runs = sorted((p for p in base.iterdir() if p.is_dir() and not p.is_symlink()), key=lambda p: p.name)
    for old in runs[: max(len(runs) - keep + 1, 0)]:
        with contextlib.suppress(OSError):
            shutil.rmtree(old)
