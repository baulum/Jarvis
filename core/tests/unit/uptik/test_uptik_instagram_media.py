"""Instagram image flows of the adapter – carousel with alt texts and pin, story (mobile view), highlight, profile edit,
archive (never delete) and the read-only snapshot – against a scripted page only. Nothing reaches instagram.com.

``IgPage`` stands in for the browser: each address builds its elements when it is opened, a click can add or remove
elements, typing stores the value. Elements carry text, attributes, an input value and lists for the "all matches"
reads (grid links, highlight names). ``>> nth=i`` addresses the i-th of several matches, like Playwright.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw

from jarvis.uptik.adapters import instagram, instagram_media
from jarvis.uptik.adapters.instagram_media import InstagramAdapter
from jarvis.uptik.model import (
    ForbiddenClickError,
    ManualReviewError,
    NotSupportedError,
    PermanentError,
    PostContent,
    PublishJob,
    UptikError,
)
from jarvis.uptik.trace import StepTrace

IG = instagram_media
HOME = "https://www.instagram.com/"
PROFILE = "https://www.instagram.com/pje_systems/"
NEW_POST = "https://www.instagram.com/p/NEW111/"
IMAGES = ["/img/01-hook.png", "/img/02-problem.png", "/img/03-cta.png"]
DELETE_BUTTON = 'div[role="dialog"] button:text-is("Delete")'
USERNAME_INPUT = 'input[name="username"]'


class IgPage:
    def __init__(self) -> None:
        self.address = "about:blank"
        self.clock = 0.0
        self.els: dict[str, dict[str, Any]] = {}
        self.pages: dict[str, Callable[[IgPage], None]] = {}
        self.state: dict[str, Any] = {}
        self.actions: list[tuple[Any, ...]] = []
        self.shots: list[str] = []
        self.boxes: dict[str, dict[str, Any]] = {}  # selector → bounding box + viewport (``box``)

    # -- scripting
    def add(
        self,
        sel: str,
        *,
        count: int = 1,
        text: str = "",
        attrs: dict[str, str] | None = None,
        value: str | None = None,
        on_click: Callable[[IgPage], None] | None = None,
        on_upload: Callable[[IgPage], None] | None = None,
        chooser: bool = False,
        values: dict[str, list[str]] | None = None,
        texts: list[str] | None = None,
    ) -> None:
        self.els[sel] = dict(
            count=count, text=text, attrs=attrs or {}, value=value, on_click=on_click, on_upload=on_upload,
            chooser=chooser, values=values or {}, texts=texts or [],
        )  # fmt: skip

    def drop(self, *sels: str) -> None:
        for sel in sels:
            self.els.pop(sel, None)

    def _el(self, sel: str) -> dict[str, Any] | None:
        base, _, nth = sel.partition(" >> nth=")
        el = self.els.get(base)
        if el is None or (nth and int(nth) >= el["count"]):
            return None
        return el

    def clicks(self) -> list[str]:
        return [a[1] for a in self.actions if a[0] in ("click", "choose")]

    def typed(self) -> list[tuple[str, str]]:
        return [(a[1], a[2]) for a in self.actions if a[0] == "type"]

    # -- BrowserSession
    async def goto(self, url: str) -> None:
        self.actions.append(("goto", url))
        self.address = url
        self.els = {}
        builder = self.pages.get(url)
        if builder:
            builder(self)

    async def url(self) -> str:
        return self.address

    async def text(self, selector: str = "body") -> str:
        el = self._el(selector)
        return str(el["text"]) if el else ""

    async def exists(self, selector: str) -> bool:
        return self._el(selector) is not None

    async def wait_for(self, selector: str, timeout_ms: int = 15_000) -> bool:
        return await self.exists(selector)

    async def _click(self, selector: str) -> None:
        el = self._el(selector)
        assert el is not None, f"click on a missing element: {selector}"
        self.actions.append(("click", selector))
        if el["on_click"]:
            el["on_click"](self)

    async def click(self, selector: str) -> None:
        await self._click(selector)

    async def mouse_click(self, selector: str) -> None:
        await self._click(selector)

    async def press_on(self, selector: str, key: str) -> None:
        self.actions.append(("press_on", selector, key))

    async def fill(self, selector: str, value: str) -> None:
        self.actions.append(("fill", selector, value))

    async def insert_text(self, selector: str, value: str) -> None:
        el = self._el(selector)
        assert el is not None, f"typing into a missing element: {selector}"
        self.actions.append(("type", selector, value))
        el["value"] = value

    async def press(self, key: str) -> None:
        self.actions.append(("press", key))

    async def upload(self, selector: str, path: str) -> None:
        await self.upload_files(selector, [path])

    async def upload_files(self, selector: str, paths: list[str]) -> None:
        el = self._el(selector)
        assert el is not None, f"upload into a missing element: {selector}"
        self.actions.append(("upload", selector, list(paths)))
        if el["on_upload"]:
            el["on_upload"](self)

    async def choose_files(self, trigger: str, paths: list[str], timeout_ms: int = 10_000) -> bool:
        el = self._el(trigger)
        assert el is not None, f"file chooser on a missing element: {trigger}"
        self.actions.append(("choose", trigger, list(paths)))
        if el["chooser"] and el["on_click"]:
            el["on_click"](self)
        return bool(el["chooser"])

    async def count(self, selector: str) -> int:
        el = self._el(selector)
        return int(el["count"]) if el else 0

    async def attr(self, selector: str, name: str) -> str | None:
        el = self._el(selector)
        return el["attrs"].get(name) if el else None

    async def attrs(self, selector: str, name: str) -> list[str]:
        el = self._el(selector)
        return list(el["values"].get(name, [])) if el else []

    async def texts(self, selector: str) -> list[str]:
        el = self._el(selector)
        return list(el["texts"]) if el else []

    async def input_value(self, selector: str) -> str | None:
        el = self._el(selector)
        return el["value"] if el else None

    async def html(self, selector: str = "body") -> str:
        return '<div role="dialog"><button>Teilen</button><script>x()</script></div>'

    async def box(self, selector: str) -> dict[str, Any] | None:
        return self.boxes.get(selector) if self._el(selector) else None

    async def screenshot(self, path: str) -> str | None:
        self.shots.append(path)
        return path

    async def wait(self, ms: int) -> None:
        self.clock += ms / 1000

    async def statuses(self) -> list[int]:
        return []

    async def storage_state(self) -> dict[str, Any]:
        return {}

    async def close(self) -> None:
        return None


def adapter(page: IgPage) -> InstagramAdapter:
    return InstagramAdapter(now=lambda: page.clock)


def trace(page: IgPage, tmp_path: Any = None) -> StepTrace:
    return StepTrace(page, tmp_path)


# --------------------------------------------------------------------------- the account's profile and a post page
def profile_builder(page: IgPage) -> None:
    grid = ["/p/OLD222/", "/pje_systems/p/OLD333/"]
    if page.state.get("shared"):
        grid = ["/pje_systems/p/NEW111/", *grid]
    if page.state.get("archived"):
        grid = [g for g in grid if "OLD222" not in g]
    page.add(IG.GRID, count=len(grid), values={"href": grid})
    pinned = ["/p/NEW111/"] if page.state.get("pinned") else []
    if pinned:
        page.add(IG.GRID_PINNED, values={"href": pinned})


def post_builder(page: IgPage, *, with_archive: bool = True, archive_text: str = "Archive") -> None:
    def menu(p: IgPage) -> None:
        p.add(DELETE_BUTTON, text="Delete", on_click=lambda q: q.state.__setitem__("deleted", True))
        p.add(IG.PIN[0], text="Pin to your profile", on_click=lambda q: q.state.__setitem__("pinned", True))
        if with_archive:
            p.add(IG.ARCHIVE[0], text=archive_text, on_click=lambda q: q.state.__setitem__("archived", True))
        p.add('div[role="dialog"] button:text-is("Cancel")', text="Cancel")

    page.add(IG.MORE_OPTIONS[0], on_click=menu)


# --------------------------------------------------------------------------- carousel
class AltPage(IgPage):
    """``IgPage`` plus the alt text fields of the create dialog, modelled on the live page of 2026-12-17:

    * a field matches its placeholder selector only while it is empty *and* unfocused (floating label) – the cause
      of the live error, where "placeholder >> nth=i" moved on after every click;
    * ``rendered`` fields exist at first, one more appears per scroll/wheel step (virtualised side panel);
    * clicking „Accessibility“ toggles the section (a second click closes it again);
    * ``stuck`` fields (0-based) refuse text; ``tag_ok=False`` is an older Device Agent without ``tag``.
    """

    def __init__(
        self,
        *,
        fields: int,
        sel: str = IG.ALT_FIELDS[0],
        rendered: int | None = None,
        stuck: tuple[int, ...] = (),
        tag_ok: bool = True,
    ) -> None:
        super().__init__()
        assert sel in IG.ALT_FIELDS
        self.alt: list[dict[str, Any]] = [
            {"sel": sel, "value": "", "focused": False, "tag": None, "stuck": i in stuck} for i in range(fields)
        ]
        self.rendered = fields if rendered is None else rendered
        self.alt_open = False
        self.tag_ok = tag_ok
        self.scrolls = 0

    def toggle_alt(self) -> None:
        self.alt_open = not self.alt_open

    def _visible(self) -> list[dict[str, Any]]:
        return self.alt[: self.rendered] if self.alt_open else []

    def _alt(self, sel: str) -> list[dict[str, Any]] | None:
        base, _, nth = sel.partition(" >> nth=")
        if base == IG.ALT_FIELD:
            cands = [f for f in self._visible() if f["sel"] in IG.ALT_FIELDS and not f["value"] and not f["focused"]]
        elif base == IG.ALT_TAGGED:
            cands = [f for f in self._visible() if f["tag"] == IG.ALT_TAG]
        else:
            return None
        if nth:
            return cands[int(nth) : int(nth) + 1]
        return cands[:1]

    def alt_values(self) -> list[str]:
        return [f["value"] for f in self.alt]

    async def exists(self, selector: str) -> bool:
        hit = self._alt(selector)
        return bool(hit) if hit is not None else await super().exists(selector)

    async def count(self, selector: str) -> int:
        if selector == IG.ALT_FIELD:
            return sum(1 for f in self._visible() if not f["value"] and not f["focused"])
        if selector == IG.ALT_TAGGED:
            return sum(1 for f in self._visible() if f["tag"] == IG.ALT_TAG)
        return await super().count(selector)

    async def attr(self, selector: str, name: str) -> str | None:
        if self._alt(selector) is not None:
            return {"placeholder": "Alternativtext" if "alternativ" in self.alt[0]["sel"] else "Alt text"}.get(name)
        return await super().attr(selector, name)

    async def input_value(self, selector: str) -> str | None:
        hit = self._alt(selector)
        if hit is not None:
            return hit[0]["value"] if hit else None
        return await super().input_value(selector)

    def _focus(self, field: dict[str, Any] | None) -> None:
        for f in self.alt:
            f["focused"] = f is field

    async def fill(self, selector: str, value: str) -> None:
        hit = self._alt(selector)
        if hit is None:
            return await super().fill(selector, value)
        assert hit, f"fill on a missing alt field: {selector}"
        self.actions.append(("fill", selector, value))
        self._focus(hit[0])
        if not hit[0]["stuck"]:
            hit[0]["value"] = value

    async def _click(self, selector: str) -> None:
        hit = self._alt(selector)
        if hit is None:
            self._focus(None)
            return await super()._click(selector)
        assert hit, f"click on a missing alt field: {selector}"
        self.actions.append(("click", selector))
        self._focus(hit[0])

    async def insert_text(self, selector: str, value: str) -> None:
        if self._alt(selector) is not None:
            raise AssertionError("alt texts are filled, never typed after a click")
        await super().insert_text(selector, value)

    async def tag(self, selector: str, tag: str) -> int:
        if not self.tag_ok:
            raise PermanentError("Gerät: Unbekannte Operation 'tag'")
        assert selector == IG.ALT_FIELD
        for f in self._visible():
            if f["tag"] is None and not f["value"] and not f["focused"]:
                f["tag"] = tag
        return sum(1 for f in self._visible() if f["tag"] == tag)

    async def scroll_into_view(self, selector: str) -> None:
        self._more()

    async def wheel(self, selector: str, dy: int) -> None:
        self._more()

    def _more(self) -> None:
        if self.alt_open and self.rendered < len(self.alt):
            self.scrolls += 1
            self.rendered += 1


def carousel_page(
    *,
    alt_fields: int = 3,
    with_input: bool = True,
    with_accessibility: bool = True,
    with_share: bool = True,
    **alt_kw: Any,
) -> AltPage:
    page = AltPage(fields=alt_fields, **alt_kw)

    def share(p: IgPage) -> None:
        p.state["shared"] = True
        p.add(IG.IMAGE_DONE[0])

    def dialog(p: IgPage) -> None:
        p.add('div[role="dialog"]')
        if with_input:
            p.add(IG.IMAGE_FILE_INPUT[0])
        else:
            p.add(IG.SELECT_FROM_COMPUTER[0], text="Select from computer", chooser=True)
        p.add(IG.CROP_BUTTON[0], on_click=lambda q: q.add(IG.CROP_ORIGINAL[0], text="Original"))
        p.add(instagram.NEXT[0], text="Next")
        p.add(instagram.CAPTION[0])
        if with_accessibility:
            p.add(IG.ACCESSIBILITY[0], text="Accessibility", on_click=lambda q: page.toggle_alt())
        if with_share:
            p.add(instagram.SHARE[0], text="Share", on_click=share)

    def home(p: IgPage) -> None:
        page.alt_open = False
        p.add(instagram.CREATE[0], on_click=lambda q: q.add(instagram.CREATE_POST[0], text="Post", on_click=dialog))

    page.pages = {HOME: home, PROFILE: profile_builder, NEW_POST: post_builder}
    return page


def carousel_job(images: list[str] | None = None, alts: list[str] | None = None, **options: Any) -> PublishJob:
    imgs = list(images or IMAGES)
    return PublishJob(
        post_id="post-1",
        account_id="acct-1",
        platform="instagram_reels",
        video_path=imgs[0],
        content=PostContent(caption="Website-Relaunch in 3 Schritten", hashtags=["#webdesign"], options=options),
        handle="pje_systems",
        media_type="carousel",
        media_paths=imgs,
        alt_texts=list(alts if alts is not None else ["Titelfolie mit Logo", "", "Kontakt: pje-systems.de"]),
    )


def many(n: int) -> tuple[list[str], list[str]]:
    return [f"/img/slide-{i + 1:02}.png" for i in range(n)], [f"Alt-Text für Folie {i + 1}" for i in range(n)]


async def run_publish(page: IgPage, job: PublishJob, tmp_path: Any = None) -> tuple[Any, list[str]]:
    stages: list[str] = []

    async def on_stage(stage: str) -> None:
        stages.append(stage)

    job.trace = StepTrace(page, tmp_path)
    result = await adapter(page).publish(page, job, on_stage)
    return result, stages


async def test_carousel_uploads_in_order_sets_crop_alt_texts_and_pins(tmp_path: Any) -> None:
    page = carousel_page()

    result, stages = await run_publish(page, carousel_job(pin_after_publish=True), tmp_path)

    assert ("upload", IG.IMAGE_FILE_INPUT[0], IMAGES) in page.actions  # one set_input_files, display order
    assert IG.CROP_ORIGINAL[0] in page.clicks()  # never the 1:1 default crop
    assert (instagram.CAPTION[0], "Website-Relaunch in 3 Schritten\n\n#webdesign") in page.typed()
    assert page.alt_values() == ["Titelfolie mit Logo", "", "Kontakt: pje-systems.de"]  # empty alt: field left alone
    assert stages == ["uploading", "details", "submitting"]
    assert result.url == NEW_POST  # found as the new entry of the profile grid
    assert result.details["pin"] == {"status": "pinned", "url": NEW_POST, "verified": True}
    assert page.state["pinned"] and not page.state.get("deleted")
    assert DELETE_BUTTON not in page.clicks()
    assert result.note == "" and result.roadblock is None and "alt_text_missing" not in result.details
    assert len(page.shots) >= 8  # a screenshot after each step


@pytest.mark.parametrize("n", [5, 6])
async def test_carousel_alt_texts_land_in_their_own_field_although_placeholders_vanish(n: int) -> None:
    """The live error of 2026-12-17 (5 images): text 1 ended in field 2, text 2 in field 4, field 3 timed out."""
    page = carousel_page(alt_fields=n)
    images, alts = many(n)

    result, _ = await run_publish(page, carousel_job(images, alts))

    assert page.alt_values() == alts
    assert page.state.get("shared") and result.note == ""
    fills = [a for a in page.actions if a[0] == "fill"]
    assert [a[1] for a in fills] == [f"{IG.ALT_TAGGED} >> nth={i}" for i in range(n)]
    assert not any(a[0] == "click" and IG.ALT_TAGGED in a[1] for a in page.actions)  # fill(), no focus-moving click


async def test_carousel_alt_fields_that_render_only_after_scrolling_textarea_german() -> None:
    sel = 'div[role="dialog"] textarea[placeholder*="alternativtext" i]'
    page = carousel_page(alt_fields=6, sel=sel, rendered=2)
    images, alts = many(6)

    result, _ = await run_publish(page, carousel_job(images, alts))

    assert page.alt_values() == alts
    assert page.scrolls >= 4  # fields 3–6 appeared only after scrolling the side panel
    assert page.state.get("shared") and "alt_text_missing" not in result.details


async def test_open_accessibility_section_is_not_clicked_shut() -> None:
    page = carousel_page(alt_fields=3)
    page.pages[HOME] = lambda p: p.add(
        instagram.CREATE[0],
        on_click=lambda q: q.add(instagram.CREATE_POST[0], text="Post", on_click=_dialog_with_open_section),
    )

    def _dialog_with_open_section(p: IgPage) -> None:
        page.alt_open = True
        p.add('div[role="dialog"]')
        p.add(IG.IMAGE_FILE_INPUT[0])
        p.add(IG.CROP_BUTTON[0], on_click=lambda q: q.add(IG.CROP_ORIGINAL[0], text="Original"))
        p.add(instagram.NEXT[0], text="Next")
        p.add(instagram.CAPTION[0])
        p.add(IG.ACCESSIBILITY[0], text="Accessibility", on_click=lambda q: page.toggle_alt())
        p.add(instagram.SHARE[0], text="Share", on_click=lambda q: q.state.__setitem__("shared", True) or q.add(
            IG.IMAGE_DONE[0]))  # fmt: skip

    await run_publish(page, carousel_job())

    assert IG.ACCESSIBILITY[0] not in page.clicks()
    assert page.alt_values() == ["Titelfolie mit Logo", "", "Kontakt: pje-systems.de"]


async def test_carousel_without_tag_support_falls_back_to_the_empty_field_index() -> None:
    page = carousel_page(alt_fields=5, tag_ok=False)
    images, alts = many(5)
    alts[1] = ""  # an image without alt text stays an empty field – later indices must account for it

    result, _ = await run_publish(page, carousel_job(images, alts))

    assert page.alt_values() == alts
    assert "alt_text_missing" not in result.details


async def test_alt_text_that_cannot_be_set_is_reported_and_the_post_still_goes_out() -> None:
    page = carousel_page(alt_fields=5, stuck=(2,))
    images, alts = many(5)

    result, _ = await run_publish(page, carousel_job(images, alts))

    assert page.state.get("shared")
    assert page.alt_values() == [alts[0], alts[1], "", alts[3], alts[4]]  # the others were still set
    assert result.details["alt_text_missing"] == [3]
    assert result.details["warnings"] == ["alt_text_missing: [3]"]
    assert result.note.startswith("alt_text_missing: [3]")


async def test_fewer_alt_fields_than_images_publishes_with_warning() -> None:
    page = carousel_page(alt_fields=2)

    result, _ = await run_publish(page, carousel_job())

    assert page.state.get("shared")
    assert page.alt_values() == ["Titelfolie mit Logo", ""]
    assert result.details["alt_text_missing"] == [3]


async def test_no_accessibility_section_publishes_with_all_alt_texts_missing() -> None:
    page = carousel_page(with_accessibility=False)

    result, _ = await run_publish(page, carousel_job())

    assert page.state.get("shared")
    assert result.details["alt_text_missing"] == [1, 3]


async def test_error_before_share_publishes_nothing() -> None:
    page = carousel_page(with_share=False)

    with pytest.raises(UptikError, match="Teilen-Knopf nicht gefunden"):
        await run_publish(page, carousel_job())

    assert not page.state.get("shared")
    assert not any(a[0] == "click" and a[1] in instagram.SHARE for a in page.actions)


async def test_carousel_without_hidden_input_uses_the_file_chooser() -> None:
    page = carousel_page(with_input=False)

    result, _ = await run_publish(page, carousel_job())

    assert ("choose", IG.SELECT_FROM_COMPUTER[0], IMAGES) in page.actions
    assert result.url == NEW_POST and "pin" not in result.details


async def test_failed_pin_never_fails_the_published_post() -> None:
    page = carousel_page()
    page.pages[NEW_POST] = lambda p: post_builder(p) or p.add(IG.NOT_FOUND[0])  # post page not loadable yet

    result, _ = await run_publish(page, carousel_job(pin_after_publish=True))

    assert result.url == NEW_POST
    assert "nach dem Teilen" in result.note and "nicht gefunden" in result.note


async def test_roadblock_after_sharing_keeps_the_post_and_reports_it() -> None:
    page = carousel_page()

    def checkpoint(p: IgPage) -> None:
        p.address = "https://www.instagram.com/challenge/abc/"

    page.pages[NEW_POST] = checkpoint

    result, _ = await run_publish(page, carousel_job(pin_after_publish=True))

    assert result.url == NEW_POST
    assert isinstance(result.roadblock, ManualReviewError) and result.roadblock.code == "checkpoint"


async def test_no_grid_before_means_no_guessed_url() -> None:
    page = carousel_page()
    page.pages[PROFILE] = lambda p: profile_builder(p) if p.state.get("shared") else None

    result, _ = await run_publish(page, carousel_job(pin_after_publish=True))

    assert result.url == PROFILE  # several entries after posting, none known before: no guess, no pin
    assert "Beitrags-URL nicht ermittelt" in result.note and not page.state.get("pinned")


# --------------------------------------------------------------------------- pin an existing post
async def test_pin_existing_post_and_already_pinned() -> None:
    page = IgPage()
    page.state["shared"] = True
    page.pages = {PROFILE: profile_builder, NEW_POST: post_builder}

    out = await adapter(page).pin_post(page, NEW_POST, trace(page), "pje_systems")
    assert out == {"status": "pinned", "url": NEW_POST, "verified": True}

    page.pages[NEW_POST] = lambda p: p.add(
        IG.MORE_OPTIONS[0], on_click=lambda q: q.add(IG.UNPIN[0], text="Unpin from profile")
    )
    out = await adapter(page).pin_post(page, NEW_POST, trace(page), "pje_systems")
    assert out["status"] == "already_pinned"
    assert ("press", "Escape") in page.actions


# --------------------------------------------------------------------------- archive (never delete)
OLD_POST = "https://www.instagram.com/p/OLD222/"


def archive_page(**kw: Any) -> IgPage:
    page = IgPage()
    page.pages = {PROFILE: profile_builder, OLD_POST: lambda p: post_builder(p, **kw)}
    return page


async def test_archive_clicks_archive_and_never_delete() -> None:
    page = archive_page()

    out = await adapter(page).archive_post(page, OLD_POST, trace(page), "pje_systems")

    assert out == {"status": "archived", "url": OLD_POST, "verified": True}
    assert IG.ARCHIVE[0] in page.clicks()
    assert DELETE_BUTTON not in page.clicks()
    assert not page.state.get("deleted")


@pytest.mark.parametrize("text", ["Delete", "Löschen", "Beitrag löschen", "Remove"])
async def test_archive_aborts_when_the_target_says_delete(text: str) -> None:
    page = archive_page(archive_text=text)

    with pytest.raises(ForbiddenClickError):
        await adapter(page).archive_post(page, OLD_POST, trace(page), "pje_systems")

    assert IG.ARCHIVE[0] not in page.clicks()
    assert not page.state.get("deleted") and not page.state.get("archived")


async def test_archive_aborts_on_a_delete_aria_label() -> None:
    page = archive_page()
    page.pages[OLD_POST] = lambda p: p.add(
        IG.MORE_OPTIONS[0],
        on_click=lambda q: q.add(IG.ARCHIVE[0], text="Archivieren", attrs={"aria-label": "Beitrag löschen"}),
    )

    with pytest.raises(ForbiddenClickError):
        await adapter(page).archive_post(page, OLD_POST, trace(page), "pje_systems")
    assert IG.ARCHIVE[0] not in page.clicks()


async def test_archive_not_in_menu_is_not_supported() -> None:
    page = archive_page(with_archive=False)

    with pytest.raises(NotSupportedError, match="kein „Archivieren“"):
        await adapter(page).archive_post(page, OLD_POST, trace(page), "pje_systems")

    assert ("press", "Escape") in page.actions
    assert DELETE_BUTTON not in page.clicks()


def test_no_selector_targets_delete_or_the_username() -> None:
    """Static check: none of the module's selector lists names delete/remove or the username field."""
    for name in dir(IG):
        value = getattr(IG, name)
        if name.isupper() and isinstance(value, (tuple, str)) and name not in ("FORBIDDEN_WORDS", "USERNAME_MARKERS"):
            joined = " ".join(value) if isinstance(value, tuple) else value
            low = joined.lower()
            assert not any(w in low for w in ("delete", "löschen", "remove", "entfernen")), name
            assert "username" not in low and "benutzername" not in low, name


