"""Instagram beyond Reels, on instagram.com in the account's saved session: image posts and carousels (alt text per
image, optional pin), image stories, highlights, profile edits, archiving a post and a read-only profile snapshot.

Safety rules on top of the ones in ``base``:

* Every click in these flows goes through ``safe_click``: the target's visible text, ``aria-label``, ``title`` and
  ``value`` are read first; a target that says delete / remove (``FORBIDDEN_WORDS``, German and English) stops the
  flow before the click. There is no delete function anywhere in this module.
* Typing goes through ``safe_type``: a field whose name, id, label or placeholder points to the username is never
  touched – the profile flow has no username parameter at all.
* What the web page does not offer is reported as ``NotSupportedError`` with the places that were checked – never
  pretended. Roadblocks (captcha, checkpoint, rate limit) stop the flow via ``guard`` like everywhere else.
* A screenshot after each step goes to the run's step log (``StepTrace``).

The selectors are fallback lists, English and German, written against Instagram's web UI as of late 2026; Instagram
changes it often. A missing element names the step, the selectors and the page in the error.
"""

from __future__ import annotations

import asyncio
import contextlib
import random
import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

from jarvis.uptik.adapters.base import StageFn
from jarvis.uptik.adapters.instagram import CAPTION, NEXT, NOT_NOW, SHARE, InstagramReelsAdapter
from jarvis.uptik.images import preview_diff, same_ratio
from jarvis.uptik.model import (
    IMAGE_MEDIA,
    ForbiddenClickError,
    ManualReviewError,
    NotSupportedError,
    PermanentError,
    PublishJob,
    PublishResult,
    RetryableError,
    UptikError,
)
from jarvis.uptik.runners import BrowserSession
from jarvis.uptik.trace import StepTrace

BASE_URL = "https://www.instagram.com"
EDIT_URL = f"{BASE_URL}/accounts/edit/"
STORY_URL = f"{BASE_URL}/create/story/"
HANDLE_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
POST_RE = re.compile(r"/(p|reel|reels|tv)/([A-Za-z0-9_-]{5,40})")
COUNT_RE = re.compile(r"([\d.,]+\s*[KkMm]?)\s*(?:posts|post|beiträge|beitrag)\b", re.IGNORECASE)

# Words a click target must never carry (checked on text, aria-label, title, value – lower-cased).
FORBIDDEN_WORDS = ("löschen", "lösch", "delete", "entfernen", "remove")
# Words that mark the username field – never typed into.
USERNAME_MARKERS = ("username", "user_name", "benutzername", "nutzername")

# ---------------------------------------------------------------------------------------------- image post / carousel
IMAGE_FILE_INPUT = (
    'div[role="dialog"] input[type="file"]',
    'form input[type="file"][accept*="image"]',
    'input[type="file"][accept*="image"]',
    'input[type="file"]',
)
SELECT_FROM_COMPUTER = (
    'div[role="dialog"] button:has-text("Select from computer")',
    'div[role="dialog"] button:has-text("Vom Computer auswählen")',
    'button:has-text("Select from computer")',
    'button:has-text("Vom Computer auswählen")',
)
CROP_BUTTON = (
    'div[role="dialog"] div[role="button"]:has(svg[aria-label="Select crop"])',
    'div[role="dialog"] div[role="button"]:has(svg[aria-label="Zuschneiden auswählen"])',
    'div[role="dialog"] button:has(svg[aria-label="Select crop"])',
    'div[role="dialog"] button:has(svg[aria-label="Zuschneiden auswählen"])',
    'div[role="dialog"] svg[aria-label="Select crop"]',
    'div[role="dialog"] svg[aria-label="Zuschneiden auswählen"]',
)
CROP_ORIGINAL = (
    'div[role="dialog"] div[role="button"]:has(span:text-is("Original"))',
    'div[role="dialog"] button:has(span:text-is("Original"))',
    'div[role="dialog"] span:text-is("Original")',
)
CROP_PORTRAIT = (
    'div[role="dialog"] div[role="button"]:has(span:text-is("4:5"))',
    'div[role="dialog"] button:has(span:text-is("4:5"))',
    'div[role="dialog"] span:text-is("4:5")',
)
ACCESSIBILITY = (
    'div[role="dialog"] div[role="button"]:has-text("Accessibility")',
    'div[role="dialog"] div[role="button"]:has-text("Barrierefreiheit")',
    'div[role="dialog"] span:text-is("Accessibility")',
    'div[role="dialog"] span:text-is("Barrierefreiheit")',
)
# The alt text fields (one per image, in display order, below „Accessibility/Barrierefreiheit“). Live finding of
# 2026-12-17: a field *loses* its placeholder while it has focus and once it holds text (floating label), so
# "placeholder >> nth=i" points at a different field after every click. The fields are therefore tagged once
# (``data-uptik="alt"``, ``BrowserSession.tag``) while they are all idle, and addressed by that tag from then on.
_ALT_WORDS = ("alt text", "alt-text", "alternativtext", "alternative text", "alternativer text")
ALT_FIELDS = tuple(
    f'div[role="dialog"] {tag}[{attr}*="{word}" i]'
    for attr in ("placeholder", "aria-label")
    for tag in ("input", "textarea")
    for word in _ALT_WORDS
)
ALT_FIELD = ", ".join(ALT_FIELDS)
ALT_TAG = "alt"
ALT_TAGGED = f'div[role="dialog"] [data-uptik="{ALT_TAG}"]'
ALT_SCROLL_ROUNDS = 8  # wheel steps over the side panel while looking for a field that is not rendered yet
IMAGE_DONE = (
    'text="Your post has been shared."',
    'text="Your post has been shared"',
    'text="Dein Beitrag wurde geteilt."',
    'text="Dein Beitrag wurde geteilt"',
    'text="Post shared"',
    'text="Beitrag geteilt"',
    'img[alt="Animated checkmark"]',
    'img[alt="Animiertes Häkchen"]',
)

# ---------------------------------------------------------------------------------------------- profile grid
GRID = 'main a[href*="/p/"], main a[href*="/reel/"]'
GRID_PINNED = ", ".join(
    f'main a[href*="/{kind}/"]:has(svg[aria-label*="{label}" i])'
    for kind in ("p", "reel")
    for label in ("Pinned", "angeheftet", "Angepinnt")
)
PROFILE_NAV = (
    'a[href^="/"]:has(img[alt*="profile picture" i])',
    'a[href^="/"]:has(img[alt*="Profilbild" i])',
)
HIGHLIGHT_ITEMS = (
    'main li:has(img[alt*="highlight" i])',
    'main li:has(img[alt*="Highlight" i])',
    'main [role="menuitem"]:has(canvas)',
    'main ul:has(svg[aria-label="Plus icon"]) li',  # the tray with the „New“ entry (live 2026-12-17)
    'main ul:has(svg[aria-label="Plus-Symbol"]) li',
)
NOT_FOUND = (
    'text="Sorry, this page isn\'t available."',
    'text="Diese Seite ist leider nicht verfügbar."',
    'text="Post isn\'t available"',
    'text="Beitrag nicht verfügbar"',
)

