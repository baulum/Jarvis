"""Instagram image posts through the queue and the direct Instagram tools through the approval system – fake browser
(``conftest.FakeWeb``) and, for the direct actions, adapter methods replaced by recorders. Never a real platform."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from jarvis.tools.registry import ToolContext
from jarvis.uptik import store as store_module
from jarvis.uptik.adapters.instagram_media import CropDetectedError
from jarvis.uptik.model import ManualReviewError, NotSupportedError
from jarvis.uptik.store import UptikStore

from .conftest import OWNER, T0, approve, connected


def ctx() -> ToolContext:
    return ToolContext(principal=OWNER)


def png(folder: Path, name: str, size: tuple[int, int] = (1080, 1350), color: str = "#101820") -> Path:
    path = folder / name
    Image.new("RGB", size, color).save(path, "PNG")
    return path


@pytest.fixture
def slides(uptik: SimpleNamespace) -> list[Path]:
    folder = uptik.video.parent
    return [png(folder, f"0{i}-slide.png", color=c) for i, c in enumerate(("#101820", "#f2aa4c", "#ffffff"), 1)]


async def ig(ns: SimpleNamespace) -> dict[str, Any]:
    return await connected(ns, "instagram_reels", "pje_systems")


async def run(ns: SimpleNamespace, tool: str, args: dict[str, Any]) -> Any:
    return await ns.executor.execute(tool, args, ctx())


# --------------------------------------------------------------------------- carousel through the queue
async def test_carousel_publish_now_through_approval_and_queue(uptik: SimpleNamespace, slides: list[Path]) -> None:
    acct = await ig(uptik)
    res = await run(uptik, "uptik_publish_now", {
        "images": [str(p) for p in slides], "alt_texts": ["Titelfolie", "", "Kontakt"], "caption": "Relaunch",
        "hashtags": "#webdesign", "platforms": ["instagram_reels"], "pin_after_publish": True,
    })  # fmt: skip
    assert res.status == "approval_required"
    assert await uptik.svc.store.posts() == []  # nothing queued before Sir approves
    out = await approve(uptik, res)
    assert out["status"] == "executed"
    [post] = await uptik.svc.store.posts()
    assert post["media_type"] == "carousel" and post["account_id"] == acct["id"]
    assert [m["name"] for m in post["media"]] == [p.name for p in slides]
    assert [m["alt"] for m in post["media"]] == ["Titelfolie", "", "Kontakt"]
    assert post["options"]["pin_after_publish"] is True
    assert post["video_name"].startswith("Carousel mit 3 Bildern")

    assert await uptik.svc.tick(T0) == [post["id"]]
    done = await uptik.svc.store.post(post["id"])
    assert done["status"] == "published"
    ig_actions = [a for a in uptik.web.actions if a[0] == "instagram_reels"]
    assert ("instagram_reels", "upload_files", [str(p) for p in slides]) in ig_actions  # order kept, one call
    typed = [a[3] for a in ig_actions if a[1] == "insert_text"]
    filled = [a[3] for a in ig_actions if a[1] == "fill"]
    assert "Relaunch\n\n#webdesign" in typed and filled == ["Titelfolie", "Kontakt"]
    assert not any(a[1] == "upload" for a in ig_actions)  # never the single-video upload
    # the fake page has no grid: no guessed URL and no pin – said in the post's events, the post stays published
    events = await uptik.svc.store.events(post["id"])
    assert any(e["kind"] == "note" and "nicht ermittelt" in e["detail"] for e in events)
    view = (await run(uptik, "uptik_history", {})).data["posts"][0]
    assert view["media_type"] == "carousel" and view["media"][2] == {"name": slides[2].name, "alt": "Kontakt"}


async def test_single_image_is_scheduled_at_berlin_time(uptik: SimpleNamespace, slides: list[Path]) -> None:
    await ig(uptik)
    res = await run(uptik, "uptik_schedule_post", {
        "images": [str(slides[0])], "caption": "Morgenpost", "platforms": ["instagram_reels"],
        "publish_at": "2026-11-02 18:30",
    })  # fmt: skip
    ap = await approve(uptik, res)
    assert ap["result"]["data"]["scheduled_for"] == "02.11.2026 18:30 (Berlin)"
    [p] = await uptik.svc.store.posts()
    assert p["media_type"] == "image" and p["scheduled"]
    assert await uptik.svc.tick(T0) == []
    assert await uptik.svc.tick(datetime(2026, 11, 2, 17, 30, tzinfo=UTC)) == [p["id"]]
    assert (await uptik.svc.store.post(p["id"]))["status"] == "published"


async def test_changed_image_after_approval_is_not_posted(uptik: SimpleNamespace, slides: list[Path]) -> None:
    await ig(uptik)
    res = await run(uptik, "uptik_publish_now", {"images": [str(slides[0])], "caption": "x",
                                                  "platforms": ["instagram_reels"]})  # fmt: skip
    await approve(uptik, res)
    png(slides[0].parent, slides[0].name, size=(1080, 1350), color="#ff0000")  # replaced on disk, other bytes
    slides[0].write_bytes(slides[0].read_bytes() + b"tail")
    [pid] = await uptik.svc.tick(T0)
    p = await uptik.svc.store.post(pid)
    assert p["status"] == "failed" and "verändert" in p["last_error"]


@pytest.mark.parametrize(
    ("args", "needle"),
    [
        ({"platforms": ["tiktok"]}, "Bildbeiträge werden nicht unterstützt"),
        ({"alt_texts": ["a", "b"]}, "2 Alt-Texte für 1 Bilder"),
        ({"video": "/x/a.mp4"}, "kein Video angeben"),
        ({"images": ["relative.png"]}, "absoluten Pfad"),
    ],
)
async def test_image_validation_before_the_approval(
    uptik: SimpleNamespace, slides: list[Path], args: dict[str, Any], needle: str
) -> None:
    await ig(uptik)
    await connected(uptik, "tiktok", "PJE TikTok")
    base = {"images": [str(slides[0])], "caption": "x", "platforms": ["instagram_reels"]}
    res = await run(uptik, "uptik_publish_now", {**base, **args})
    assert res.status == "error" and needle in res.message, res.message


async def test_image_rules_ratio_mix_folder_and_pin_for_video(uptik: SimpleNamespace, slides: list[Path],
                                                                tmp_path: Path) -> None:  # fmt: skip
    await ig(uptik)
    square = png(uptik.video.parent, "square.png", size=(1080, 1080))
    res = await run(uptik, "uptik_publish_now", {"images": [str(slides[0]), str(square)], "caption": "x",
                                                  "platforms": ["instagram_reels"]})  # fmt: skip
    assert res.status == "error" and "dasselbe Seitenverhältnis" in res.message
    wide = png(uptik.video.parent, "wide.png", size=(2000, 800))
    res = await run(uptik, "uptik_publish_now", {"images": [str(wide)], "caption": "x",
                                                  "platforms": ["instagram_reels"]})  # fmt: skip
    assert res.status == "error" and "passt nicht" in res.message
    outside = png(tmp_path, "private.png")
    res = await run(uptik, "uptik_publish_now", {"images": [str(outside)], "caption": "x",
                                                  "platforms": ["instagram_reels"]})  # fmt: skip
    assert res.status == "error" and "freigegebenen Ordnern" in res.message
    fake = uptik.video.parent / "not-an-image.png"
    fake.write_bytes(b"no image at all")
    res = await run(uptik, "uptik_publish_now", {"images": [str(fake)], "caption": "x",
                                                  "platforms": ["instagram_reels"]})  # fmt: skip
    assert res.status == "error" and "kein lesbares Bild" in res.message
    res = await run(uptik, "uptik_publish_now", {"video": str(uptik.video), "caption": "x",
                                                  "platforms": ["instagram_reels"], "pin_after_publish": True})  # fmt: skip
    assert res.status == "error" and "nur für Bildbeiträge" in res.message
    res = await run(uptik, "uptik_publish_now", {"images": [str(slides[0])] * 11, "caption": "x",
                                                  "platforms": ["instagram_reels"]})  # fmt: skip
    assert res.status == "error"  # the schema allows at most 10


async def test_video_posts_stay_video_posts(uptik: SimpleNamespace) -> None:
    await ig(uptik)
    await approve(uptik, await run(uptik, "uptik_publish_now", {"video": str(uptik.video), "caption": "Reel",
                                                                "platforms": ["instagram_reels"]}))  # fmt: skip
    [p] = await uptik.svc.store.posts()
    assert p["media_type"] == "video" and p["media"] == []
    await uptik.svc.tick(T0)
    assert (await uptik.svc.store.post(p["id"]))["status"] == "published"
    assert ("instagram_reels", "upload", str(uptik.video)) in uptik.web.actions


async def test_old_database_gets_the_media_columns(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as c:  # the schema of the first release (no media columns)
        c.executescript(store_module._SCHEMA)
        c.execute(
            "INSERT INTO posts (id, group_id, account_id, platform, video_path, video_name, run_at, created_at, "
            "updated_at) VALUES ('p1', 'g1', 'a1', 'tiktok', '/v.mp4', 'v.mp4', 't', 't', 't')"
        )
        assert "media" not in {r[1] for r in c.execute("PRAGMA table_info(posts)")}
    store = UptikStore(path)
    await store.open()
    old_post = await store.post("p1")
    store.close()
    assert old_post is not None and old_post["media_type"] == "video" and old_post["media"] == []
    with sqlite3.connect(path) as c:
        cols = {r[1] for r in c.execute("PRAGMA table_info(posts)")}
    assert {"media_type", "media"} <= cols


# --------------------------------------------------------------------------- the direct tools
NEW_TOOLS = {
    "uptik_instagram_pin_post": "high",
    "uptik_instagram_publish_story": "high",
    "uptik_instagram_create_highlight": "high",
    "uptik_instagram_update_profile": "high",
    "uptik_instagram_archive_post": "high",
    "uptik_instagram_profile_snapshot": "low",
}


def test_tool_risks_no_delete_and_no_username(uptik: SimpleNamespace) -> None:
    specs = {s.name: s for s in uptik.conn.tools()}
    for name, risk in NEW_TOOLS.items():
        assert specs[name].risk == risk, name
        assert specs[name].writes is (risk == "high"), name
    assert not [n for n in specs if "delete" in n or "remove" in n or "loesch" in n]
    profile = specs["uptik_instagram_update_profile"].parameters
    assert "username" not in profile["properties"] and profile["additionalProperties"] is False


class Recorder:
    """Replaces one adapter flow: records the call and the browser view, returns or raises what the test wants."""

    def __init__(self, *outcomes: Any) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, s: Any, *args: Any, **kw: Any) -> Any:
        self.calls.append({"mobile": s.mobile, "story": getattr(s, "story", False), "args": args, "kw": kw})
        if kw.get("source"):  # the story flow hands over the file it uploads – keep a copy of its facts
            with Image.open(kw["source"]) as im:
                self.calls[-1]["source_size"] = im.size
                self.calls[-1]["source_corner"] = im.convert("RGB").getpixel((0, 0))
        out = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(out, BaseException):
            raise out
        return out


def patch(ns: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, name: str, rec: Recorder) -> Recorder:
    monkeypatch.setattr(ns.svc.adapters["instagram_reels"], name, rec)
    return rec


POST = "https://www.instagram.com/pje_systems/p/ABC123/?img_index=1"


async def test_pin_needs_approval_and_runs_in_the_saved_session(
    uptik: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    acct = await ig(uptik)
    rec = patch(uptik, monkeypatch, "pin_post", Recorder({"status": "pinned", "url": "u", "verified": True}))
    res = await run(uptik, "uptik_instagram_pin_post", {"post_url": POST})
    assert res.status == "approval_required" and rec.calls == []
    out = await approve(uptik, res)
    data = out["result"]["data"]
    assert data["status"] == "pinned" and data["mode"] == "desktop" and data["account"] == "pje_systems"
    [call] = rec.calls
    assert call["args"][0] == "https://www.instagram.com/p/ABC123/" and call["args"][2] == "pje_systems"
    session = uptik.web.sessions[-1]
    assert session.state is not None and session.closed  # the stored login, closed afterwards
    assert uptik.svc.vault.load(acct["id"]) is not None
    res = await run(uptik, "uptik_instagram_pin_post", {"post_url": "https://example.com/p/ABC123/"})
    assert res.status == "error" and "instagram.com" in res.message


async def test_archive_tries_desktop_then_mobile_then_reports_not_supported(
    uptik: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    await ig(uptik)
    rec = patch(uptik, monkeypatch, "archive_post", Recorder(NotSupportedError("Im Menü kein „Archivieren“")))
    out = await approve(uptik, await run(uptik, "uptik_instagram_archive_post",
                                         {"post_url": "https://www.instagram.com/reel/DeOerYmooIP/"}))  # fmt: skip
    data = out["result"]["data"]
    assert data["status"] == "not_supported"
    assert "Desktop-Ansicht" in data["reason"] and "mobile Ansicht" in data["reason"]
    assert [c["mobile"] for c in rec.calls] == [False, True]
    assert rec.calls[0]["args"][0] == "https://www.instagram.com/reel/DeOerYmooIP/"

    rec = patch(uptik, monkeypatch, "archive_post", Recorder({"status": "archived", "verified": True}))
    out = await approve(uptik, await run(uptik, "uptik_instagram_archive_post", {"post_url": POST}))
    assert out["result"]["data"]["status"] == "archived" and [c["mobile"] for c in rec.calls] == [False]


async def test_story_runs_in_the_mobile_view_with_a_checked_image(
    uptik: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    await ig(uptik)
    story = png(uptik.video.parent, "story.png", size=(1080, 1920))
    rec = patch(uptik, monkeypatch, "publish_story", Recorder({"status": "published"}))
    res = await run(uptik, "uptik_instagram_publish_story", {"image": str(story)})
    assert res.status == "approval_required"
    out = await approve(uptik, res)
    assert out["result"]["data"]["status"] == "published"
    [call] = rec.calls
    assert call["mobile"] is True and call["story"] is True  # the exact 9:16 phone screen
    assert call["args"][0] == str(story) and call["kw"]["size"] == (1080, 1920) and call["kw"]["source"] == str(story)
    assert "padded" not in out["result"]["data"] and out["result"]["data"]["mode"] == "story"
    assert "uptik.published" in uptik.notifier.events()

    feed = png(uptik.video.parent, "feed.png")
    res = await run(uptik, "uptik_instagram_publish_story", {"image": str(feed)})
    assert res.status == "error" and "1080×1920" in res.message


async def test_story_image_changed_after_approval_is_refused(
    uptik: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    await ig(uptik)
    story = png(uptik.video.parent, "story.png", size=(1080, 1920))
    rec = patch(uptik, monkeypatch, "publish_story", Recorder({"status": "published"}))
    res = await run(uptik, "uptik_instagram_publish_story", {"image": str(story)})
    png(story.parent, story.name, size=(1080, 1920), color="#ff00ff")
    out = await approve(uptik, res)
    assert out["status"] != "executed" or out["result"]["status"] == "error"
    assert rec.calls == []


async def test_story_not_exactly_9_16_is_padded_never_cropped(
    uptik: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    await ig(uptik)
    story = png(uptik.video.parent, "story.png", size=(1080, 1940), color="#0f0f0f")  # 1 % taller – accepted
    rec = patch(uptik, monkeypatch, "publish_story", Recorder({"status": "published"}))
    out = await approve(uptik, await run(uptik, "uptik_instagram_publish_story", {"image": str(story)}))
    data = out["result"]["data"]
    [call] = rec.calls
    assert call["kw"]["size"] == (1091, 1940) and call["source_size"] == (1091, 1940)
    assert call["args"][0] != str(story) and call["source_corner"] == (15, 15, 15)  # padded in the edge colour
    assert data["status"] == "published" and data["padded"]["color"] == "#0f0f0f"
    assert data["padded"]["source"] == [1080, 1940] and data["padded"]["width"] == 1091
    assert not Path(call["args"][0]).exists()  # the temporary file is gone afterwards


async def test_story_crop_detected_is_padded_to_the_editor_shape_and_tried_once_more(
    uptik: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    await ig(uptik)
    story = png(uptik.video.parent, "story.png", size=(1080, 1920))
    crop = CropDetectedError("Editor 390×844", details={"surface": [390, 844], "image": [1080, 1920]})
    rec = patch(uptik, monkeypatch, "publish_story", Recorder(crop, {"status": "published"}))
    out = await approve(uptik, await run(uptik, "uptik_instagram_publish_story", {"image": str(story)}))
    data = out["result"]["data"]
    assert len(rec.calls) == 2 and data["status"] == "published"
    w, h = rec.calls[1]["kw"]["size"]
    assert (w, h) == (1080, 2337) and abs(w / h - 390 / 844) < 0.001  # bars above and below, nothing cut
    assert data["first_attempt"]["code"] == "crop_detected"
    assert data["padded"]["pad"][0] == 0 and data["padded"]["pad"][1] > 0


async def test_story_preview_mismatch_is_not_retried_and_not_shared(
    uptik: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    await ig(uptik)
    story = png(uptik.video.parent, "story.png", size=(1080, 1920))
    crop = CropDetectedError("Vorschau", details={"surface": [360, 640], "preview_diff": 0.09})
    rec = patch(uptik, monkeypatch, "publish_story", Recorder(crop))
    out = await approve(uptik, await run(uptik, "uptik_instagram_publish_story", {"image": str(story)}))
    data = out["result"]["data"]
    assert len(rec.calls) == 1
    assert data["status"] == "failed" and data["code"] == "crop_detected" and data["details"]["preview_diff"] == 0.09
    assert "uptik.published" not in uptik.notifier.events()


async def test_highlight_desktop_first_with_cover_image(
    uptik: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    await ig(uptik)
    cover = png(uptik.video.parent, "cover.png", size=(1080, 1080))
    rec = patch(uptik, monkeypatch, "create_highlight", Recorder({"status": "created", "verified": True}))
    res = await run(uptik, "uptik_instagram_create_highlight",
                    {"name": "Projekte", "story_count": 3, "cover_image": str(cover)})  # fmt: skip
    out = await approve(uptik, res)
    assert out["result"]["data"]["status"] == "created"
    [call] = rec.calls
    assert call["mobile"] is False  # the desktop dialog is the one checked live
    assert call["kw"]["name"] == "Projekte" and call["kw"]["story_count"] == 3 and call["kw"]["skip_newest"] == 0
    assert call["kw"]["cover_path"] == str(cover) and call["kw"]["handle"] == "pje_systems"
    assert call["kw"]["today"] == T0.astimezone().date()
    res = await run(uptik, "uptik_instagram_create_highlight", {"name": "Viel zu langer Name"})
    assert res.status == "error"


async def test_highlight_skip_newest_is_passed_and_checked(
    uptik: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    await ig(uptik)
    rec = patch(uptik, monkeypatch, "create_highlight", Recorder({"status": "created", "verified": True}))
    res = await run(uptik, "uptik_instagram_create_highlight", {"name": "Projekte", "story_count": 2, "skip_newest": 3})
    assert res.status == "approval_required" and "3 neuesten übersprungen" in (res.message or str(res))
    await approve(uptik, res)
    assert rec.calls[0]["kw"]["skip_newest"] == 3 and rec.calls[0]["kw"]["story_count"] == 2
    for bad in ({"skip_newest": -1}, {"skip_newest": 29, "story_count": 2}):
        res = await run(uptik, "uptik_instagram_create_highlight", {"name": "X", **bad})
        assert res.status == "error"


async def test_profile_never_takes_a_username_and_retries_missing_fields_mobile(
    uptik: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    await ig(uptik)
    res = await run(uptik, "uptik_instagram_update_profile", {"username": "neu", "bio": "x"})
    assert res.status == "error"  # no such parameter
    desktop = {
        "fields": {
            "display_name": {"status": "not_supported", "reason": "Kontenübersicht"},
            "bio": {"status": "updated"},
            "category": {"status": "not_supported", "reason": "App"},
        }
    }
    mobile = {"fields": {"display_name": {"status": "updated"}}}  # fmt: skip
    rec = patch(uptik, monkeypatch, "update_profile", Recorder(desktop, mobile))
    res = await run(uptik, "uptik_instagram_update_profile",
                    {"display_name": "PJE Systems", "bio": "Websites für KMU", "category": "Webdesigner"})  # fmt: skip
    assert res.status == "approval_required"
    out = await approve(uptik, res)
    data = out["result"]["data"]
    assert data["fields"]["display_name"] == {"status": "updated", "mode": "mobile"}
    assert data["fields"]["bio"] == {"status": "updated"}
    assert data["fields"]["category"]["status"] == "not_supported"
    assert data["status"] == "partial"
    assert [c["mobile"] for c in rec.calls] == [False, True]
    assert rec.calls[1]["args"][1] == {"display_name": "PJE Systems"}  # only the missing field, never the category
    res = await run(uptik, "uptik_instagram_update_profile", {"website": "pje-systems.de"})
    assert res.status == "error" and "http" in res.message


async def test_roadblock_in_a_direct_action_stops_the_account(
    uptik: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    acct = await ig(uptik)
    patch(uptik, monkeypatch, "pin_post", Recorder(ManualReviewError("Captcha erkannt", code="captcha")))
    out = await approve(uptik, await run(uptik, "uptik_instagram_pin_post", {"post_url": POST}))
    data = out["result"]["data"]
    assert data["status"] == "blocked" and data["step"] == "start"
    a = await uptik.svc.account(acct["id"])
    assert a["circuit_state"] == "tripped" and a["circuit_code"] == "captcha"
    assert "uptik.circuit" in uptik.notifier.events()
    res = await run(uptik, "uptik_instagram_pin_post", {"post_url": POST})
    assert res.status == "error" and "angehalten" in res.message


async def test_snapshot_is_low_risk_and_runs_without_approval(
    uptik: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    await ig(uptik)
    snap = {"name": "PJE Systems", "grid": [], "screenshot": None}
    rec = patch(uptik, monkeypatch, "profile_snapshot", Recorder(snap))
    res = await run(uptik, "uptik_instagram_profile_snapshot", {})
    assert res.status == "ok", res.message
    assert res.data["status"] == "ok" and res.data["name"] == "PJE Systems" and res.data["mode"] == "desktop"
    assert rec.calls[0]["mobile"] is False and rec.calls[0]["args"][1] == "pje_systems"


async def test_direct_action_errors_carry_step_and_dom(uptik: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis.uptik.model import RetryableError

    await ig(uptik)

    async def broken(s: Any, url: str, tr: Any, handle: str) -> Any:
        await tr.step("Beitrag geöffnet")
        raise RetryableError("„…“ (Weitere Optionen) nicht gefunden – Selektor: x; Seite: y", code="selector")

    monkeypatch.setattr(uptik.svc.adapters["instagram_reels"], "archive_post", broken)
    out = await approve(uptik, await run(uptik, "uptik_instagram_archive_post", {"post_url": POST}))
    data = out["result"]["data"]
    assert data["status"] == "failed" and data["step"] == "Beitrag geöffnet"
    assert "Weitere Optionen" in data["error"] and data["dom_excerpt"] == "<div>fake</div>"
    assert data["log_dir"] and "ig-archive-desktop" in data["log_dir"]