# --------------------------------------------------------------------------- story (mobile view, exactly 9:16)
STORY_SIZE = (1080, 1920)


def surface(w: float = 360, h: float = 640, *, x: float = 0, y: float = 0, vw: int = 360, vh: int = 640) -> dict:
    return {"x": x, "y": y, "width": w, "height": h, "vw": vw, "vh": vh}


async def test_story_through_the_story_entry_and_file_chooser() -> None:
    page = IgPage()
    trigger = 'div[role="button"]:has-text("Your story")'
    assert trigger in IG.STORY_TRIGGER

    def editor(p: IgPage) -> None:
        p.add("canvas")
        p.add(IG.STORY_SHARE[0], text="Add to your story", on_click=lambda q: q.add(IG.STORY_DONE[0]))

    page.pages = {HOME: lambda p: p.add(trigger, text="Your story", chooser=True, on_click=editor)}
    page.boxes["canvas"] = surface()

    out = await adapter(page).publish_story(page, "/img/story.png", trace(page), size=STORY_SIZE)

    assert out["status"] == "published" and out["confirmed_by"] == "message"
    assert out["fit"]["surface"] == [360, 640] and out["fit"]["image"] == [1080, 1920]
    assert ("choose", trigger, ["/img/story.png"]) in page.actions
    assert IG.STORY_SHARE[0] in page.clicks()