# ---------------------------------------------------------------------------------------------- post menu: pin, archive
MORE_OPTIONS = (
    'article div[role="button"]:has(svg[aria-label="More options"])',
    'article div[role="button"]:has(svg[aria-label="Weitere Optionen"])',
    'main div[role="button"]:has(svg[aria-label="More options"])',
    'main div[role="button"]:has(svg[aria-label="Weitere Optionen"])',
    'div[role="button"]:has(svg[aria-label="More options"])',
    'div[role="button"]:has(svg[aria-label="Weitere Optionen"])',
)
UNPIN = (
    'div[role="dialog"] button:has-text("Unpin")',
    'div[role="dialog"] button:has-text("Nicht mehr anheften")',
    'div[role="dialog"] button:has-text("Vom Profil lösen")',
    'div[role="dialog"] button:has-text("Loslösen")',
)
PIN = (
    'div[role="dialog"] button:has-text("Pin to your profile")',
    'div[role="dialog"] button:has-text("An dein Profil anheften")',
    'div[role="dialog"] button:has-text("Im Profil anheften")',
    'div[role="dialog"] div[role="button"]:has-text("Pin to your profile")',
    'div[role="dialog"] div[role="button"]:has-text("An dein Profil anheften")',
    'div[role="dialog"] button:has-text("Anheften")',
)
PIN_CONFIRM = (
    'div[role="dialog"] button:text-is("Pin")',
    'div[role="dialog"] button:text-is("Anheften")',
    'div[role="dialog"] button:text-is("Pin post")',
    'div[role="dialog"] button:text-is("Beitrag anheften")',
)
ARCHIVE = (
    'div[role="dialog"] button:text-is("Archive")',
    'div[role="dialog"] button:text-is("Archivieren")',
    'div[role="dialog"] button:has-text("Archive")',
    'div[role="dialog"] button:has-text("Archivieren")',
    'div[role="dialog"] div[role="button"]:has-text("Archive")',
    'div[role="dialog"] div[role="button"]:has-text("Archivieren")',
)
ARCHIVE_CONFIRM = (
    'div[role="dialog"] button:text-is("Archive")',
    'div[role="dialog"] button:text-is("Archivieren")',
)

# ---------------------------------------------------------------------------------------------- story (mobile view)
STORY_TRIGGER = (
    'a[href="/create/story/"]',
    '[role="button"]:has(svg[aria-label="New story"])',
    '[role="button"]:has(svg[aria-label="Neue Story"])',
    'div[role="button"]:has-text("Your story")',
    'div[role="button"]:has-text("Deine Story")',
    'button:has-text("Your story")',
    'button:has-text("Deine Story")',
)
STORY_FILE_INPUT = ('input[type="file"][accept*="image"]', 'input[type="file"]')
# The story editor of the mobile web view (live 2026-12-17): a white pill at the bottom with the profile picture and
# „Share story“ (German UI: „Story teilen“); older/other variants say „Add to your story“. Never „Your story“ /
# „Deine Story“: that is the story tray entry of the feed (``STORY_TRIGGER``), not the share button.
_STORY_SHARE_LABELS = (
    "Share story",
    "Story teilen",
    "Add to your story",
    "Zu deiner Story hinzufügen",
    "Share to story",
    "In deiner Story teilen",
)
STORY_SHARE = (
    *(f'div[role="button"]:has(span:text-is("{t}"))' for t in _STORY_SHARE_LABELS[:2]),
    *(f'button:has-text("{t}")' for t in _STORY_SHARE_LABELS),
    *(f'div[role="button"]:has-text("{t}")' for t in _STORY_SHARE_LABELS),
    *(f'[role="button"][aria-label="{t}"]' for t in _STORY_SHARE_LABELS[:4]),
    *(f'span:text-is("{t}")' for t in _STORY_SHARE_LABELS[:4]),
)
# The chosen picture is on screen (the share pill can show before the preview has loaded).
STORY_PREVIEW = ('img[src^="blob:"]', 'img[src^="data:"]', "canvas", "video")
# The editor surface the picture is drawn on. Live 2026-12-17: a <canvas> exactly the size of the viewport that draws
# the picture *cover*-fitted – whatever does not fit the surface's aspect ratio is cut off at the sides (or top and
# bottom). Measured before every share; see ``check_story_fit``.
STORY_SURFACE = ("canvas", 'img[src^="blob:"]', 'img[src^="data:"]', "video")
STORY_SURFACE_MIN = 50  # px – smaller matches are icons, not the editor
# Mean grey difference (0…1) between the preview and the picture shown whole. Calibrated live 2026-12-17 on the
# editor: whole picture 0.00003, the same picture cover-cropped on a 390×844 screen 0.089.
PREVIEW_MAX_DIFF = 0.03
STORY_DONE = (
    'text="Your story has been shared."',
    'text="Added to your story"',
    'text="Deine Story wurde geteilt."',
    'text="Zu deiner Story hinzugefügt"',
)

# ---------------------------------------------------------------------------------------------- highlight
NEW_HIGHLIGHT = (
    'main [role="menuitem"]:has(svg[aria-label="Plus icon"])',
    'main [role="button"]:has(svg[aria-label="Plus icon"])',
    'main [role="menuitem"]:has(svg[aria-label="Plus-Symbol"])',
    'main [role="button"]:has(svg[aria-label="Plus-Symbol"])',
    'main li:has(svg[aria-label="Plus icon"])',
    'main li:has(svg[aria-label="Plus-Symbol"])',
    'main [role="menuitem"]:has-text("New")',
    'main [role="menuitem"]:has-text("Neu")',
)
# Live 2026-12-17 (desktop): „New Highlight“ → name field (no placeholder; name="highlightName",
# aria-label="Highlight Name") → „Next“ → „Stories“: a grid of story tiles, newest first, with *all* archived stories
# below today's → „Next“ → „Select Cover“ (only the chosen stories, no upload) → „Done“.
HIGHLIGHT_NAME = (
    'div[role="dialog"] input[name="highlightName"]',
    'div[role="dialog"] input[aria-label="Highlight Name" i]',
    'div[role="dialog"] input[aria-label*="Highlight" i]',
    'div[role="dialog"] input[placeholder*="Highlight" i]',
    'div[role="dialog"] input[aria-label*="Name" i]',
    'div[role="dialog"] input[placeholder*="Name" i]',
    'div[role="dialog"] input[type="text"]',
)
# A story tile: role=button whose first child shows the story as background image. The first tile of each day carries
# a date badge („17 Dec 2026“, the year only at the top and where it changes; German „17. Dez.“), later tiles of the
# same day carry none. A chosen tile shows a check mark (svg „Check“).
STORY_TILE = 'div[role="dialog"] div[role="button"]:has(> div[style*="background-image"])'
STORY_TILES = (
    STORY_TILE,
    'div[role="dialog"] [role="checkbox"]',
    'div[role="dialog"] div[role="button"]:has(img)',
)
STORY_PICK = STORY_TILES  # older name
CHECK_LABELS = ("Check", "Häkchen", "Ausgewählt", "Selected")
PICK_TAG = "hl-pick"
COVER_STEP = (
    'div[role="dialog"] h2:text-is("Select Cover")',
    'div[role="dialog"] h2:text-is("Titelbild auswählen")',
    'div[role="dialog"] h2:text-is("Cover auswählen")',
    'div[role="dialog"] img[alt="Cover photo for highlight"]',
    'div[role="dialog"] img[alt*="Titelbild" i]',
)
COVER_FILE_INPUT = ('div[role="dialog"] input[type="file"][accept*="image"]', 'div[role="dialog"] input[type="file"]')
COVER_EDIT = (
    'div[role="dialog"] button:has-text("Edit cover")',
    'div[role="dialog"] button:has-text("Titelbild bearbeiten")',
    'div[role="dialog"] button:has-text("Cover bearbeiten")',
    'div[role="dialog"] div[role="button"]:has-text("Edit cover")',
)
DIALOG_DONE = (
    'div[role="dialog"] div[role="button"]:text-is("Done")',
    'div[role="dialog"] div[role="button"]:text-is("Fertig")',
    'div[role="dialog"] button:has-text("Done")',
    'div[role="dialog"] button:has-text("Fertig")',
    'div[role="dialog"] div[role="button"]:has-text("Done")',
    'div[role="dialog"] div[role="button"]:has-text("Fertig")',
)
HIGHLIGHT_NAME_MAX = 15
_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "mär": 3, "mae": 3, "apr": 4, "may": 5, "mai": 5, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "oct": 10, "okt": 10, "nov": 11, "dec": 12, "dez": 12,
}  # fmt: skip

