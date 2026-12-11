"""Blogpost-Zeitpläne: Prompts indexierbar + conversion-orientiert (scripts/blog-schedules) und das Werkzeug
schedule_update, mit dem Jarvis bestehende Aufgaben inhaltlich ändern kann."""

from __future__ import annotations

import importlib.util
import json
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from jarvis.coding.runner import split_test_command
from jarvis.connectors.system import SystemConnector
from jarvis.security.auth import Principal
from jarvis.tools.executor import ToolUserError
from jarvis.tools.registry import ToolContext

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "blog-schedules" / "update_blog_prompts.py"
_spec = importlib.util.spec_from_file_location("update_blog_prompts", SCRIPT)
assert _spec and _spec.loader
blog = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = blog  # dataclass löst Annotationen über sys.modules auf
_spec.loader.exec_module(blog)

REQUIRED_TERMS = (
    "index, follow",
    "canonical",
    "sitemap",
    "noindex-Prüfung",
    "Call-to-Action",
    "Meta-Description",
    "coding_start_job",
    "test_command",
)


@pytest.mark.parametrize("target", blog.TARGETS, ids=lambda t: t.name)
def test_prompt_covers_index_and_conversion(target: Any) -> None:
    text = blog.build_prompt(target.site, target.slot).lower()
    for term in REQUIRED_TERMS:
        assert term.lower() in text, f"{target.name}: '{term}' fehlt"
    for term in ("noindex", "follow", "index", "sitemap.xml", "kontakt"):
        assert term in text
    # Wahrheitsgebot und Zielgruppe
    assert "keine erfundenen preise" in text and "kundennamen" in text and "garantien" in text
    assert target.site.domain in text and target.site.path.lower() in text


def test_four_targets_keep_ids_names_and_cron() -> None:
    assert {(t.sid, t.name, t.cron) for t in blog.TARGETS} == {
        ("50ed06fd-2ffa-4103-879c-d4fe05156da6", "Apo HR Blogpost Vormittag", "0 8 * * *"),
        ("91191ba8-5d39-4f19-b5dc-91d614225677", "Apo HR Blogpost Nachmittag", "0 14 * * *"),
        ("0b473f3b-714b-4236-8f85-eb2727b37b66", "PJE Systems Blogpost Vormittag", "0 9 * * *"),
        ("c3492925-9c19-40a5-b1fd-bfa77045a41b", "PJE Systems Blogpost Nachmittag", "0 15 * * *"),
    }


def test_site_specific_targets() -> None:
    apo = blog.build_prompt(blog.APO, "vormittag")
    pje = blog.build_prompt(blog.PJE, "nachmittag")
    assert "Apothekenleitung" in apo and "/app/signup" in apo and "https://apohr-portal.de/blog/<slug>" in apo
    assert "https://pje-systems.de/blog/<slug>/" in pje and "/projekt-check/" in pje and "/kontakt/" in pje
    assert "Apo HR" not in pje and "pje-systems.de" not in apo  # Daten eines Kunden nie für den anderen
    assert "auch den heutigen Vormittagsbeitrag" in pje and "zweiten neuen Blogbeitrag" in pje


@pytest.mark.parametrize("site", [blog.APO, blog.PJE], ids=lambda s: s.domain)
def test_test_command_is_runnable_by_the_runner(site: Any) -> None:
    steps = split_test_command(blog.test_command(site))
    assert [s[:3] for s in steps] == [
        ["npm", "run", "blog:check"],
        ["npm", "run", "build"],
        ["node", "scripts/index-check.mjs", "--host"],
    ]
    assert steps[2][3] == site.domain
    assert blog.build_prompt(site, "vormittag").count(blog.test_command(site)) == 1


def test_embedded_index_check_script_is_in_every_prompt() -> None:
    assert "process.exit(1)" in blog.INDEX_CHECK and "canonical" in blog.INDEX_CHECK
    for t in blog.TARGETS:
        assert blog.INDEX_CHECK in blog.build_prompt(t.site, t.slot)