def story_url_page(
    share_sel: str, *, share_text: str = "Share story", redirect: bool = True, box: dict | None = None
) -> IgPage:
    """/create/story/ as seen live on 2026-12-17: the home page offers no story entry, the editor is a canvas the size
    of the viewport with the picture cover-fitted and a white pill „Share story“; sharing leads back to the feed."""
    page = IgPage()

    def shared(p: IgPage) -> None:
        if redirect:
            p.state["story"] = True
            p.address = HOME
            p.drop(share_sel)

    def editor(p: IgPage) -> None:
        p.add("canvas")
        p.add(share_sel, text=share_text, on_click=shared)

    page.pages = {
        HOME: lambda p: None,
        IG.STORY_URL: lambda p: p.add(IG.STORY_FILE_INPUT[0], on_upload=editor),
    }
    page.boxes["canvas"] = surface() if box is None else box
    return page


@pytest.mark.parametrize(
    ("sel", "text"),
    [
        ('div[role="button"]:has(span:text-is("Share story"))', "Share story"),
        ('div[role="button"]:has(span:text-is("Story teilen"))', "Story teilen"),
        ('button:has-text("Share story")', "Share story"),
        ('div[role="button"]:has-text("Story teilen")', "Story teilen"),
        ('[role="button"][aria-label="Share story"]', ""),
        ('span:text-is("Share story")', "Share story"),
        ('button:has-text("Add to your story")', "Add to your story"),
    ],
)
async def test_story_share_button_variants_and_redirect_confirmation(sel: str, text: str) -> None:
    assert sel in IG.STORY_SHARE
    page = story_url_page(sel, share_text=text)

    out = await adapter(page).publish_story(page, "/img/story.png", trace(page), size=STORY_SIZE)

    assert out["status"] == "published" and out["confirmed_by"] == "redirect"
    assert ("upload", IG.STORY_FILE_INPUT[0], ["/img/story.png"]) in page.actions
    assert sel in page.clicks() and page.state["story"]


