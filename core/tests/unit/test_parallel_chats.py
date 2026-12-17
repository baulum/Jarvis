"""Mehrere Desktop-Chats gleichzeitig: Anfrage in Chat A, danach Anfrage in Chat B. B läuft sofort los (wartet
nicht auf A), und alles, was der Desktop über den Bus bekommt – Nachricht, „Denkt nach“ (Turn läuft), Text,
Werkzeugstatus, Abschluss – trägt die Sitzung, in der gefragt wurde. Ein Stopp in einem Chat hält nur diesen an.

Ganzer Turn über ``Orchestrator._handle_turn`` ohne Datenbank: Timeline im Speicher, Transkript abgeschaltet."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest

from jarvis.agent.llm import AgentEvent
from jarvis.agent.orchestrator import Orchestrator, TurnResult
from jarvis.agent.timeline import MemoryTimelineStore, SeqAllocator
from jarvis.events import Event, bus
from jarvis.security.auth import Principal

OWNER = Principal(id="desk", role="owner", channel="device", device_id=uuid.uuid4())


class GatedAgent:
    """Claude stream per conversation that holds after its first text until the test opens that conversation's
    gate – so a turn can be kept running while another conversation asks."""

    last_error = None

    def __init__(self) -> None:
        self.gates: dict[uuid.UUID, asyncio.Event] = {}
        self.started: dict[uuid.UUID, asyncio.Event] = {}
        self.stopped: set[uuid.UUID] = set()
        self.interrupted: list[uuid.UUID] = []

    def available(self) -> bool:
        return True

    def gate(self, sid: uuid.UUID) -> asyncio.Event:
        return self.gates.setdefault(sid, asyncio.Event())

    def started_evt(self, sid: uuid.UUID) -> asyncio.Event:
        return self.started.setdefault(sid, asyncio.Event())

    async def interrupt(self, sid: uuid.UUID) -> None:
        self.interrupted.append(sid)
        self.stopped.add(sid)
        self.gate(sid).set()

    async def chat_stream(
        self, sid: uuid.UUID, resume: Any, text: str, context: str, model: Any, **kw: Any
    ) -> AsyncIterator[AgentEvent]:
        yield AgentEvent("run_started", data={"run_id": f"claude-{sid}"})
        yield AgentEvent("delta", f"Zu „{text}“: ")
        yield AgentEvent("tool_started", data={"name": "web_search", "tool_use_id": f"t-{sid}", "input": {"q": text}})
        self.started_evt(sid).set()
        await self.gate(sid).wait()
        if sid in self.stopped:
            yield AgentEvent("cancelled")
            return
        yield AgentEvent("tool_completed", data={"name": "web_search", "tool_use_id": f"t-{sid}", "result": "{}"})
        yield AgentEvent("delta", f"Antwort auf {text}")
        yield AgentEvent("completed", data={})


def _orch(agent: GatedAgent) -> Orchestrator:
    async def context_for(*a: Any, **k: Any) -> str:
        return ""

    state = SimpleNamespace(
        settings=SimpleNamespace(session=SimpleNamespace(idle_timeout_minutes=30)),
        agent=agent,
        hermes=None,
        kill_switch=SimpleNamespace(engaged=False),
        model_router=SimpleNamespace(choose=lambda *a: ("sonnet", "Standard")),
        personality=SimpleNamespace(error_phrases=["Das hat leider nicht funktioniert, Sir."]),
        memory=SimpleNamespace(context_for=context_for, enqueue_extraction=lambda *a, **k: None),
        tasks=SimpleNamespace(get_task=context_for),
    )
    orch = Orchestrator(state)  # type: ignore[arg-type]
    store = MemoryTimelineStore()
    orch.timeline_store = store
    orch.seq = SeqAllocator(store)

    async def store_msg(*a: Any, **k: Any) -> uuid.UUID:  # transcript (Postgres) is not part of this test
        return uuid.uuid4()

    async def remember(sess: Any, agent_session_id: str | None) -> None:
        sess.hermes_session_id = agent_session_id

    async def tainted(_sid: uuid.UUID) -> bool:
        return True  # no memory extraction

    orch._store = store_msg  # type: ignore[method-assign]
    orch._remember_agent_session = remember  # type: ignore[method-assign]
    orch._is_tainted = tainted  # type: ignore[method-assign]
    return orch


def _sess() -> Any:
    return SimpleNamespace(id=uuid.uuid4(), channel="desktop", hermes_session_id=None, tainted=False)


def _turn(orch: Orchestrator, sess: Any, text: str) -> asyncio.Task[TurnResult]:
    return asyncio.create_task(orch._handle_turn(sess, OWNER, "desktop", text, None, None))


@pytest.fixture
def events() -> Any:
    q = bus.open_queue(maxsize=10_000)  # what the desktop websocket receives
    seen: list[Event] = []

    def drain() -> list[Event]:
        while not q.empty():
            seen.append(q.get_nowait())
        return seen

    yield drain
    bus.close_queue(q)


def _chat(evts: list[Event], sid: uuid.UUID) -> list[Event]:
    return [e for e in evts if e.type.startswith("chat.") and e.data.get("session_id") == str(sid)]


def _texts(evts: list[Event]) -> str:
    """Everything a chat shows from its events: messages, deltas, tool inputs, final text."""
    out = []
    for e in evts:
        d = e.data
        out.append(str(d.get("text") or ""))
        item = d.get("event") or {}
        out.append(str(item.get("data") or ""))
    return " ".join(out)


def _turn_status(evts: list[Event], sid: uuid.UUID) -> str | None:
    status = None
    for e in _chat(evts, sid):
        item = e.data.get("event") or {}
        if e.type == "chat.event" and item.get("kind") == "turn":
            status = item["data"].get("status")
    return status


async def test_chat_b_answers_while_chat_a_still_runs_and_nothing_crosses_over(events: Any) -> None:
    agent = GatedAgent()
    orch = _orch(agent)
    a, b = _sess(), _sess()

    task_a = _turn(orch, a, "Frage A")
    await asyncio.wait_for(agent.started_evt(a.id).wait(), 5)  # A runs (tool in flight, answer not finished)

    agent.gate(b.id).set()  # B's answer can finish right away
    res_b = await asyncio.wait_for(_turn(orch, b, "Frage B"), 5)  # did not wait for A
    assert not task_a.done()
    assert res_b.session_id == b.id and res_b.error is None
    assert res_b.text == "Zu „Frage B“: Antwort auf Frage B"

    evts = events()
    # B is done, A is still "Denkt nach" – each in its own chat
    assert _turn_status(evts, b.id) == "done"
    assert _turn_status(evts, a.id) == "running"
    assert any(e.type == "chat.done" for e in _chat(evts, b.id))
    assert not any(e.type == "chat.done" for e in _chat(evts, a.id))

    agent.gate(a.id).set()
    res_a = await asyncio.wait_for(task_a, 5)
    assert res_a.session_id == a.id and res_a.text == "Zu „Frage A“: Antwort auf Frage A"

    evts = events()
    shown_a, shown_b = _texts(_chat(evts, a.id)), _texts(_chat(evts, b.id))
    assert "Frage A" in shown_a and "Antwort auf Frage A" in shown_a
    assert "Frage B" in shown_b and "Antwort auf Frage B" in shown_b
    assert "Frage B" not in shown_a and "Frage A" not in shown_b  # no message, status or answer in the wrong chat
    chat_events = [e for e in evts if e.type.startswith("chat.")]
    assert all(e.data.get("session_id") in (str(a.id), str(b.id)) for e in chat_events)  # every one has its chat
    done = {e.data["session_id"]: e.data["text"] for e in chat_events if e.type == "chat.done"}
    assert done == {str(a.id): res_a.text, str(b.id): res_b.text}
    assert _turn_status(evts, a.id) == "done"

    # the stored timelines (what a reload of each chat shows) stay apart as well
    for sess, mine, other in ((a, "Frage A", "Frage B"), (b, "Frage B", "Frage A")):
        items = (await orch.timeline_store.list(str(sess.id), turns=10, before_seq=None))[0]
        stored = " ".join(str(i["data"]) for i in items)
        assert mine in stored and other not in stored
        assert all(i["session_id"] == str(sess.id) for i in items)
    assert not orch.active_runs and not orch._session_locks and not orch._waiting


async def test_stopp_in_chat_b_does_not_touch_chat_a(events: Any) -> None:
    agent = GatedAgent()
    orch = _orch(agent)
    a, b = _sess(), _sess()
    task_a = _turn(orch, a, "Frage A")
    task_b = _turn(orch, b, "Frage B")
    await asyncio.wait_for(asyncio.gather(agent.started_evt(a.id).wait(), agent.started_evt(b.id).wait()), 5)

    assert await orch.interrupt(b.id) is True
    res_b = await asyncio.wait_for(task_b, 5)
    assert res_b.error == "cancelled" and agent.interrupted == [b.id]
    assert not task_a.done() and a.id in orch.active_runs

    agent.gate(a.id).set()
    res_a = await asyncio.wait_for(task_a, 5)
    assert res_a.error is None and res_a.text.endswith("Antwort auf Frage A")
    interrupted = [e.data["session_id"] for e in events() if e.type == "chat.interrupted"]
    assert interrupted == [str(b.id)]


async def test_a_second_message_in_the_same_chat_still_waits_for_the_first(events: Any) -> None:
    """One conversation, one Claude Code process: its turns stay in order."""
    agent = GatedAgent()
    orch = _orch(agent)
    a = _sess()
    first = _turn(orch, a, "Erste Frage")
    await asyncio.wait_for(agent.started_evt(a.id).wait(), 5)
    second = _turn(orch, a, "Zweite Frage")
    for _ in range(100):
        if a.id in orch._waiting:
            break
        await asyncio.sleep(0.01)
    assert a.id in orch._waiting and not second.done()
    agent.gate(a.id).set()  # the gate stays open: the second turn runs through after the first
    r1, r2 = await asyncio.wait_for(asyncio.gather(first, second), 5)
    assert r1.text.endswith("Antwort auf Erste Frage") and r2.text.endswith("Antwort auf Zweite Frage")
    order = [e.data["text"] for e in events() if e.type == "chat.done"]
    assert order == [r1.text, r2.text]


def test_tool_calls_without_process_key_are_never_guessed() -> None:
    orch = _orch(GatedAgent())
    assert orch.run_for_tool_call(None) is None
    from jarvis.agent.orchestrator import RunContext

    one = RunContext(principal=OWNER, session_id=uuid.uuid4())
    orch.active_runs[one.session_id] = one
    assert orch.run_for_tool_call(None) is one  # Hermes: its turns run one at a time
    two = RunContext(principal=OWNER, session_id=uuid.uuid4())
    orch.active_runs[two.session_id] = two
    assert orch.run_for_tool_call(None) is None  # two running: the system role instead of a guess
    assert orch.run_for_tool_call("key-of-a-process-jarvis-does-not-know") is None


def test_mcp_reads_the_process_key_from_the_request() -> None:
    from jarvis.mcp.server import _proc_key

    assert _proc_key(SimpleNamespace(request=SimpleNamespace(headers={"X-Jarvis-Agent-Proc": "abc"}))) == "abc"
    assert _proc_key(SimpleNamespace(request=SimpleNamespace(headers={}))) is None
    assert _proc_key(SimpleNamespace(request=None)) is None
    assert _proc_key(object()) is None
