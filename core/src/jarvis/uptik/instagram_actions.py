"""Direct Instagram actions of the UpTik connector (not queued): pin a post, publish an image story, create a
highlight, edit the profile, archive a post, read a profile snapshot.

Each runs in a browser with the account's saved session, under the same rules as a queued post: one browser per
account at a time (the account lock of the worker), the circuit breaker (a roadblock stops the account, Sir resumes it),
the session is stored again afterwards, a screenshot after each step. The agent tools in ``tools`` call ``prepare_*``
before the approval (accounts, files and values are checked and shown) and the action after it – every action with an
effect outside Jarvis is risk *high*.

``modes`` lists the browser views to try in order (``desktop`` / ``mobile`` = phone emulation / ``story`` = the phone
emulation with an exact 9:16 screen for the story editor). A view that does not offer the action
(``NotSupportedError``) hands over to the next; if none does, the result is ``not_supported`` with the reasons – never
a pretended success.

Stories are never cropped: a picture that is not exactly 9:16 is padded (edge colour, Pillow, temporary file) before
the upload; if the editor surface still has another aspect ratio (e.g. an older Device Agent with the iPhone screen),
the adapter stops before sharing with ``crop_detected`` and the picture is padded to the measured surface and tried
once more. A preview that differs from the picture for other reasons stays ``failed`` – nothing is shared.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import tempfile
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from jarvis.security.audit import audit
from jarvis.tools.executor import ToolUserError
from jarvis.uptik.adapters.instagram_media import (
    BIO_MAX,
    HIGHLIGHT_NAME_MAX,
    NAME_MAX,
    WEBSITE_MAX,
    InstagramAdapter,
    canonical_post_url,
)
from jarvis.uptik.circuit import LOGIN_REQUIRED, BlockSignal
from jarvis.uptik.images import ImageInfo, check_image, pad_to_ratio
from jarvis.uptik.images import notes as image_notes
from jarvis.uptik.model import ManualReviewError, NotSupportedError, UptikError
from jarvis.uptik.trace import StepTrace

if TYPE_CHECKING:
    from jarvis.uptik.runners import BrowserSession
    from jarvis.uptik.service import UptikService

PLATFORM = "instagram_reels"
Run = Callable[[InstagramAdapter, "BrowserSession", StepTrace, dict[str, Any], list[str]], Awaitable[dict[str, Any]]]
PROFILE_FIELDS = ("display_name", "bio", "website", "category")
STORY_RATIO = 9 / 16
VIEWS = {"desktop": "Desktop-Ansicht", "mobile": "mobile Ansicht", "story": "mobile Story-Ansicht (9:16)"}
_URL_RE = re.compile(r"^https?://[^\s<>\"]{3,}$")


def _safe(msg: str) -> str:
    from jarvis.uptik.service import safe_message

    return safe_message(msg)


class InstagramActions:
    def __init__(self, svc: UptikService) -> None:
        self.svc = svc

    # ------------------------------------------------------------------ accounts and files
    async def account(self, ref: str | None) -> dict[str, Any]:
        """The Instagram account by id or label; without ``ref`` the single connected one."""
        await self.svc.ensure_open()
        accounts = await self.svc.store.accounts(PLATFORM)
        if ref:
            hit = next((a for a in accounts if a["id"] == ref or a["label"].lower() == str(ref).lower()), None)
            if hit is None:
                raise ToolUserError(f"Unbekanntes Instagram-Konto „{ref}“")
        else:
            cands = [a for a in accounts if a["status"] == "connected"]
            if not cands:
                raise ToolUserError("Kein verbundenes Instagram-Konto")
            if len(cands) > 1:
                names = ", ".join(f"{a['label']} ({a['id'][:8]})" for a in cands)
                raise ToolUserError(f"Mehrere Instagram-Konten – bitte account angeben: {names}")
            hit = cands[0]
        if hit["status"] != "connected" or not self.svc.vault.exists(hit["id"]):
            raise ToolUserError(f"Konto „{hit['label']}“ ist nicht angemeldet (gespeicherte Sitzung fehlt)")
        if hit["circuit_state"] != "ok":
            raise ToolUserError(
                f"Konto „{hit['label']}“ ist angehalten ({hit['circuit_reason']}) – manuelle Prüfung nötig"
            )
        return hit

    async def image(self, ref: str, kind: str) -> ImageInfo:
        info = await self.svc.resolve_image(ref)
        problems = check_image(info, kind)
        if problems:
            raise ToolUserError("Bild nicht verwendbar: " + "; ".join(problems))
        return info

    @staticmethod
    def _image_args(prefix: str, info: ImageInfo, kind: str) -> dict[str, Any]:
        return {
            prefix: info.path,
            f"{prefix}_name": info.name,
            f"{prefix}_size": info.size,
            f"{prefix}_sha256": info.sha256,
            f"{prefix}_notes": image_notes([info], kind),
        }

    async def recheck(self, a: dict[str, Any], prefix: str, kind: str) -> Path | None:
        """The approved file is still exactly the one that was shown (size + hash)."""
        if not a.get(prefix):
            return None
        if not a.get(f"{prefix}_sha256"):
            a.update(self._image_args(prefix, await self.image(str(a[prefix]), kind), kind))
        info = await self.image(str(a[prefix]), kind)
        if info.size != int(a.get(f"{prefix}_size") or -1) or info.sha256 != a.get(f"{prefix}_sha256"):
            raise ToolUserError(f"„{info.name}“ wurde seit der Freigabe verändert")
        return Path(info.path)

    @staticmethod
    def post_url(raw: str) -> str:
        url = canonical_post_url(str(raw or ""))
        if url is None or "instagram.com" not in str(raw):
            raise ToolUserError("Beitrags-URL von instagram.com angeben, z. B. https://www.instagram.com/p/ABC123/")
        return url

    def _account_args(self, acct: dict[str, Any]) -> dict[str, Any]:
        return {"account": acct["id"], "account_label": acct["label"], "handle": self.svc.handle_of(acct)}

    # ------------------------------------------------------------------ the browser run
    async def run(
        self,
        ref: str | None,
        kind: str,
        fn: Run,
        *,
        modes: Sequence[str] = ("desktop",),
        files: Sequence[Path] = (),
        actor: str = "",
    ) -> dict[str, Any]:
        acct = await self.account(ref)
        state = self.svc.vault.load(acct["id"])
        if state is None:
            raise ToolUserError(f"Konto „{acct['label']}“: gespeicherte Sitzung lässt sich nicht öffnen – neu anmelden")
        adapter = self.svc.adapters[PLATFORM]
        if not isinstance(adapter, InstagramAdapter):
            raise ToolUserError("Der Instagram-Adapter kann keine Bild- und Profilfunktionen")
        runner = self.svc.runner_for(acct)
        ok, why = await runner.available()
        if not ok:
            raise ToolUserError(f"Browser nicht verfügbar: {why}")
        lock = self.svc._locks.setdefault(acct["id"], asyncio.Lock())
        async with lock:
            self.svc._running.add(acct["id"])
            try:
                out = await self._run_modes(acct, state, adapter, runner, kind, fn, modes, files)
            finally:
                self.svc._running.discard(acct["id"])
        out.setdefault("account", acct["label"])
        await audit(
            actor or "system",
            f"uptik.instagram.{kind}",
            target=acct["id"],
            outcome=str(out.get("status")),
            details={"mode": out.get("mode"), "log_dir": out.get("log_dir")},
        )
        await self.svc._changed(account_id=acct["id"])
        return out

    async def _run_modes(
        self,
        acct: dict[str, Any],
        state: dict[str, Any],
        adapter: InstagramAdapter,
        runner: Any,
        kind: str,
        fn: Run,
        modes: Sequence[str],
        files: Sequence[Path],
    ) -> dict[str, Any]:
        reasons: list[str] = []
        last: dict[str, Any] = {}
        for mode in modes:
            staged: list[str] = []
            session = None
            login_lost = False
            view = VIEWS.get(mode, mode)
            try:
                for f in files:
                    staged.append(await runner.stage_video(f))
                session = await runner.open(
                    state,
                    headless=bool(self.svc.settings["headless"]),
                    mobile=mode in ("mobile", "story"),
                    **({"story": True} if mode == "story" else {}),
                )
                trace = StepTrace.for_run(session, self.svc.logs_dir, f"ig-{kind}-{mode}", acct["id"], self.svc.clock())
                try:
                    out = await fn(adapter, session, trace, acct, staged)
                    await self.svc.store.update_account(acct["id"], last_used_at=_now_iso(self.svc))
                    return {**out, "mode": mode, **trace.view()}
                except NotSupportedError as e:
                    info = await trace.failure(e)
                    reasons.append(f"{view}: {_safe(str(e))}")
                    last = {**info, **trace.view()}
                    continue
                except ManualReviewError as e:
                    login_lost = e.code == LOGIN_REQUIRED.code
                    info = await trace.failure(e)
                    await self.svc.trip_account(acct, BlockSignal(e.code, str(e), e.code))
                    return {"status": "blocked", "mode": mode, **info, "error": _safe(str(e)), **trace.view()}
                except UptikError as e:
                    info = await trace.failure(e)
                    extra: dict[str, Any] = {"code": e.code}
                    details = getattr(e, "details", None)
                    if details:
                        extra["details"] = dict(details)
                    return {"status": "failed", "mode": mode, **info, **extra, "error": _safe(str(e)), **trace.view()}
                except Exception as e:
                    info = await trace.failure(e)
                    err = f"Browserfehler ({type(e).__name__}): {_safe(str(e))}"
                    return {"status": "failed", "mode": mode, **info, "error": err, **trace.view()}
            finally:
                if session is not None:
                    if not login_lost:
                        with contextlib.suppress(Exception):
                            self.svc.vault.save(acct["id"], await session.storage_state())
                    with contextlib.suppress(Exception):
                        await session.close()
                for st in staged:
                    with contextlib.suppress(Exception):
                        await runner.release_video(st)
        return {"status": "not_supported", "reason": " | ".join(reasons), **last}

    async def _handle(self, ad: InstagramAdapter, s: BrowserSession, acct: dict[str, Any]) -> str:
        return await ad.own_handle(s, self.svc.handle_of(acct))

    # ------------------------------------------------------------------ pin
    async def prepare_pin(self, a: dict[str, Any]) -> dict[str, Any]:
        acct = await self.account(a.get("account"))
        return {**a, "post_url": self.post_url(a.get("post_url", "")), **self._account_args(acct)}

    async def pin(self, a: dict[str, Any], actor: str) -> dict[str, Any]:
        url = self.post_url(a.get("post_url", ""))

        async def fn(
            ad: InstagramAdapter, s: BrowserSession, tr: StepTrace, acct: dict[str, Any], _f: list[str]
        ) -> Any:
            return await ad.pin_post(s, url, tr, await self._handle(ad, s, acct))

        return await self.run(a.get("account"), "pin", fn, modes=("desktop", "mobile"), actor=actor)

    # ------------------------------------------------------------------ archive (never delete)
    async def prepare_archive(self, a: dict[str, Any]) -> dict[str, Any]:
        acct = await self.account(a.get("account"))
        return {**a, "post_url": self.post_url(a.get("post_url", "")), **self._account_args(acct)}

    async def archive(self, a: dict[str, Any], actor: str) -> dict[str, Any]:
        url = self.post_url(a.get("post_url", ""))

        async def fn(
            ad: InstagramAdapter, s: BrowserSession, tr: StepTrace, acct: dict[str, Any], _f: list[str]
        ) -> Any:
            return await ad.archive_post(s, url, tr, await self._handle(ad, s, acct))

        return await self.run(a.get("account"), "archive", fn, modes=("desktop", "mobile"), actor=actor)

    # ------------------------------------------------------------------ story
    async def prepare_story(self, a: dict[str, Any]) -> dict[str, Any]:
        acct = await self.account(a.get("account"))
        info = await self.image(str(a.get("image") or ""), "story")
        return {**a, **self._image_args("image", info, "story"), **self._account_args(acct)}

    async def story(self, a: dict[str, Any], actor: str) -> dict[str, Any]:
        path = await self.recheck(a, "image", "story")
        if path is None:
            raise ToolUserError("image fehlt")
        with tempfile.TemporaryDirectory(prefix="uptik-story-") as tmp:
            padded = await asyncio.to_thread(pad_to_ratio, path, STORY_RATIO, Path(tmp) / f"{path.stem}-9x16.png")
            upload = Path(padded["path"]) if padded else path
            out = await self._story_run(a, upload, actor)
            details = out.get("details") or {}
            surface = details.get("surface")
            if (
                out.get("status") == "failed"
                and out.get("code") == "crop_detected"
                and surface
                and "preview_diff" not in details
                and surface[0] > 0
                and surface[1] > 0
            ):
                # the editor has another shape than 9:16 – fit the picture to exactly that shape and try once more
                refit = await asyncio.to_thread(
                    pad_to_ratio, path, surface[0] / surface[1], Path(tmp) / f"{path.stem}-fit.png"
                )
                if refit:
                    first = {k: out.get(k) for k in ("error", "code", "details", "log_dir")}
                    out = await self._story_run(a, Path(refit["path"]), actor)
                    out["first_attempt"] = first
                    padded = refit
        if padded:
            out["padded"] = {k: v for k, v in padded.items() if k != "path"}
        if out.get("status") == "published":
            await self.svc._notify("uptik.published", "Instagram-Story veröffentlicht", f"„{path.name}“")
        return out

    async def _story_run(self, a: dict[str, Any], upload: Path, actor: str) -> dict[str, Any]:
        from PIL import Image

        def _size() -> tuple[int, int]:
            with Image.open(upload) as im:
                return int(im.size[0]), int(im.size[1])

        size = await asyncio.to_thread(_size)

        async def fn(ad: InstagramAdapter, s: BrowserSession, tr: StepTrace, acct: dict[str, Any], f: list[str]) -> Any:
            return await ad.publish_story(s, f[0], tr, size=size, source=str(upload))

        return await self.run(a.get("account"), "story", fn, modes=("story",), files=[upload], actor=actor)

    # ------------------------------------------------------------------ highlight
    async def prepare_highlight(self, a: dict[str, Any]) -> dict[str, Any]:
        acct = await self.account(a.get("account"))
        name = str(a.get("name") or "").strip()
        if not name or len(name) > HIGHLIGHT_NAME_MAX:
            raise ToolUserError(f"Highlight-Name mit 1–{HIGHLIGHT_NAME_MAX} Zeichen angeben")
        count = int(a.get("story_count") or 1)
        if not 1 <= count <= 30:
            raise ToolUserError("story_count: 1–30 (Storys von heute)")
        skip = int(a.get("skip_newest") or 0)
        if not 0 <= skip <= 29 or skip + count > 30:
            raise ToolUserError("skip_newest: 0–29, skip_newest + story_count höchstens 30")
        idx = a.get("cover_story_index")
        if idx is not None and not 1 <= int(idx) <= count:
            raise ToolUserError(f"cover_story_index: 1–{count}")
        out = {**a, "name": name, "story_count": count, "skip_newest": skip, **self._account_args(acct)}
        if a.get("cover_image"):
            out.update(self._image_args("cover_image", await self.image(str(a["cover_image"]), "cover"), "cover"))
        return out

    async def highlight(self, a: dict[str, Any], actor: str) -> dict[str, Any]:
        a = {**a, "name": str(a.get("name") or "").strip()}
        cover = await self.recheck(a, "cover_image", "cover")
        count = int(a.get("story_count") or 1)
        skip = int(a.get("skip_newest") or 0)
        today = self.svc.clock().astimezone().date()  # Instagram dates the tiles in the browser's (local) time

        async def fn(ad: InstagramAdapter, s: BrowserSession, tr: StepTrace, acct: dict[str, Any], f: list[str]) -> Any:
            return await ad.create_highlight(
                s,
                tr,
                handle=await self._handle(ad, s, acct),
                name=a["name"],
                story_count=count,
                skip_newest=skip,
                cover_path=f[0] if f else None,
                cover_story_index=int(a["cover_story_index"]) if a.get("cover_story_index") else None,
                today=today,
            )

        files = [cover] if cover else []
        # the desktop dialog is the one checked live (2026-12-17); the mobile view showed no „New“ entry
        return await self.run(a.get("account"), "highlight", fn, modes=("desktop", "mobile"), files=files, actor=actor)

    # ------------------------------------------------------------------ profile (never the username)
    async def prepare_profile(self, a: dict[str, Any]) -> dict[str, Any]:
        if "username" in a or "benutzername" in a:
            raise ToolUserError("Der Benutzername wird nie geändert")
        acct = await self.account(a.get("account"))
        changes = {k: a[k] for k in PROFILE_FIELDS if a.get(k) is not None}
        if not changes and not a.get("profile_picture"):
            raise ToolUserError("Mindestens eines angeben: display_name, bio, website, category, profile_picture")
        problems = []
        if len(str(changes.get("display_name", ""))) > NAME_MAX:
            problems.append(f"Name: höchstens {NAME_MAX} Zeichen")
        if len(str(changes.get("bio", ""))) > BIO_MAX:
            problems.append(f"Bio: höchstens {BIO_MAX} Zeichen")
        web = str(changes.get("website", ""))
        if web and (len(web) > WEBSITE_MAX or not _URL_RE.match(web)):
            problems.append("Website: vollständige http(s)-Adresse angeben")
        if problems:
            raise ToolUserError("; ".join(problems))
        out = {**a, **self._account_args(acct)}
        if a.get("profile_picture"):
            info = await self.image(str(a["profile_picture"]), "avatar")
            out.update(self._image_args("profile_picture", info, "avatar"))
        return out

    async def profile(self, a: dict[str, Any], actor: str) -> dict[str, Any]:
        if "username" in a:
            raise ToolUserError("Der Benutzername wird nie geändert")
        changes = {k: a[k] for k in PROFILE_FIELDS if a.get(k) is not None}
        avatar = await self.recheck(a, "profile_picture", "avatar")

        def make(fields: dict[str, Any], with_avatar: bool) -> Run:
            async def fn(
                ad: InstagramAdapter, s: BrowserSession, tr: StepTrace, acct: dict[str, Any], f: list[str]
            ) -> Any:
                return await ad.update_profile(s, tr, fields, f[0] if (with_avatar and f) else None)

            return fn

        files = [avatar] if avatar else []
        out = await self.run(a.get("account"), "profile", make(changes, True), files=files, actor=actor)
        fields: dict[str, Any] = dict(out.get("fields") or {})
        # what the desktop page does not offer (e.g. the name): try once more in the mobile view, those fields only
        retry = {k: changes[k] for k, v in fields.items() if k in changes and v.get("status") == "not_supported"}
        retry.pop("category", None)
        if retry and out.get("status") is None:
            again = await self.run(a.get("account"), "profile", make(retry, False), modes=("mobile",), actor=actor)
            for k, v in (again.get("fields") or {}).items():
                if v.get("status") != "not_supported":
                    fields[k] = {**v, "mode": "mobile"}
                else:
                    fields[k] = {
                        **fields[k],
                        "reason": f"{fields[k].get('reason')} (auch mobil nicht: {v.get('reason')})",
                    }
            out["mobile_retry"] = {"status": again.get("status", "ok"), "log_dir": again.get("log_dir")}
        if out.get("status") is None:
            states = {v.get("status") for v in fields.values()}
            out["status"] = (
                "ok"
                if states <= {"updated", "unchanged"}
                else ("partial" if states & {"updated", "unchanged"} else "failed")
            )
            if states == {"not_supported"}:
                out["status"] = "not_supported"
        out["fields"] = fields
        return out

    # ------------------------------------------------------------------ snapshot (read only)
    async def snapshot(self, a: dict[str, Any], actor: str) -> dict[str, Any]:
        async def fn(
            ad: InstagramAdapter, s: BrowserSession, tr: StepTrace, acct: dict[str, Any], _f: list[str]
        ) -> Any:
            handle = await self._handle(ad, s, acct)
            return {"status": "ok", **await ad.profile_snapshot(s, tr, handle)}

        return await self.run(a.get("account"), "snapshot", fn, actor=actor)


def _now_iso(svc: UptikService) -> str:
    from jarvis.uptik.timing import iso

    return iso(svc.clock())