def test_story_share_never_targets_the_feed_story_tray() -> None:
    joined = " ".join(IG.STORY_SHARE).lower()
    assert '"your story"' not in joined and '"deine story"' not in joined
    assert not set(IG.STORY_SHARE) & set(IG.STORY_TRIGGER)


async def test_story_that_is_not_confirmed_fails() -> None:
    sel = IG.STORY_SHARE[0]
    page = story_url_page(sel, redirect=False)  # the click changes nothing: editor stays open, no message

    with pytest.raises(PermanentError, match="nicht bestätigt") as exc:
        await adapter(page).publish_story(page, "/img/story.png", trace(page), size=STORY_SIZE)

    assert exc.value.code == "unconfirmed"
    assert page.clicks().count(sel) == 1  # clicked once, never again on its own


async def test_story_without_any_entry_is_not_supported() -> None:
    page = IgPage()
    page.pages = {HOME: lambda p: None, IG.STORY_URL: lambda p: p.add(IG.NOT_FOUND[0])}

    with pytest.raises(NotSupportedError, match="keinen Story-Upload"):
        await adapter(page).publish_story(page, "/img/story.png", trace(page), size=STORY_SIZE)

    assert not any(a[0] in ("upload", "choose") for a in page.actions)


@pytest.mark.parametrize(
    ("box", "why"),
    [
        (surface(390, 844, vw=390, vh=844), "anderes Seitenverhältnis"),  # the live error: the iPhone screen
        (surface(475, 844, x=-42, vw=390, vh=844), "über den Bildschirm"),  # the picture drawn wider than the screen
        (surface(360, 600), "anderes Seitenverhältnis"),
    ],
)
async def test_story_whose_editor_would_crop_is_never_shared(box: dict, why: str) -> None:
    sel = IG.STORY_SHARE[0]
    page = story_url_page(sel, box=box)

    with pytest.raises(IG.CropDetectedError, match=why) as exc:
        await adapter(page).publish_story(page, "/img/story.png", trace(page), size=STORY_SIZE)

    assert exc.value.code == "crop_detected"
    assert exc.value.details["surface"] == [round(box["width"]), round(box["height"])]
    assert exc.value.details["image"] == [1080, 1920]
    assert sel not in page.clicks() and not page.state.get("story")  # stopped before „Share story“