# ---------------------------------------------------------------------------------------------- profile edit
NAME_INPUT = (
    'input[name="first_name"]',
    "input#pepName",
    'form input[aria-label="Name"]',
    'form input[placeholder="Name"]',
)
BIO_INPUT = (
    "textarea#pepBio",
    'textarea[name="biography"]',
    'textarea[aria-label="Bio"]',
    'textarea[aria-label*="Steckbrief" i]',
    "form textarea",
)
WEBSITE_INPUT = (
    "input#pepWebsite",
    'input[name="external_url"]',
    'input[aria-label="Website"]',
    'input[placeholder="Website"]',
    'input[placeholder="Webseite"]',
)
CATEGORY_INPUT = (
    'input[name="category"]',
    'select[name="category"]',
    'input[aria-label="Category"]',
    'input[aria-label="Kategorie"]',
)
AVATAR_INPUT = (
    'form input[type="file"][accept*="image"]',
    'input[type="file"][accept*="image/jpeg"]',
    'input[type="file"][accept*="image"]',
)
AVATAR_TRIGGER = (
    'button:has-text("Change photo")',
    'button:has-text("Foto ändern")',
    'button:has-text("Profilbild ändern")',
    'div[role="button"]:has-text("Change photo")',
    'div[role="button"]:has-text("Foto ändern")',
)
AVATAR_UPLOAD = (
    'div[role="dialog"] button:has-text("Upload photo")',
    'div[role="dialog"] button:has-text("Foto hochladen")',
)
AVATAR_SAVED = (
    'text="Profile photo added."',
    'text="Profile photo updated."',
    'text="Profilbild hinzugefügt."',
    'text="Profilbild aktualisiert."',
)
PROFILE_SUBMIT = (
    'form div[role="button"]:has-text("Submit")',
    'form div[role="button"]:has-text("Senden")',
    'form button[type="submit"]',
    'div[role="button"]:text-is("Submit")',
    'div[role="button"]:text-is("Senden")',
    'button:text-is("Absenden")',
)
PROFILE_SAVED = (
    'text="Profile saved."',
    'text="Profile saved"',
    'text="Profil gespeichert."',
    'text="Profil gespeichert"',
)
NAME_MAX, BIO_MAX, WEBSITE_MAX = 30, 150, 200


def canonical_post_url(url: str) -> str | None:
    """Any post/reel address (also /<user>/p/<code>/) → https://www.instagram.com/p|reel/<code>/; None if none."""
    m = POST_RE.search(url or "")
    if not m:
        return None
    kind = "reel" if m.group(1) in ("reel", "reels") else ("tv" if m.group(1) == "tv" else "p")
    return f"{BASE_URL}/{kind}/{m.group(2)}/"


def shortcode(url: str) -> str | None:
    m = POST_RE.search(url or "")
    return m.group(2) if m else None


def handle_from_href(href: str | None) -> str | None:
    h = (href or "").strip("/").split("/")[0] if href and href.startswith("/") else ""
    return h if HANDLE_RE.match(h) and h not in ("accounts", "explore", "direct", "reels", "p", "reel") else None


class CropDetectedError(PermanentError):
    """The story preview would not show the whole picture – stopped before „Share“, nothing was shared. ``details``
    carries what was measured (``surface`` = editor size in CSS px, ``image`` = picture size, ``preview_diff``)."""

    def __init__(self, message: str, *, code: str = "crop_detected", details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code=code)
        self.details: dict[str, Any] = details or {}


