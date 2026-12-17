"""browser.session (UpTik on Sir's computer): argument checks without starting a browser."""

from __future__ import annotations

import pytest

from jarvis_device.actions.browser_session import BrowserSessions, SessionError, chrome_path


async def test_unknown_op_and_closed_session_are_refused() -> None:
    s = BrowserSessions()
    with pytest.raises(SessionError) as e:
        await s.handle({"op": "evaluate", "script": "alert(1)"}, lambda p: p)
    assert e.value.code == "invalid"  # no script evaluation, ever
    with pytest.raises(SessionError, match="nicht"):
        await s.handle({"op": "click", "session": "nope", "selector": "button"}, lambda p: p)


def test_chrome_path_is_a_file_or_none() -> None:
    p = chrome_path()
    assert p is None or p.endswith(("Google Chrome", "chrome.exe", "google-chrome", "google-chrome-stable", "chromium"))


class _Loc:
    def __init__(self, page: _Page, sel: str) -> None:
        self.page, self.sel = page, sel

    async def evaluate_all(self, script: str, arg: str) -> None:
        self.page.calls.append(("evaluate_all", self.sel, script, arg))

    async def count(self) -> int:
        return 3


class _Page:
    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []

    def locator(self, sel: str) -> _Loc:
        return _Loc(self, sel)


async def test_tag_runs_only_the_fixed_marker_script_with_a_checked_name() -> None:
    from jarvis_device.actions.browser_session import TAG_SCRIPT, _Session

    s = BrowserSessions()
    page = _Page()
    s._sessions["sid"] = _Session(None, None, None, page)
    out = await s.handle({"op": "tag", "session": "sid", "selector": "input", "tag": "alt"}, lambda p: p)
    assert out == {"count": 3}
    assert page.calls == [("evaluate_all", "input", TAG_SCRIPT, "alt")]
    for bad in ("", "x" * 30, 'a"]', "Alt Text"):
        with pytest.raises(SessionError) as e:
            await s.handle({"op": "tag", "session": "sid", "selector": "input", "tag": bad}, lambda p: p)
        assert e.value.code == "invalid"


class _BoxLoc:
    def __init__(self, box: dict[str, float] | None) -> None:
        self.first = self
        self._box = box

    async def bounding_box(self, timeout: int = 0) -> dict[str, float] | None:
        return self._box


class _BoxPage:
    def __init__(self, box: dict[str, float] | None) -> None:
        self._box = box
        self.viewport_size = {"width": 360, "height": 640}

    def locator(self, sel: str) -> _BoxLoc:
        return _BoxLoc(self._box)


async def test_box_measures_element_and_viewport_only() -> None:
    from jarvis_device.actions.browser_session import _Session

    s = BrowserSessions()
    s._sessions["sid"] = _Session(None, None, None, _BoxPage({"x": 0, "y": 0, "width": 360, "height": 640}))
    out = await s.handle({"op": "box", "session": "sid", "selector": "canvas"}, lambda p: p)
    assert out == {"box": {"x": 0.0, "y": 0.0, "width": 360.0, "height": 640.0, "vw": 360, "vh": 640}}
    s._sessions["sid2"] = _Session(None, None, None, _BoxPage(None))
    assert await s.handle({"op": "box", "session": "sid2", "selector": "canvas"}, lambda p: p) == {"box": None}


def test_story_context_is_exactly_9_16_and_matches_the_core() -> None:
    from jarvis_device.actions.browser_session import MOBILE_CONTEXT, STORY_CONTEXT

    vp = STORY_CONTEXT["viewport"]
    assert vp["width"] * 16 == vp["height"] * 9
    assert STORY_CONTEXT["device_scale_factor"] * vp["width"] == 1080  # the editor canvas renders 1080×1920
    assert {k: v for k, v in STORY_CONTEXT.items() if k not in ("viewport", "screen")} == {
        k: v for k, v in MOBILE_CONTEXT.items() if k not in ("viewport", "screen")
    }