async def test_story_preview_that_cannot_be_measured_is_not_shared() -> None:
    sel = IG.STORY_SHARE[0]
    page = story_url_page(sel)
    page.boxes.clear()  # no editor surface (or an older Device Agent without "box")

    with pytest.raises(IG.CropDetectedError) as exc:
        await adapter(page).publish_story(page, "/img/story.png", trace(page), size=STORY_SIZE)

    assert exc.value.code == "crop_unverified"
    assert sel not in page.clicks()


def rich_image(path: Path, size: tuple[int, int] = STORY_SIZE) -> Path:
    """A 9:16 picture with content up to the edges (like PJE's text stories)."""
    im = Image.new("RGB", size, (15, 15, 15))
    d = ImageDraw.Draw(im)
    for i in range(40):
        x, y = (i * 173) % (size[0] - 120), 150 + (i * 311) % (size[1] - 400)
        d.rectangle([x, y, x + 60 + (i * 37) % 200, y + 30 + (i * 53) % 90], fill=(60 + i * 4, 60 + i * 4, 60 + i * 4))
    d.rectangle([0, 900, 40, 1000], fill=(240, 240, 240))  # text right at the left edge
    im.save(path)
    return path


class ShotPage(IgPage):
    """Screenshots are real PNGs: ``render`` turns the source picture into what the editor shows."""

    def __init__(self, source: Path, render: Callable[[Image.Image], Image.Image]) -> None:
        super().__init__()
        self.source, self.render = source, render

    async def screenshot(self, path: str) -> str | None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with Image.open(self.source) as im:
            self.render(im.convert("RGB")).save(path)
        self.shots.append(path)
        return path