# ------------------------------------------------------------------ schedule_update tool
class FakeScheduler:
    def __init__(self) -> None:
        self.sched = SimpleNamespace(
            id=uuid.uuid4(),
            name="Test",
            cron="0 8 * * *",
            enabled=True,
            action={"type": "prompt", "prompt": "alt"},
            next_run_at=datetime(2026, 11, 17, 7, 0, tzinfo=UTC),
        )
        self.calls: list[tuple[Any, ...]] = []

    async def list(self) -> list[Any]:
        return [self.sched, SimpleNamespace(**{**vars(self.sched), "id": uuid.uuid4(), "action": {"type": "tool"}})]

    async def update(self, sid: uuid.UUID, actor: str, **fields: Any) -> Any:
        self.calls.append((sid, actor, fields))
        if sid != self.sched.id:
            return None
        if fields.get("prompt") == "":
            raise ValueError("Die Anweisung darf nicht leer sein")
        for k, v in fields.items():
            if k == "prompt":
                self.sched.action = {**self.sched.action, "prompt": v}
            else:
                setattr(self.sched, k, v)
        return self.sched


def _tool(name: str) -> tuple[FakeScheduler, Any, ToolContext]:
    sched = FakeScheduler()
    tool = next(t for t in SystemConnector(SimpleNamespace(scheduler=sched)).tools() if t.name == name)
    return sched, tool, ToolContext(principal=Principal(id="owner", role="owner", channel="test"))


async def test_schedule_update_changes_only_given_fields() -> None:
    sched, tool, ctx = _tool("schedule_update")
    out = await tool.handler(ctx, {"id": str(sched.sched.id), "prompt": "neu"})
    assert sched.sched.action == {"type": "prompt", "prompt": "neu"}
    assert sched.calls[0][2] == {"prompt": "neu"}  # name, cron, enabled bleiben unberührt
    assert out["id"] == str(sched.sched.id) and out["cron"] == "0 8 * * *" and out["name"] == "Test"
    assert tool.risk == "medium" and "schedule_list" in tool.description


async def test_schedule_update_rejects_bad_input() -> None:
    sched, tool, ctx = _tool("schedule_update")
    with pytest.raises(ToolUserError):
        await tool.handler(ctx, {"id": "keine-uuid", "prompt": "x"})
    with pytest.raises(ToolUserError, match="Nichts zu ändern"):
        await tool.handler(ctx, {"id": str(sched.sched.id)})
    with pytest.raises(ToolUserError, match="nicht gefunden"):
        await tool.handler(ctx, {"id": str(uuid.uuid4()), "name": "x"})
    with pytest.raises(ToolUserError, match="leer"):
        await tool.handler(ctx, {"id": str(sched.sched.id), "prompt": ""})
    assert sched.sched.action["prompt"] == "alt"


async def test_schedule_list_shows_prompt_only_for_prompt_schedules() -> None:
    sched, tool, ctx = _tool("schedule_list")
    rows = await tool.handler(ctx, {})
    assert rows[0]["prompt"] == "alt"
    assert "prompt" not in rows[1]
    assert set(rows[0]) == {"id", "name", "cron", "enabled", "next_run", "prompt"}


# ------------------------------------------------------------------ schedule_list: lange Prompts
def _sched(name: str, prompt: str | None, *, enabled: bool = True) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        name=name,
        cron="0 8 * * *",
        enabled=enabled,
        action={"type": "prompt", "prompt": prompt} if prompt is not None else {"type": "tool"},
        next_run_at=None,
    )


def _list_tool(schedules: list[Any]) -> tuple[Any, ToolContext]:
    class ListScheduler:
        async def list(self) -> list[Any]:
            return schedules

    tool = next(
        t for t in SystemConnector(SimpleNamespace(scheduler=ListScheduler())).tools() if t.name == "schedule_list"
    )
    return tool, ToolContext(principal=Principal(id="owner", role="owner", channel="test"))


LONG = "Skript: " + "console.log('x');\n" * 1200  # > 20.000 Zeichen, wie der Apo-HR-Blogprompt mit Skript