class InstagramAdapter(InstagramReelsAdapter):
    """Instagram with images, stories, highlights and the profile; videos still go through the Reels flow."""

    supports_images = True
    pause_ms = 900

    # ------------------------------------------------------------------ helpers
    async def pause(self, s: BrowserSession, ms: int | None = None) -> None:
        """A human pause between steps (like the waits of the Reels flow, slightly varied)."""
        base = ms or self.pause_ms
        await s.wait(random.randint(int(base * 0.8), int(base * 1.25)))  # noqa: S311 - not security relevant

    async def check_target(self, s: BrowserSession, selector: str, what: str) -> None:
        """Abort before a click on anything that says delete / remove – whatever selector led there."""
        seen = [await s.text(selector)]
        for name in ("aria-label", "title", "value"):
            seen.append(await s.attr(selector, name) or "")
        low = " ".join(seen).lower()
        for word in FORBIDDEN_WORDS:
            if word in low:
                raise ForbiddenClickError(
                    f"{self.label}: Abbruch vor „{what}“ – das Ziel enthält „{word}“. Jarvis klickt nie "
                    "Löschen/Entfernen; nichts wurde angeklickt."
                )

    async def safe_click(self, s: BrowserSession, selector: str, what: str) -> None:
        await self.check_target(s, selector, what)
        await self.mouse_click(s, selector, what)

    async def check_field(self, s: BrowserSession, selector: str, what: str) -> None:
        seen = []
        for name in ("name", "id", "aria-label", "placeholder", "autocomplete"):
            seen.append(await s.attr(selector, name) or "")
        low = " ".join(seen).lower()
        if any(m in low for m in USERNAME_MARKERS):
            raise ForbiddenClickError(f"{self.label}: „{what}“ ist das Benutzername-Feld – wird nie bearbeitet")

    async def safe_type(self, s: BrowserSession, selector: str, value: str, what: str) -> None:
        await self.check_field(s, selector, what)
        await s.click(selector)
        await s.press("ControlOrMeta+a")
        await s.press("Backspace")
        if value:
            await s.insert_text(selector, value)

    async def need(self, s: BrowserSession, selectors: Sequence[str], what: str, timeout_ms: int = 15_000) -> str:
        sel = await self.first(s, selectors, timeout_ms)
        if sel is None:
            await self.guard(s)  # a roadblock instead of the element is a manual review, not a selector retry
            raise await self.step_error(s, f"{what} nicht gefunden", tuple(selectors))
        return sel

    async def open_page(self, s: BrowserSession, url: str, *, dismiss: bool = True) -> None:
        """Go to ``url``, check for roadblocks and the login; ``dismiss`` declines a "Not now" prompt (off for the
        read-only snapshot, which never clicks)."""
        await s.goto(url)
        await self.pause(s, 2_500)
        await self.guard(s)
        await self.require_login(s)
        if not dismiss:
            return
        not_now = await self.first(s, NOT_NOW, 1_500)  # "Turn on notifications?" / "Use the app" – declining is safe
        if not_now:
            await self.safe_click(s, not_now, "Jetzt nicht")
            await self.pause(s, 600)

    def profile_page(self, handle: str) -> str:
        return f"{BASE_URL}/{handle.lstrip('@')}/"

    async def own_handle(self, s: BrowserSession, known: str = "") -> str:
        """The account's @name: the stored one, else the profile link of the navigation ("" if not found)."""
        known = (known or "").strip().lstrip("@")
        if HANDLE_RE.match(known):
            return known
        await self.open_page(s, self.upload_url)
        for sel in PROFILE_NAV:
            if await s.exists(sel):
                h = handle_from_href(await s.attr(sel, "href"))
                if h:
                    return h
        return ""

    async def handle(self, s: BrowserSession) -> str:
        """After the login: the @name from the navigation's profile link (best effort, never fails the login)."""
        try:
            for sel in PROFILE_NAV:
                if await s.exists(sel):
                    h = handle_from_href(await s.attr(sel, "href"))
                    if h:
                        return h
        except Exception:
            return ""
        return ""

    async def grid(self, s: BrowserSession) -> list[dict[str, Any]]:
        """Profile grid in display order: canonical URL and whether the entry is pinned (current page only)."""
        pinned = {shortcode(h) for h in await s.attrs(GRID_PINNED, "href")}
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for href in await s.attrs(GRID, "href"):
            code, url = shortcode(href), canonical_post_url(href)
            if code and url and code not in seen:
                seen.add(code)
                out.append({"url": url, "shortcode": code, "pinned": code in pinned})
        return out

    async def read_grid(self, s: BrowserSession, handle: str) -> list[dict[str, Any]]:
        await self.open_page(s, self.profile_page(handle))
        await self.pause(s, 1_500)
        return await self.grid(s)

    # ------------------------------------------------------------------ publish (queue): video → Reels, images → here
    async def publish(self, s: BrowserSession, job: PublishJob, on_stage: StageFn) -> PublishResult:
        if job.media_type in IMAGE_MEDIA:
            return await self.publish_images(s, job, on_stage)
        return await super().publish(s, job, on_stage)

    async def upload_into_dialog(self, s: BrowserSession, paths: list[str]) -> None:
        """The hidden file field of the create dialog (``set_input_files``), else the file chooser of "Select from
        computer"."""
        inp = await self.first(s, IMAGE_FILE_INPUT, 20_000)
        if inp is not None:
            await s.upload_files(inp, paths)
            return
        trigger = await self.first(s, SELECT_FROM_COMPUTER, 10_000)
        if trigger is None:
            await self.guard(s)
            raise await self.step_error(s, "Upload-Feld nicht gefunden (Beitrag angeklickt)", IMAGE_FILE_INPUT)
        await self.check_target(s, trigger, "Vom Computer auswählen")
        if not await s.choose_files(trigger, paths):
            raise await self.step_error(s, "Datei-Dialog öffnete sich nicht", trigger)

    async def set_crop_original(self, s: BrowserSession) -> None:
        """The web dialog crops to 1:1 by default – switch to the image's own ratio (else 4:5) before going on."""
        btn = await self.need(s, CROP_BUTTON, "Zuschnitt-Auswahl")
        await self.safe_click(s, btn, "Zuschnitt auswählen")
        await self.pause(s, 800)
        opt = await self.first(s, CROP_ORIGINAL, 5_000) or await self.first(s, CROP_PORTRAIT, 2_000)
        if opt is None:
            raise await self.step_error(s, "Seitenverhältnis „Original“/„4:5“ nicht gefunden", CROP_ORIGINAL)
        await self.safe_click(s, opt, "Original-Seitenverhältnis")
        await self.pause(s, 800)

    # ------------------------------------------------------------------ alt texts
    async def count_alt_fields(self, s: BrowserSession, state: dict[str, Any]) -> int:
        """Tag the alt text fields that are rendered now and return how many carry the tag. Without ``tag`` (an
        older Device Agent) the plain match count of the untagged selector is returned (``state["tagless"]``)."""
        if not state.get("tagless"):
            try:
                return int(await s.tag(ALT_FIELD, ALT_TAG))
            except (ManualReviewError, ForbiddenClickError):
                raise
            except Exception:
                state["tagless"] = True
        return await s.count(ALT_FIELD)

    async def scroll_panel(self, s: BrowserSession, anchor: str) -> None:
        """Bring more of the dialog's side panel into view: the last known field (or the „Accessibility“ row) into
        view, then one wheel step over it – a virtualised panel renders the next rows only after that."""
        for op in ("scroll_into_view", "wheel"):
            try:
                if op == "scroll_into_view":
                    await s.scroll_into_view(anchor)
                else:
                    await s.wheel(anchor, 400)
            except Exception:  # noqa: S112 - scrolling is best effort; the next count tells whether it helped
                continue
        await self.pause(s, 500)

    async def open_alt_section(self, s: BrowserSession, state: dict[str, Any]) -> int:
        """Expand „Accessibility/Barrierefreiheit“ (only if no field is visible yet – a second click would close it)
        and return the number of alt text fields found. 0 = section or fields not found."""
        n = await self.count_alt_fields(s, state)
        if n:
            return n
        acc = await self.first(s, ACCESSIBILITY, 15_000)
        if acc is None:
            return 0
        for _ in range(2):
            await self.scroll_panel(s, acc)
            await self.safe_click(s, acc, "Barrierefreiheit")
            await self.pause(s, 800)
            for _ in range(3):
                n = await self.count_alt_fields(s, state)
                if n:
                    return n
                await self.scroll_panel(s, acc)
        return 0

    async def alt_field(self, s: BrowserSession, i: int, state: dict[str, Any]) -> str | None:
        """The selector of image ``i``'s field (0-based), scrolling the panel until it is rendered; None if never.

        Tagged: ``[data-uptik="alt"] >> nth=i`` – stable whatever the field shows. Untagged fallback: only empty,
        unfocused fields match the placeholder, so the index is the number of earlier fields still empty."""
        for _ in range(ALT_SCROLL_ROUNDS + 1):
            n = await self.count_alt_fields(s, state)
            if state.get("tagless"):
                k = sum(1 for j in range(i) if j not in state["filled"])
                if n > k:
                    return f"{ALT_FIELD} >> nth={k}"
            elif n > i:
                return f"{ALT_TAGGED} >> nth={i}"
            last = f"{ALT_TAGGED if not state.get('tagless') else ALT_FIELD} >> nth={n - 1}" if n else ""
            await self.scroll_panel(s, last or (await self.first(s, ACCESSIBILITY, 1_000) or 'div[role="dialog"]'))
        return None

    async def fill_alt(self, s: BrowserSession, i: int, alt: str, state: dict[str, Any]) -> bool:
        """Fill image ``i``'s field with ``fill()`` (one resolution of the selector, no click that moves focus) and
        read it back. False if the field cannot be found or does not hold the text afterwards."""
        sel = await self.alt_field(s, i, state)
        if sel is None:
            return False
        await self.check_field(s, sel, f"Alt-Text Bild {i + 1}")
        with contextlib.suppress(Exception):
            await s.scroll_into_view(sel)
        if state.get("tagless"):
            before = await s.count(ALT_FIELD)
            if (await s.input_value(sel) or "").strip():
                return False  # not an empty field: the fallback index no longer fits the page
            await s.fill(sel, alt)
            await self.pause(s, 400)
            if await s.count(ALT_FIELD) != before - 1:  # the filled field left the "empty" set – else unsure
                return False
            state["filled"].add(i)
            return True
        if (await s.input_value(sel) or "").strip() != alt:  # fill() replaces whatever the field held
            await s.fill(sel, alt)
            await self.pause(s, 400)
        ok = (await s.input_value(sel) or "").strip() == alt.strip()
        if ok:
            state["filled"].add(i)
        return ok

    async def set_alt_texts(self, s: BrowserSession, alts: list[str], images: int) -> list[int]:
        """Set the alt text of every image that has one; returns the image numbers (1-based) whose alt text could
        not be set. Never raises for a missing field – the post goes out and the caller reports the gap; a
        roadblock or a forbidden target still stops the flow (before „Teilen“, so nothing is half published)."""
        wanted = [i for i, a in enumerate(alts[:images]) if a]
        if not wanted:
            return []
        state: dict[str, Any] = {"filled": set()}
        if not await self.open_alt_section(s, state):
            await self.guard(s)
            return [i + 1 for i in wanted]
        missing: list[int] = []
        for i in wanted:
            try:
                ok = await self.fill_alt(s, i, alts[i], state)
            except (ManualReviewError, ForbiddenClickError):
                raise
            except Exception:
                await self.guard(s)
                ok = False
            if not ok:
                missing.append(i + 1)
        return missing

    async def publish_images(self, s: BrowserSession, job: PublishJob, on_stage: StageFn) -> PublishResult:
        tr: StepTrace = job.trace or StepTrace(s, None)
        paths = list(job.media_paths)
        if not 1 <= len(paths) <= 10:
            raise PermanentError(f"{self.label}: 1–10 Bilder nötig, {len(paths)} angegeben")
        handle = await self.own_handle(s, job.handle)
        before: list[dict[str, Any]] = []
        if handle:
            before = await self.read_grid(s, handle)
            await tr.step("Profil vorher")
        await self.open_page(s, self.upload_url)
        await tr.step("Startseite")
        await self.open_upload_dialog(s)
        await tr.step("Erstellen-Dialog offen")
        await on_stage("uploading")
        await self.upload_into_dialog(s, paths)
        await self.pause(s, 3_000)
        await self.guard(s)
        await tr.step(f"{len(paths)} Bild(er) hochgeladen")
        await self.set_crop_original(s)
        await tr.step("Zuschnitt Original")
        for step in ("Zuschnitt", "Bearbeiten"):
            nxt = await self.need(s, NEXT, f"Weiter ({step})", 60_000)
            await self.safe_click(s, nxt, f"Weiter ({step})")
            await self.pause(s, 1_500)
            await self.guard(s)
            await tr.step(f"Weiter nach {step}")
        await on_stage("details")
        await self.replace_text(s, CAPTION, job.content.text(), "Bildunterschrift")
        await tr.step("Bildunterschrift")
        alt_missing: list[int] = []
        if any(a.strip() for a in job.alt_texts):
            alt_missing = await self.set_alt_texts(s, [a.strip() for a in job.alt_texts], len(paths))
            await tr.step(f"Alt-Texte (fehlen: {alt_missing})" if alt_missing else "Alt-Texte")
        await self.advanced_settings(s, job.content.options)
        share = await self.need(s, SHARE, "Teilen-Knopf", 30_000)
        await self.check_target(s, share, "Teilen")
        await tr.step("vor dem Teilen")
        await self.submit(s, on_stage, share)
        if not await self.wait_confirmed(s, IMAGE_DONE, (), 300_000):
            raise RetryableError("Instagram hat die Veröffentlichung nicht bestätigt", code="unconfirmed")
        await tr.step("geteilt")
        result = await self.after_publish(s, job, handle, before, tr)
        if alt_missing:  # the post is out; the gap is reported, not hidden
            warning = f"alt_text_missing: {alt_missing}"
            result.details["alt_text_missing"] = alt_missing
            result.details.setdefault("warnings", []).append(warning)
            result.note = "; ".join(x for x in (warning, result.note) if x)
        return result

    async def after_publish(
        self, s: BrowserSession, job: PublishJob, handle: str, before: list[dict[str, Any]], tr: StepTrace
    ) -> PublishResult:
        """The post is out: find its address in the grid, pin it if wanted. Nothing here may fail the post."""
        result = PublishResult(url=self.profile_page(handle) if handle else None)
        notes: list[str] = []
        try:
            url = await self.find_new_post(s, handle, before) if handle else None
            if url:
                result.url = url
                await tr.step("Beitrags-URL ermittelt")
            else:
                notes.append("Beitrags-URL nicht ermittelt (im Profil prüfen)")
            if job.content.options.get("pin_after_publish"):
                if url:
                    pin = await self.pin_post(s, url, tr, handle)
                    result.details["pin"] = pin
                    if pin.get("verified") is False:
                        notes.append("Anheften nicht bestätigt")
                else:
                    notes.append("nicht angeheftet (URL unbekannt)")
        except ManualReviewError as e:
            result.roadblock = e
            notes.append(f"nach dem Teilen gestoppt: {e}")
        except UptikError as e:
            notes.append(f"nach dem Teilen: {e}")
        result.note = "; ".join(notes)
        return result

    async def find_new_post(self, s: BrowserSession, handle: str, before: list[dict[str, Any]]) -> str | None:
        """The grid entry that was not there before (a new post shows up after a few seconds). With no readable
        grid before, only an otherwise empty profile counts – never a guess that could pin someone else's post."""
        known = {e["shortcode"] for e in before}
        for attempt in range(6):
            if attempt:
                await self.pause(s, 10_000)
            after = await self.read_grid(s, handle)
            new = [e for e in after if e["shortcode"] not in known]
            if before and new:
                return str(new[0]["url"])
            if not before and len(after) == 1:
                return str(after[0]["url"])
        return None

    # ------------------------------------------------------------------ post menu: pin and archive
    async def open_post_menu(self, s: BrowserSession, url: str, tr: StepTrace) -> None:
        await self.open_page(s, url)
        if await self.first(s, NOT_FOUND, 1_000):
            raise PermanentError(f"{self.label}: Beitrag {url} nicht gefunden (falsche URL oder nicht verfügbar)")
        await tr.step("Beitrag geöffnet")
        more = await self.need(s, MORE_OPTIONS, "„…“ (Weitere Optionen)")
        await self.safe_click(s, more, "Weitere Optionen")
        await self.pause(s, 1_000)
        await self.guard(s)
        await tr.step("Menü offen")

    async def pin_post(self, s: BrowserSession, url: str, tr: StepTrace, handle: str = "") -> dict[str, Any]:
        """„…“ → „An dein Profil anheften“; verified in the profile grid when the handle is known."""
        await self.open_post_menu(s, url, tr)
        if await self.first(s, UNPIN, 1_500):
            await s.press("Escape")
            return {"status": "already_pinned", "url": url, "verified": True}
        pin = await self.first(s, PIN, 5_000)
        if pin is None:
            await s.press("Escape")
            raise NotSupportedError(f"{self.label}: Im Menü des Beitrags gibt es kein „Anheften“")
        await self.safe_click(s, pin, "Anheften")
        await self.pause(s, 1_200)
        confirm = await self.first(s, PIN_CONFIRM, 2_000)
        if confirm:
            await self.safe_click(s, confirm, "Anheften bestätigen")
            await self.pause(s, 1_200)
        await self.guard(s)
        await tr.step("angeheftet")
        verified: bool | None = None
        code = shortcode(url)
        if handle:
            grid = await self.read_grid(s, handle)
            if grid:
                verified = any(e["shortcode"] == code and e["pinned"] for e in grid)
            await tr.step("Profil nachher")
        return {"status": "pinned", "url": url, "verified": verified}

    async def archive_post(self, s: BrowserSession, url: str, tr: StepTrace, handle: str = "") -> dict[str, Any]:
        """„…“ → „Archivieren“. Every click is checked first – „Löschen/Delete“ is never pressed."""
        code = shortcode(url)
        before: list[dict[str, Any]] = []
        if handle:
            before = await self.read_grid(s, handle)
            await tr.step("Profil vorher")
        await self.open_post_menu(s, url, tr)
        arch = await self.first(s, ARCHIVE, 5_000)
        if arch is None:
            await s.press("Escape")
            raise NotSupportedError(f"{self.label}: Im Menü des Beitrags gibt es kein „Archivieren“")
        await self.safe_click(s, arch, "Archivieren")
        await self.pause(s, 1_500)
        confirm = await self.first(s, ARCHIVE_CONFIRM, 2_000)
        if confirm:
            await self.safe_click(s, confirm, "Archivieren bestätigen")
            await self.pause(s, 1_500)
        await self.guard(s)
        await tr.step("archiviert")
        verified: bool | None = None
        if handle and any(e["shortcode"] == code for e in before):
            after = await self.read_grid(s, handle)
            verified = bool(after) and all(e["shortcode"] != code for e in after)
            await tr.step("Profil nachher")
        return {"status": "archived", "url": url, "verified": verified}

    # ------------------------------------------------------------------ story (mobile view)
    async def publish_story(
        self,
        s: BrowserSession,
        path: str,
        tr: StepTrace,
        *,
        size: tuple[int, int] | None = None,
        source: str | None = None,
    ) -> dict[str, Any]:
        """Story from ``path`` (as the browser sees it). ``size`` is the picture's width × height, ``source`` the same
        file on the Core host (for the screenshot comparison; None on Sir's computer, which sends no screenshots).
        Before „Share story“ the preview is measured (``check_story_fit``) – a picture that would be cut is never
        shared."""
        await self.open_page(s, self.upload_url)
        await tr.step("Startseite (mobil)")
        chosen = False
        checked: list[str] = []
        for trig in STORY_TRIGGER:
            if not await s.exists(trig):
                continue
            checked.append(trig)
            await self.check_target(s, trig, "Story erstellen")
            if await s.choose_files(trig, [path]):
                chosen = True
                break
            await self.guard(s)
        if not chosen:
            await self.open_page(s, STORY_URL)
            await tr.step("/create/story/")
            if not await self.first(s, NOT_FOUND, 1_000):
                inp = await self.first(s, STORY_FILE_INPUT, 5_000)
                if inp is not None:
                    await s.upload_files(inp, [path])
                    chosen = True
        if not chosen:
            tried = ", ".join(checked) or "kein Story-Einstieg sichtbar"
            raise NotSupportedError(
                f"{self.label}: instagram.com bietet in dieser Ansicht keinen Story-Upload an (geprüft: Startseite – "
                f"{tried}; {STORY_URL} – kein Upload-Feld)"
            )
        await self.pause(s, 3_000)
        await self.guard(s)
        await self.first(s, STORY_PREVIEW, 15_000)  # best effort: let the preview load before sharing
        await tr.step("Story-Bild gewählt")
        share = await self.need(s, STORY_SHARE, "„Story teilen“ (Share story)", 60_000)
        await self.check_target(s, share, "Story teilen")
        fit = await self.check_story_fit(s, tr, size, source)
        await tr.step("vor dem Teilen")
        await self.mouse_click(s, share, "Story teilen")
        how = await self.story_confirmed(s, share, 90_000)
        await tr.step(f"geteilt ({how})" if how else "unbestätigt")
        if not how:
            raise PermanentError(
                f"{self.label}: Story nach „Teilen“ nicht bestätigt – keine Meldung, der Editor blieb offen. Bitte im "
                "Profil prüfen, bevor erneut geteilt wird",
                code="unconfirmed",
            )
        return {"status": "published", "confirmed_by": how, "fit": fit}

    async def story_surface(self, s: BrowserSession) -> dict[str, Any] | None:
        """Box of the editor surface (``STORY_SURFACE``, first one big enough) plus the viewport; None if not
        measurable (no surface, or an older Device Agent without the ``box`` operation)."""
        for sel in STORY_SURFACE:
            try:
                box = await s.box(sel)
            except (ManualReviewError, ForbiddenClickError):
                raise
            except Exception:
                box = None
            if box and min(float(box.get("width") or 0), float(box.get("height") or 0)) >= STORY_SURFACE_MIN:
                return {**box, "selector": sel}
        return None

    async def check_story_fit(
        self, s: BrowserSession, tr: StepTrace, size: tuple[int, int] | None, source: str | None
    ) -> dict[str, Any]:
        """Stop before sharing unless the preview shows the whole picture (``CropDetectedError``, nothing shared):

        1. the editor surface lies completely on the screen,
        2. its aspect ratio equals the picture's (the editor fits *cover* – any difference is cut off),
        3. where a screenshot exists (Core browser): the preview matches the picture shown whole
           (``preview_diff`` ≤ ``PREVIEW_MAX_DIFF``; one more look after a pause, the canvas may still be drawing).
        """
        box = await self.story_surface(s)
        if box is None:
            raise CropDetectedError(
                f"{self.label}: Die Story-Vorschau ließ sich nicht vermessen (keine Editor-Fläche gefunden oder der "
                "Jarvis Device Agent ist zu alt) – nicht geteilt, damit nichts beschnitten erscheint",
                code="crop_unverified",
            )
        w, h = float(box["width"]), float(box["height"])
        vw, vh = box.get("vw"), box.get("vh")
        details: dict[str, Any] = {"surface": [round(w), round(h)], "viewport": [vw, vh]}
        if size:
            details["image"] = [int(size[0]), int(size[1])]
        x, y = float(box.get("x") or 0), float(box.get("y") or 0)
        if vw and vh and (x < -1 or y < -1 or x + w > float(vw) + 1 or y + h > float(vh) + 1):
            raise CropDetectedError(
                f"{self.label}: Die Story-Vorschau ragt über den Bildschirm hinaus ({round(w)}×{round(h)} bei "
                f"{vw}×{vh}) – nicht geteilt",
                details=details,
            )
        if size and not same_ratio(w / h, size[0] / size[1]):
            raise CropDetectedError(
                f"{self.label}: Der Story-Editor ({round(w)}×{round(h)}) hat ein anderes Seitenverhältnis als das Bild "
                f"({size[0]}×{size[1]}) und würde es beschneiden – nicht geteilt",
                details=details,
            )
        diff = await self.preview_check(s, tr, source, box)
        if diff is not None:
            details["preview_diff"] = round(diff, 4)
            if diff > PREVIEW_MAX_DIFF:
                raise CropDetectedError(
                    f"{self.label}: Die Story-Vorschau zeigt nicht das ganze Bild (Abweichung {diff:.3f}, erlaubt "
                    f"{PREVIEW_MAX_DIFF}) – nicht geteilt",
                    details=details,
                )
        return details

    async def preview_check(
        self, s: BrowserSession, tr: StepTrace, source: str | None, box: dict[str, Any]
    ) -> float | None:
        """Screenshot of the preview against the picture; None where there is no screenshot or source."""
        if not source or not Path(source).is_file():
            return None
        diff: float | None = None
        for attempt in range(2):
            await self.pause(s, 1_500 if attempt == 0 else 3_000)
            await tr.step("Vorschau-Prüfung")
            shot = tr.steps[-1].get("screenshot") if tr.steps else None
            if not shot or not Path(shot).is_file():
                return None
            diff = await asyncio.to_thread(preview_diff, Path(shot), Path(source), box)
            if diff is None or diff <= PREVIEW_MAX_DIFF:
                return diff
        return diff

    async def story_confirmed(self, s: BrowserSession, share: str, timeout_ms: int) -> str:
        """How the story was confirmed: "message" (Instagram's toast) or "redirect" (the editor closed and the page
        left /create/story/ – Instagram's normal way back to the feed with the new story ring); "" if neither."""
        deadline = self.now() + timeout_ms / 1000
        while True:
            await self.guard(s)
            for sel in STORY_DONE:
                if await s.exists(sel):
                    return "message"
            if "/create/" not in await s.url() and not await s.exists(share):
                return "redirect"
            if self.now() >= deadline:
                return ""
            await s.wait(self.poll_ms)

    # ------------------------------------------------------------------ highlight
    async def create_highlight(
        self,
        s: BrowserSession,
        tr: StepTrace,
        *,
        handle: str,
        name: str,
        story_count: int,
        skip_newest: int = 0,
        cover_path: str | None = None,
        cover_story_index: int | None = None,
        today: date | None = None,
    ) -> dict[str, Any]:
        """Profile → „New“ → name → ``story_count`` of today's stories from position ``skip_newest + 1`` → cover →
        „Done“ → the name must show in the profile.

        Old (archived) stories are never chosen: before going on, exactly ``story_count`` tiles must be chosen and all
        of them dated ``today``; anything else stops *before* „Done“ (nothing is created). An own cover image is
        uploaded where the dialog offers it; where not (the desktop web, 2026-12), the highlight is still created and
        ``cover`` says ``not_supported``."""
        if not handle:
            raise PermanentError(f"{self.label}: Profilname unbekannt – Highlight nicht anlegbar")
        today = today or date.today()
        await self.open_page(s, self.profile_page(handle))
        await tr.step("Profil")
        new = await self.first(s, NEW_HIGHLIGHT, 8_000)
        if new is None:
            raise NotSupportedError(f"{self.label}: Kein „Neu“-Eintrag für Highlights im Profil dieser Ansicht")
        await self.safe_click(s, new, "Neues Highlight")
        await self.pause(s, 1_500)
        await self.guard(s)
        await tr.step("Dialog Neues Highlight")
        named = False
        picked: dict[str, Any] | None = None
        for _ in range(5):
            if await self.first(s, COVER_STEP, 1_000):
                break
            if not named:
                field = await self.first(s, HIGHLIGHT_NAME, 3_000)
                if field:
                    await self.safe_type(s, field, name, "Highlight-Name")
                    named = True
                    await tr.step("Name")
            if picked is None:
                tile = await self.first(s, STORY_TILES, 3_000)
                if tile:
                    picked = await self.pick_today(s, tile, story_count, skip_newest, today)
                    await tr.step(f"{story_count} Story/Storys von heute gewählt")
            nxt = await self.first(s, NEXT, 5_000)
            if nxt is None:
                break
            if (await s.attr(nxt, "aria-disabled") or "").lower() == "true":
                await self.pause(s, 1_500)  # the dialog may still be taking the name in
                if (await s.attr(nxt, "aria-disabled") or "").lower() == "true":
                    break
            await self.safe_click(s, nxt, "Weiter")
            await self.pause(s, 2_000)
            await self.guard(s)
            if named and picked is not None:
                break
        if not (named and picked is not None):
            await s.press("Escape")
            raise await self.step_error(
                s, "Highlight-Dialog ohne Namensfeld oder Story-Auswahl", (*HIGHLIGHT_NAME, *STORY_TILES)
            )
        await tr.step("Cover-Schritt")
        await self.check_cover_step(s, story_count)
        cover = await self.choose_cover(s, cover_path, cover_story_index, story_count)
        await tr.step(f"Cover: {cover['cover']}")
        clicked = False
        for _ in range(2):  # a cover upload can have its own „Done“ before the final one
            done = await self.first(s, DIALOG_DONE, 10_000 if not clicked else 3_000)
            if done is None:
                break
            await self.safe_click(s, done, "Fertig")
            clicked = True
            await self.pause(s, 2_500)
            await self.guard(s)
        if not clicked:
            await s.press("Escape")
            raise await self.step_error(s, "„Fertig“ (Done) im Highlight-Dialog nicht gefunden", DIALOG_DONE)
        await tr.step("Fertig")
        names: list[str] = []
        for attempt in range(3):
            if attempt:
                await self.pause(s, 4_000)
            names = await self.highlight_names(s, handle)
            if name in names:
                break
        await tr.step("Profil nachher")
        if name not in names:
            raise PermanentError(
                f"{self.label}: Highlight „{name}“ nach „Fertig“ nicht im Profil gefunden (sichtbar: "
                f"{', '.join(names) or 'keine'}) – bitte im Profil prüfen, bevor es erneut angelegt wird",
                code="unverified",
            )
        return {
            "status": "created",
            "name": name,
            "stories": picked["selected"],
            "skip_newest": skip_newest,
            "positions": picked["positions"],
            "today_available": picked["today_available"],
            **cover,
            "verified": True,
        }

    async def pick_today(self, s: BrowserSession, tile: str, count: int, skip: int, today: date) -> dict[str, Any]:
        """Choose tiles ``skip … skip+count-1`` (0 = newest) – only if all of them are from ``today`` – and check that
        exactly those ``count`` tiles are chosen afterwards. Any doubt stops the dialog without saving."""
        texts = await s.texts(tile)
        n = min(await s.count(tile), len(texts))
        newest = parse_story_date(texts[0], today) if n else None
        if newest != today:
            await s.press("Escape")
            seen = " ".join((texts[0] if texts else "").split()) or "kein Datum"
            raise PermanentError(
                f"{self.label}: Keine Story von heute in der Auswahl (neueste: {seen}) – ältere Archiv-Storys werden "
                "nie gewählt; nichts angelegt",
                code="no_stories_today",
            )
        today_n = 1
        while today_n < n and not texts[today_n].strip():
            today_n += 1  # tiles without a badge belong to the day of the badge before them
        if skip + count > today_n:
            await s.press("Escape")
            raise PermanentError(
                f"{self.label}: nur {today_n} Story/Storys von heute zur Auswahl, verlangt {count} ab Position "
                f"{skip + 1} – nichts angelegt",
                code="not_enough_stories",
            )
        positions = list(range(skip, skip + count))
        tagged = 0
        try:
            for i in positions:
                tagged = int(await s.tag(f"{tile} >> nth={i}", PICK_TAG))
        except (ManualReviewError, ForbiddenClickError):
            raise
        except Exception:
            tagged = 0  # older Device Agent without "tag": only the total is checked
        for i in positions:
            await self.safe_click(s, f"{tile} >> nth={i}", f"Story {i + 1}")
            await self.pause(s, 600)
        await self.guard(s)
        selected = await s.count(selected_selector(tile))
        mine = await s.count(selected_selector(f'[data-uptik="{PICK_TAG}"]')) if tagged == count else count
        if selected != count or mine != count:
            await s.press("Escape")
            raise PermanentError(
                f"{self.label}: Nach der Auswahl sind {selected} Storys markiert ({mine} der gewünschten), verlangt "
                f"{count} von heute – nichts angelegt",
                code="selection_mismatch",
            )
        return {"selected": count, "positions": [i + 1 for i in positions], "today_available": today_n}

    async def check_cover_step(self, s: BrowserSession, count: int) -> None:
        """The cover step lists the chosen stories – a different number means the selection did not hold."""
        if not await self.first(s, COVER_STEP, 3_000):
            return
        n = await s.count(STORY_TILE)
        if n and n != count:
            await s.press("Escape")
            raise PermanentError(
                f"{self.label}: Im Cover-Schritt stehen {n} Storys statt {count} – nichts angelegt",
                code="selection_mismatch",
            )

    async def choose_cover(
        self, s: BrowserSession, cover_path: str | None, cover_story_index: int | None, count: int
    ) -> dict[str, Any]:
        if cover_path:
            inp = await self.first(s, COVER_FILE_INPUT, 2_000)
            if inp is not None:
                await s.upload_files(inp, [cover_path])
                await self.pause(s, 2_000)
                return {"cover": "uploaded"}
            edit = await self.first(s, COVER_EDIT, 2_000)
            if edit is not None:
                await self.check_target(s, edit, "Cover bearbeiten")
                if await s.choose_files(edit, [cover_path]):
                    await self.pause(s, 2_000)
                    return {"cover": "uploaded"}
            return {
                "cover": "not_supported",
                "cover_note": "Instagram im Web bietet beim Highlight kein eigenes Cover-Bild an (nur eine der Storys) "
                "– Highlight mit der ersten gewählten Story als Cover angelegt; eigenes Cover in der App setzen",
            }
        if cover_story_index and cover_story_index > 1:
            tile = await self.first(s, STORY_TILES, 3_000)
            if tile is None or await s.count(tile) < cover_story_index:
                return {"cover": "not_supported", "cover_note": f"Story {cover_story_index} im Cover-Schritt nicht da"}
            await self.safe_click(s, f"{tile} >> nth={cover_story_index - 1}", f"Cover = Story {cover_story_index}")
            await self.pause(s, 800)
            return {"cover": f"story_{cover_story_index}"}
        return {"cover": "story_1"}

    async def highlight_names(self, s: BrowserSession, handle: str) -> list[str]:
        await self.open_page(s, self.profile_page(handle))
        await self.pause(s, 1_500)
        return await self.read_highlight_names(s)

    async def read_highlight_names(self, s: BrowserSession) -> list[str]:
        out: list[str] = []
        for sel in HIGHLIGHT_ITEMS:
            for t in await s.texts(sel):
                name = t.strip().splitlines()[0].strip() if t.strip() else ""
                if name and name not in ("New", "Neu") and name not in out:
                    out.append(name)
            if out:
                break
        return out

    # ------------------------------------------------------------------ profile edit (never the username)
    async def update_profile(
        self, s: BrowserSession, tr: StepTrace, changes: dict[str, Any], avatar_path: str | None = None
    ) -> dict[str, Any]:
        """``changes``: display_name, bio, website, category (each optional). Per field: updated, unchanged,
        not_supported (with reason) or failed. The username is never read into a field or typed."""
        await self.open_page(s, EDIT_URL)
        await tr.step("Profil bearbeiten")
        fields: dict[str, dict[str, Any]] = {}
        typed: dict[str, tuple[str, str]] = {}
        spec = (
            ("display_name", NAME_INPUT, "Name", "Der Name wird im Web über die Kontenübersicht geändert"),
            ("bio", BIO_INPUT, "Bio", "Kein Bio-Feld auf der Bearbeiten-Seite"),
            ("website", WEBSITE_INPUT, "Website", "Kein Website-Feld auf der Bearbeiten-Seite"),
            ("category", CATEGORY_INPUT, "Kategorie", "Die Kategorie lässt sich im Web nicht ändern (nur in der App)"),
        )
        for key, sels, what, missing in spec:
            value = changes.get(key)
            if value is None:
                continue
            sel = await self.first(s, sels, 5_000)
            if sel is None:
                fields[key] = {"status": "not_supported", "reason": missing}
                continue
            if await s.exists(f"{sel}:disabled") or await s.exists(f"{sel}[readonly]"):
                fields[key] = {"status": "not_supported", "reason": f"{what}-Feld ist im Web gesperrt (nur in der App)"}
                continue
            if (await s.input_value(sel) or "").strip() == str(value).strip():
                fields[key] = {"status": "unchanged"}
                continue
            await self.safe_type(s, sel, str(value), what)
            await self.pause(s, 500)
            typed[key] = (sel, str(value))
        if typed:
            await tr.step("Felder ausgefüllt")
            submit = await self.need(s, PROFILE_SUBMIT, "Absenden (Profil)")
            await self.safe_click(s, submit, "Profil absenden")
            await self.wait_confirmed(s, PROFILE_SAVED, (), 15_000)
            await tr.step("abgesendet")
            await self.open_page(s, EDIT_URL)  # verify what the page shows after a reload
            for key, (sel, value) in typed.items():
                now = (await s.input_value(sel) or "").strip()
                fields[key] = (
                    {"status": "updated"}
                    if now == value.strip()
                    else {"status": "failed", "reason": "Wert nach dem Speichern nicht übernommen"}
                )
            await tr.step("geprüft")
        if avatar_path:
            fields["profile_picture"] = await self.upload_avatar(s, avatar_path, tr)
        return {"fields": fields}

    async def upload_avatar(self, s: BrowserSession, path: str, tr: StepTrace) -> dict[str, Any]:
        inp = await self.first(s, AVATAR_INPUT, 5_000)
        if inp is not None:
            await s.upload_files(inp, [path])
        else:
            trigger = await self.first(s, AVATAR_TRIGGER, 5_000)
            if trigger is None:
                return {"status": "not_supported", "reason": "Kein Profilbild-Upload auf der Bearbeiten-Seite"}
            await self.safe_click(s, trigger, "Foto ändern")
            await self.pause(s, 1_000)
            upload = await self.first(s, AVATAR_UPLOAD, 5_000)
            if upload is None:
                await s.press("Escape")
                return {"status": "not_supported", "reason": "Kein „Foto hochladen“ im Profilbild-Menü"}
            await self.check_target(s, upload, "Foto hochladen")
            if not await s.choose_files(upload, [path]):
                await s.press("Escape")
                return {"status": "failed", "reason": "Datei-Dialog öffnete sich nicht"}
        await self.guard(s)
        ok = await self.wait_confirmed(s, AVATAR_SAVED, (), 30_000)
        await tr.step("Profilbild")
        if ok:
            return {"status": "updated"}
        return {"status": "unconfirmed", "reason": "Keine Bestätigung – im Profil prüfen"}

    # ------------------------------------------------------------------ snapshot (read only)
    async def profile_snapshot(self, s: BrowserSession, tr: StepTrace, handle: str) -> dict[str, Any]:
        """Name, bio, link, category, post count, highlight names, grid (URL + pinned) and a screenshot – nothing is
        clicked or typed."""
        if not handle:
            raise PermanentError(f"{self.label}: Profilname unbekannt")
        await self.open_page(s, self.profile_page(handle), dismiss=False)
        await self.pause(s, 2_000)
        await tr.step("Profil")
        screenshot = tr.steps[-1]["screenshot"] if tr.steps else None
        og_title = await s.attr('meta[property="og:title"]', "content") or ""
        desc = (
            await s.attr('meta[name="description"]', "content")
            or await s.attr('meta[property="og:description"]', "content")
            or ""
        )
        header = await s.text("header")
        grid = await self.grid(s)
        highlights = await self.read_highlight_names(s)
        link_sel = 'header a[href*="l.instagram.com"]'
        link_text = await s.text(link_sel) if await s.exists(link_sel) else ""
        await self.open_page(s, EDIT_URL, dismiss=False)
        await tr.step("Bearbeiten-Seite (nur gelesen)")
        name = await self.read_first(s, NAME_INPUT)
        bio = await self.read_first(s, BIO_INPUT)
        website = await self.read_first(s, WEBSITE_INPUT)
        if not name:
            m = re.match(r"^(.*?)\s*\(@", og_title)
            name = m.group(1).strip() if m else None
        count = None
        for src in (desc, header):
            m = COUNT_RE.search(src or "")
            if m:
                count = m.group(1).strip()
                break
        return {
            "handle": handle,
            "profile_url": self.profile_page(handle),
            "name": name,
            "bio": bio,
            "link": website or (link_text.strip() or None),
            "category": guess_category(header, handle=handle, name=name, bio=bio),
            "category_source": "Kopfbereich (heuristisch)",
            "posts_count": count,
            "highlights": highlights,
            "grid": [{"url": e["url"], "pinned": e["pinned"]} for e in grid],
            "screenshot": screenshot,
        }

    async def read_first(self, s: BrowserSession, selectors: Sequence[str]) -> str | None:
        for sel in selectors:
            if await s.exists(sel):
                return await s.input_value(sel)
        return None