def cover_zoom(im: Image.Image) -> Image.Image:
    """What the live editor did on 390×844: the 9:16 picture scaled to the full height, the sides cut off."""
    w, h = im.size
    scale = 844 / 390 * w / h  # > 1: the picture is wider than the screen
    big = im.resize((round(w * scale), round(h * scale)))
    left = (big.size[0] - w) // 2
    return big.crop((left, (big.size[1] - h) // 2, left + w, (big.size[1] - h) // 2 + h))


@pytest.mark.parametrize(("render", "ok"), [(lambda im: im.resize((1080, 1920)), True), (cover_zoom, False)])
async def test_story_preview_screenshot_must_show_the_whole_picture(
    tmp_path: Path, render: Callable[[Image.Image], Image.Image], ok: bool
) -> None:
    src = rich_image(tmp_path / "story.png")
    sel = IG.STORY_SHARE[0]
    page = ShotPage(src, render)
    page.pages = story_url_page(sel).pages
    page.boxes["canvas"] = surface()

    if ok:
        out = await adapter(page).publish_story(page, str(src), trace(page, tmp_path / "log"), size=STORY_SIZE,
                                                source=str(src))  # fmt: skip
        assert out["status"] == "published" and out["fit"]["preview_diff"] < IG.PREVIEW_MAX_DIFF
        return
    with pytest.raises(IG.CropDetectedError, match="nicht das ganze Bild") as exc:
        await adapter(page).publish_story(page, str(src), trace(page, tmp_path / "log"), size=STORY_SIZE,
                                          source=str(src))  # fmt: skip
    assert exc.value.code == "crop_detected" and exc.value.details["preview_diff"] > IG.PREVIEW_MAX_DIFF
    assert sel not in page.clicks()
    assert sum("vorschau-pr" in s for s in page.shots) == 2  # looked twice (the canvas may still be drawing)


# --------------------------------------------------------------------------- highlight (desktop dialog, live 2026-12-17)
TODAY = date(2026, 12, 17)
# newest first: four stories from today (badge on the first only), then the archive
BADGES = ["17\nDec\n2026", "", "", "", "9\nOct\n2026", "1\nOct", "", "31\nDec\n2025"]


class HighlightPage(IgPage):
    """The highlight dialog as seen live: name → „Next“ → story tiles (date badge on each day's first tile, a check
    mark once chosen) → „Next“ → „Select Cover“ (the chosen stories, no upload) → „Done“; the profile lists the new
    name in the highlight tray. ``sticky`` = a tile that does not take the click; ``extra`` = one more tile already
    chosen; ``tag_ok=False`` = an older Device Agent; ``cover_upload`` = a dialog that does take an own cover."""

    TILE = IG.STORY_TILE

    def __init__(
        self,
        badges: list[str] = BADGES,
        *,
        sticky: int | None = None,
        extra: int | None = None,
        tag_ok: bool = True,
        cover_upload: bool = False,
        shows_name: bool = True,
    ) -> None:
        super().__init__()
        self.badges = list(badges)
        self.selected: set[int] = {extra} if extra is not None else set()
        self.tagged: set[int] = set()
        self.sticky, self.tag_ok, self.cover_upload, self.shows_name = sticky, tag_ok, cover_upload, shows_name
        self.cover_choice: int | None = None
        self.step = "closed"
        self.pages = {PROFILE: self.profile}

    def profile(self, p: IgPage) -> None:
        p.add(IG.NEW_HIGHLIGHT[0], text="New", on_click=self.open_dialog)
        names = ["Leistungen"] + (
            [self.state["created"]["name"]] if self.state.get("created") and self.shows_name else []
        )
        p.add(IG.HIGHLIGHT_ITEMS[0], texts=names)

    def open_dialog(self, p: IgPage) -> None:
        self.step = "name"
        p.add(IG.HIGHLIGHT_NAME[0], attrs={"name": "highlightName", "aria-label": "Highlight Name"})
        p.add(instagram.NEXT[0], text="Next", on_click=self.next)

    def next(self, p: IgPage) -> None:
        if self.step == "name" and p.els[IG.HIGHLIGHT_NAME[0]]["value"]:
            self.state["name"] = p.els[IG.HIGHLIGHT_NAME[0]]["value"]
            p.drop(IG.HIGHLIGHT_NAME[0])
            p.add(self.TILE, count=len(self.badges), texts=self.badges)
            self.step = "stories"
        elif self.step == "stories" and self.selected:
            p.drop(instagram.NEXT[0])
            p.add(IG.COVER_STEP[0], text="Select Cover")
            p.add(self.TILE, count=len(self.selected), texts=[""] * len(self.selected))
            p.add(IG.DIALOG_DONE[0], text="Done", on_click=self.done)
            if self.cover_upload:
                p.add(IG.COVER_FILE_INPUT[0])
            self.step = "cover"

    def done(self, p: IgPage) -> None:
        self.state["created"] = {
            "name": self.state["name"],
            "stories": sorted(self.selected),
            "cover": self.cover_choice,
        }
        p.drop(IG.DIALOG_DONE[0], self.TILE, IG.COVER_STEP[0], IG.COVER_FILE_INPUT[0])
        self.step = "closed"

    async def _click(self, selector: str) -> None:
        await super()._click(selector)
        base, _, nth = selector.partition(" >> nth=")
        if base == self.TILE and nth:
            i = int(nth)
            if self.step == "stories" and i != self.sticky:
                self.selected ^= {i}
            elif self.step == "cover":
                self.cover_choice = i

    async def count(self, selector: str) -> int:
        if self.step == "stories" and selector == IG.selected_selector(self.TILE):
            return len(self.selected)
        if self.step == "stories" and selector == IG.selected_selector(f'[data-uptik="{IG.PICK_TAG}"]'):
            return len(self.selected & self.tagged)
        return await super().count(selector)

    async def tag(self, selector: str, tag: str) -> int:
        if not self.tag_ok:
            raise RuntimeError("Unbekannte Operation 'tag'")
        base, _, nth = selector.partition(" >> nth=")
        assert base == self.TILE and tag == IG.PICK_TAG
        self.tagged.add(int(nth))
        return len(self.tagged)

    def tile_clicks(self) -> list[int]:
        return [int(c.partition(" >> nth=")[2]) for c in self.clicks() if c.startswith(f"{self.TILE} >> nth=")]


async def make_highlight(page: HighlightPage, **kw: Any) -> dict[str, Any]:
    args: dict[str, Any] = {"handle": "pje_systems", "name": "Projekte", "story_count": 1, "today": TODAY, **kw}
    return await adapter(page).create_highlight(page, trace(page), **args)


async def test_highlight_live_flow_name_then_todays_stories_skip_and_cover_story() -> None:
    page = HighlightPage()

    out = await make_highlight(page, story_count=2, skip_newest=1, cover_story_index=2)

    assert out == {
        "status": "created", "name": "Projekte", "stories": 2, "skip_newest": 1, "positions": [2, 3],
        "today_available": 4, "cover": "story_2", "verified": True,
    }  # fmt: skip
    assert (IG.HIGHLIGHT_NAME[0], "Projekte") in page.typed()
    assert page.state["created"] == {"name": "Projekte", "stories": [1, 2], "cover": 1}
    assert page.tile_clicks() == [1, 2, 1]  # two stories, then the 2nd of them as cover


async def test_highlight_name_field_has_no_placeholder() -> None:
    """The live error of 2026-12-17: the selector looked for placeholder="Highlight name" – the field has none."""
    assert IG.HIGHLIGHT_NAME[0] == 'div[role="dialog"] input[name="highlightName"]'
    assert any('aria-label="Highlight Name"' in sel for sel in IG.HIGHLIGHT_NAME)
    out = await make_highlight(HighlightPage())
    assert out["positions"] == [1] and out["cover"] == "story_1"


@pytest.mark.parametrize(("count", "skip"), [(5, 0), (2, 3), (1, 4)])
async def test_highlight_never_reaches_into_the_archive(count: int, skip: int) -> None:
    page = HighlightPage()

    with pytest.raises(PermanentError, match="nur 4 Story/Storys von heute") as exc:
        await make_highlight(page, story_count=count, skip_newest=skip)

    assert exc.value.code == "not_enough_stories"
    assert page.tile_clicks() == [] and ("press", "Escape") in page.actions
    assert not page.state.get("created")


async def test_highlight_without_stories_from_today_creates_nothing() -> None:
    page = HighlightPage(["9\nOct\n2026", "", "1\nOct"])

    with pytest.raises(PermanentError, match="Keine Story von heute") as exc:
        await make_highlight(page)

    assert exc.value.code == "no_stories_today" and page.tile_clicks() == [] and not page.state.get("created")


@pytest.mark.parametrize("kw", [{"sticky": 1}, {"extra": 5}, {"extra": 0, "tag_ok": False}])
async def test_highlight_selection_is_checked_before_saving(kw: dict[str, Any]) -> None:
    page = HighlightPage(**kw)

    with pytest.raises(PermanentError, match="markiert") as exc:
        await make_highlight(page, story_count=2)

    assert exc.value.code == "selection_mismatch"
    assert not page.state.get("created") and IG.DIALOG_DONE[0] not in page.clicks()


async def test_highlight_without_tag_support_still_checks_the_total() -> None:
    page = HighlightPage(tag_ok=False)

    out = await make_highlight(page, story_count=3)

    assert out["positions"] == [1, 2, 3] and page.state["created"]["stories"] == [0, 1, 2]


async def test_highlight_cover_image_the_web_lacks_is_reported_not_supported_but_created() -> None:
    page = HighlightPage()

    out = await make_highlight(page, cover_path="/img/cover.png")

    assert out["status"] == "created" and out["verified"] is True
    assert out["cover"] == "not_supported" and "Cover" in out["cover_note"]
    assert page.state["created"]["name"] == "Projekte"
    assert not any(a[0] in ("upload", "choose") for a in page.actions)


async def test_highlight_cover_image_is_uploaded_where_the_dialog_takes_one() -> None:
    page = HighlightPage(cover_upload=True)

    out = await make_highlight(page, cover_path="/img/cover.png")

    assert out["cover"] == "uploaded"
    assert ("upload", IG.COVER_FILE_INPUT[0], ["/img/cover.png"]) in page.actions


async def test_highlight_that_does_not_show_in_the_profile_fails() -> None:
    page = HighlightPage(shows_name=False)

    with pytest.raises(PermanentError, match="nicht im Profil gefunden") as exc:
        await make_highlight(page)

    assert exc.value.code == "unverified"


async def test_highlight_without_new_entry_is_not_supported() -> None:
    page = IgPage()
    page.pages = {PROFILE: lambda p: None}

    with pytest.raises(NotSupportedError, match="Highlights"):
        await adapter(page).create_highlight(page, trace(page), handle="pje_systems", name="X", story_count=1)


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("17\nDec\n2026", date(2026, 12, 17)),
        ("9\nOct", date(2026, 10, 9)),
        ("31\nDec\n2025", date(2025, 12, 31)),
        ("17.\nDez.", date(2026, 12, 17)),
        ("3. März 2026", date(2026, 3, 3)),
        ("", None),
        ("Neu", None),
        ("31\nFeb", None),
    ],
)
def test_story_date_badges(text: str, want: date | None) -> None:
    assert IG.parse_story_date(text, TODAY) == want