async def test_long_prompt_does_not_hide_following_schedules() -> None:
    from jarvis.mcp.server import MAX_RESULT_CHARS

    schedules = [_sched("Apo HR Blogpost Vormittag", LONG)] + [
        _sched(f"Plan {i}", "kurz " * 30, enabled=i % 2 == 0) for i in range(25)
    ]
    schedules.append(_sched("Überwachung Makler-Kampagne", "einmalig prüfen, dann deaktivieren"))
    tool, ctx = _list_tool(schedules)
    rows = await tool.handler(ctx, {})
    assert {r["id"] for r in rows} == {str(s.id) for s in schedules}
    for r in rows:
        assert set(r) >= {"id", "name", "cron", "enabled", "next_run"}
    long_row = next(r for r in rows if r["name"] == "Apo HR Blogpost Vormittag")
    assert long_row["prompt"].endswith(f"… ({len(LONG)} Zeichen, vollständig per schedule_list mit id abrufbar)")
    assert len(long_row["prompt"]) < 600
    assert [r["enabled"] for r in rows] == sorted((r["enabled"] for r in rows), reverse=True)  # aktive zuerst
    # Die serialisierte Ausgabe passt unter das globale MCP-Limit (dort würde sonst abgeschnitten).
    payload = json.dumps({"ok": True, "result": rows}, ensure_ascii=False, default=str)
    assert len(payload) < MAX_RESULT_CHARS


async def test_many_schedules_drop_previews_but_keep_every_id() -> None:
    from jarvis.mcp.server import MAX_RESULT_CHARS

    schedules = [_sched(f"Plan {i}", "x" * 1000) for i in range(45)]
    tool, ctx = _list_tool(schedules)
    rows = await tool.handler(ctx, {})
    assert len(rows) == 45 and all("prompt" not in r and r["prompt_zeichen"] == 1000 for r in rows)
    assert len(json.dumps(rows, ensure_ascii=False, default=str)) < MAX_RESULT_CHARS


async def test_short_prompts_stay_complete() -> None:
    tool, ctx = _list_tool([_sched("A", "kurze Anweisung"), _sched("B", None)])
    rows = await tool.handler(ctx, {})
    assert rows[0]["prompt"] == "kurze Anweisung" and "prompt" not in rows[1]


async def test_id_returns_full_prompt_and_chunks_very_long_ones() -> None:
    medium = "Absatz mit Inhalt.\n" * 300  # ~5.700 Zeichen: passt in einem Stück
    a, b = _sched("Apo HR Blogpost Vormittag", medium), _sched("Riesig", LONG)
    tool, ctx = _list_tool([a, b])
    out = await tool.handler(ctx, {"id": str(a.id)})
    assert out["prompt"] == medium and out["prompt_zeichen"] == len(medium) and "next_offset" not in out
    assert out["id"] == str(a.id) and out["name"] == a.name
    # ID-Anfang reicht, wenn eindeutig
    assert (await tool.handler(ctx, {"id": str(b.id)[:8]}))["id"] == str(b.id)
    # sehr lange Anweisung: abschnittsweise, zusammengesetzt exakt der Originaltext
    parts, offset = [], 0
    while offset is not None:
        chunk = await tool.handler(ctx, {"id": str(b.id), "offset": offset})
        parts.append(chunk["prompt"])
        offset = chunk["next_offset"]
    assert "".join(parts) == LONG and len(parts) > 1


async def test_id_and_query_errors_and_filter() -> None:
    a, b = _sched("Apo HR Blogpost", "Blog schreiben"), _sched("Makler-Überwachung", "Lead-Kampagne prüfen")
    tool, ctx = _list_tool([a, b])
    with pytest.raises(ToolUserError, match="nicht gefunden"):
        await tool.handler(ctx, {"id": str(uuid.uuid4())})
    with pytest.raises(ToolUserError, match="offset"):
        await tool.handler(ctx, {"id": str(a.id), "offset": 10_000})
    assert [r["id"] for r in await tool.handler(ctx, {"query": "makler"})] == [str(b.id)]
    assert [r["id"] for r in await tool.handler(ctx, {"query": "LEAD-KAMPAGNE"})] == [str(b.id)]
    assert await tool.handler(ctx, {"query": "gibt es nicht"}) == []
    assert set(tool.parameters["properties"]) == {"id", "query", "offset"}