def selected_selector(tile: str) -> str:
    """Chosen tiles among ``tile``: a check mark inside, or a checked checkbox."""
    marks = [f'{tile}:has(svg[aria-label="{label}" i])' for label in CHECK_LABELS]
    return ", ".join([*marks, f'{tile}[aria-checked="true"]'])


def parse_story_date(text: str, today: date) -> date | None:
    """The date badge of a story tile („17\nDec\n2026“, „9\nOct“, „17.\nDez.“) – without a year it is the
    current one; None for an empty or unreadable badge."""
    nums = re.findall(r"\d+", text or "")
    words = re.findall(r"[A-Za-zÄÖÜäöü]+", text or "")
    if not nums or not words:
        return None
    month = _MONTHS.get(words[0][:3].lower())
    day = int(nums[0])
    years = [int(x) for x in nums[1:] if len(x) == 4]
    if month is None or not 1 <= day <= 31:
        return None
    try:
        return date(years[0] if years else today.year, month, day)
    except ValueError:
        return None


_COUNT_LINE = re.compile(
    r"^[\d.,]+\s*[kmKM]?\s*(posts?|beiträge?|followers?|follower|following|gefolgt)$", re.IGNORECASE
)
_HEADER_NOISE = re.compile(
    r"^(edit profile|profil bearbeiten|view archive|archiv ansehen|ad tools|werbetools|follow|folgen|message|"
    r"nachricht senden|[\d.,]+\s*[kmKM]?\s*(posts?|beiträge?|followers?|follower|following|gefolgt))$",
    re.IGNORECASE,
)


def guess_category(header: str, *, handle: str, name: str | None, bio: str | None) -> str | None:
    """The category of a professional account: Instagram renders it as the line right above the bio (after the
    counts) and gives it no stable selector. Only a short line that is not name, handle, count, button or link."""
    if bio is None:  # bio not read: the line above it cannot be told apart from the bio itself
        return None
    lines = [x.strip() for x in (header or "").splitlines() if x.strip()]
    bio_first = bio.strip().splitlines()[0].strip() if bio.strip() else ""
    if bio_first and bio_first in lines:
        i = lines.index(bio_first)
        cand = lines[i - 1] if i > 0 else ""
    else:  # no bio: the line after the last count
        counts = [i for i, x in enumerate(lines) if _COUNT_LINE.match(x)]
        cand = lines[counts[-1] + 1] if counts and counts[-1] + 1 < len(lines) else ""
    if (
        not cand
        or cand in (handle, name, bio_first)
        or _HEADER_NOISE.match(cand)
        or len(cand) > 40
        or cand.startswith("Notiz")
        or ("." in cand and " " not in cand)
    ):
        return None
    return cand