# --------------------------------------------------------------------------- profile edit
def edit_page(*, website_locked: bool = True, name_attrs: dict[str, str] | None = None) -> IgPage:
    page = IgPage()
    saved = {"name": "PJE", "bio": "Alte Bio", "web": "https://alt.example"}

    def submit(p: IgPage) -> None:
        for key, sel in (("name", IG.NAME_INPUT[0]), ("bio", IG.BIO_INPUT[0]), ("web", IG.WEBSITE_INPUT[0])):
            saved[key] = p.els[sel]["value"]
        p.add(IG.PROFILE_SAVED[0])

    def build(p: IgPage) -> None:
        p.add(USERNAME_INPUT, value="pje_systems", attrs={"name": "username"})
        p.add(IG.NAME_INPUT[0], value=saved["name"], attrs=name_attrs or {"name": "first_name"})
        p.add(IG.BIO_INPUT[0], value=saved["bio"])
        p.add(IG.WEBSITE_INPUT[0], value=saved["web"])
        if website_locked:
            p.add(f"{IG.WEBSITE_INPUT[0]}:disabled")
        p.add(IG.AVATAR_INPUT[0], on_upload=lambda q: q.add(IG.AVATAR_SAVED[0]))
        p.add(IG.PROFILE_SUBMIT[0], text="Submit", on_click=submit)

    page.pages = {IG.EDIT_URL: build}
    page.state["saved"] = saved
    return page


async def test_profile_fields_per_status_and_username_untouched() -> None:
    page = edit_page()
    changes = {"display_name": "PJE Systems", "bio": "Websites für KMU\nAus Bayern", "website": "https://pje-systems.de",
               "category": "Webdesigner"}  # fmt: skip

    out = await adapter(page).update_profile(page, trace(page), changes, "/img/avatar.png")

    f = out["fields"]
    assert f["display_name"] == {"status": "updated"} and f["bio"] == {"status": "updated"}
    assert f["website"]["status"] == "not_supported" and "gesperrt" in f["website"]["reason"]
    assert f["category"]["status"] == "not_supported"
    assert f["profile_picture"] == {"status": "updated"}
    assert page.state["saved"]["name"] == "PJE Systems"
    assert ("upload", IG.AVATAR_INPUT[0], ["/img/avatar.png"]) in page.actions
    touched = [a for a in page.actions if len(a) > 1 and a[1] == USERNAME_INPUT]
    assert touched == []  # the username field is never clicked, typed or read into


async def test_profile_unchanged_values_are_not_submitted() -> None:
    page = edit_page()

    out = await adapter(page).update_profile(page, trace(page), {"display_name": "PJE", "bio": "Alte Bio"})

    assert out["fields"] == {"display_name": {"status": "unchanged"}, "bio": {"status": "unchanged"}}
    assert IG.PROFILE_SUBMIT[0] not in page.clicks()


async def test_profile_refuses_a_field_that_is_the_username() -> None:
    page = edit_page(name_attrs={"name": "username", "aria-label": "Benutzername"})

    with pytest.raises(ForbiddenClickError, match="Benutzername"):
        await adapter(page).update_profile(page, trace(page), {"display_name": "Neu"})

    assert page.typed() == [] and IG.PROFILE_SUBMIT[0] not in page.clicks()


# --------------------------------------------------------------------------- snapshot (read only)
async def test_snapshot_reads_everything_and_touches_nothing(tmp_path: Any) -> None:
    page = IgPage()

    def profile(p: IgPage) -> None:
        p.add(instagram.NOT_NOW[0], text="Not Now")  # a prompt the read-only snapshot leaves alone
        p.add('meta[property="og:title"]', attrs={"content": "PJE Systems (@pje_systems) • Instagram-Fotos"})
        p.add('meta[name="description"]', attrs={"content": "12 Follower, 3 gefolgt, 7 Beiträge – Sieh dir …"})
        p.add("header", text="pje_systems\nProfil bearbeiten\n7 Beiträge\n12 Follower\n3 gefolgt\nPJE Systems\n"
                             "Webdesigner\nWebsites für KMU\npje-systems.de")  # fmt: skip
        p.add(IG.GRID, count=3, values={"href": ["/p/PIN111/", "/pje_systems/reel/REEL22/", "/p/OLD333/"]})
        p.add(IG.GRID_PINNED, values={"href": ["/p/PIN111/"]})
        p.add(IG.HIGHLIGHT_ITEMS[0], texts=["Leistungen", "Projekte\n", "Neu"])

    def edit(p: IgPage) -> None:
        p.add(IG.NAME_INPUT[0], value="PJE Systems")
        p.add(IG.BIO_INPUT[0], value="Websites für KMU")
        p.add(IG.WEBSITE_INPUT[0], value="https://pje-systems.de")

    page.pages = {PROFILE: profile, IG.EDIT_URL: edit}
    tr = StepTrace(page, tmp_path)

    out = await adapter(page).profile_snapshot(page, tr, "pje_systems")

    assert out["name"] == "PJE Systems" and out["bio"] == "Websites für KMU"
    assert out["link"] == "https://pje-systems.de" and out["posts_count"] == "7"
    assert out["category"] == "Webdesigner"
    assert out["highlights"] == ["Leistungen", "Projekte"]
    assert out["grid"] == [
        {"url": "https://www.instagram.com/p/PIN111/", "pinned": True},
        {"url": "https://www.instagram.com/reel/REEL22/", "pinned": False},
        {"url": "https://www.instagram.com/p/OLD333/", "pinned": False},
    ]
    assert out["screenshot"] and out["screenshot"].startswith(str(tmp_path))
    assert {a[0] for a in page.actions} == {"goto"}  # read only: no click, no typing, no upload


# --------------------------------------------------------------------------- the step log
async def test_trace_failure_has_step_screenshot_and_scrubbed_dom(tmp_path: Any) -> None:
    page = carousel_page(with_share=False)
    job = carousel_job()
    job.trace = StepTrace(page, tmp_path)

    async def on_stage(_: str) -> None:
        return None

    with pytest.raises(UptikError) as exc:
        await adapter(page).publish(page, job, on_stage)
    info = await job.trace.failure(exc.value)

    assert info["step"] == "Alt-Texte"  # the last step that completed before the missing share button
    assert info["screenshot"] and info["screenshot"].endswith(".png")
    assert "<script" not in info["dom_excerpt"] and "Teilen" in info["dom_excerpt"]


def test_post_url_helpers() -> None:
    assert IG.canonical_post_url("https://www.instagram.com/reel/DeOerYmooIP/") == (
        "https://www.instagram.com/reel/DeOerYmooIP/"
    )
    assert IG.canonical_post_url("/pje_systems/p/ABC123/?img_index=2") == "https://www.instagram.com/p/ABC123/"
    assert IG.canonical_post_url("https://www.instagram.com/pje_systems/") is None
    assert IG.handle_from_href("/pje_systems/") == "pje_systems"
    assert IG.handle_from_href("/explore/") is None


def test_category_from_the_real_profile_header() -> None:
    """Header text as read (read-only) from instagram.com/pje_systems on 2026-12-17."""
    header = (
        "Notiz …\npje_systems\nPJE Systems | Webdesign & IT | Ingolstadt\n0 Beiträge\n15.300 Follower\n30 Gefolgt\n"
        "IT-Unternehmen\n🚀 Digitale Lösungen für Unternehmen\n💻 Webdesign • Software • SEO\n📍 Bayern | "
        "Deutschlandweit\n👇 Kostenloses Erstgespräch\npje-systems.de\nProfil bearbeiten\nZum Archiv\nNeu"
    )
    bio = "🚀 Digitale Lösungen für Unternehmen\n💻 Webdesign • Software • SEO"
    name = "PJE Systems | Webdesign & IT | Ingolstadt"
    assert IG.guess_category(header, handle="pje_systems", name=name, bio=bio) == "IT-Unternehmen"
    no_category = header.replace("IT-Unternehmen\n", "")
    assert IG.guess_category(no_category, handle="pje_systems", name=name, bio=bio) is None
    assert IG.guess_category(header, handle="pje_systems", name=name, bio=None) is None  # bio unread: no guess
    no_bio = "pje_systems\nPJE Systems\n0 Beiträge\n3 Follower\n1 Gefolgt\nIT-Unternehmen\nProfil bearbeiten"
    assert IG.guess_category(no_bio, handle="pje_systems", name="PJE Systems", bio="") == "IT-Unternehmen"
