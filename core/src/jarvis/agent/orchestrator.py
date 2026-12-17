"""Conversation orchestrator.

Entry point for every user utterance regardless of channel (desktop chat, voice, Telegram,
phone). Responsibilities: session lifecycle (incl. idle timeout), memory recall, running the
Hermes agent turn, streaming events to the bus, persisting the transcript and feeding the
memory extractor.

Turns of different conversations run side by side; the turns of ONE conversation run one after
the other (its Claude Code process answers one message at a time). Tool calls reach the MCP
server with the key of the Claude Code process that made them, so each call is attributed to
the conversation that process serves (``run_for_tool_call``). Hermes sends no such key: its
turns stay serialised across all conversations, so its calls can still be attributed.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from jarvis.agent.attachments import AttachmentInfo, build_agent_input, summary_line
from jarvis.agent.claude_agent import ClaudeUnavailable
from jarvis.agent.llm import AgentEvent, HermesError
from jarvis.agent.model_router import (
    CALL_EFFORT,
    CALL_MODEL,
    MODELS,
    describe,
    is_call_channel,
    model_hint,
    parse_command,
    resolve_alias,
)
from jarvis.agent.persona import error_phrase, turn_instructions
from jarvis.agent.timeline import (
    DbTimelineStore,
    SeqAllocator,
    TimelineStore,
    TurnRecorder,
    append_message,
    append_tool_display,
    load_timeline,
)
from jarvis.db import session_scope
from jarvis.db.models import ChatMessage, ChatSession
from jarvis.events import Event, activity, bus, spawn
from jarvis.jobs.agent_task import classify_error
from jarvis.memory.rules import match_projects, render_project_rules
from jarvis.security.audit import audit
from jarvis.security.auth import OWNER_ROLES, Principal
from jarvis.tools.artifacts import artifacts

if TYPE_CHECKING:
    from jarvis.app_state import AppState

logger = logging.getLogger(__name__)
EventCallback = Callable[[AgentEvent], Awaitable[None]]
# logged actions of other components that become steps of the "Gedankenprozess" of the running turn
TURN_WATCH = ("memory.recalled", "approval.requested", "task.created")


@dataclass(slots=True)
class RunContext:
    principal: Principal
    session_id: uuid.UUID
    run_id: str | None = None
    started: datetime = field(default_factory=lambda: datetime.now(UTC))
    cancelled: bool = False


@dataclass(slots=True)
class TurnResult:
    session_id: uuid.UUID
    text: str
    tools: list[dict[str, Any]]
    error: str | None = None
    provider: str = "hermes"
    model: str | None = None
    timings: dict[str, float] = field(default_factory=dict)


class Orchestrator:
    def __init__(self, state: AppState) -> None:
        self.state = state
        self._session_locks: dict[uuid.UUID, asyncio.Lock] = {}  # one turn per conversation at a time
        self._hermes_lock = asyncio.Lock()  # Hermes' tool calls carry no process key: one Hermes turn at a time
        self.active_runs: dict[uuid.UUID, RunContext] = {}  # running turns by conversation
        self._cancel_pending: set[uuid.UUID] = set()
        self._waiting: Counter[uuid.UUID] = Counter()  # sessions whose turn waits for its slot
        self.timeline_store: TimelineStore = DbTimelineStore()
        self.seq = SeqAllocator(self.timeline_store)

    # ------------------------------------------------------------------ sessions
    async def get_or_create_session(
        self, principal: Principal, channel: str, session_id: uuid.UUID | None = None, title: str = ""
    ) -> ChatSession:
        timeout = timedelta(minutes=self.state.settings.session.idle_timeout_minutes)
        async with session_scope() as s:
            if session_id is not None:
                sess = await s.get(ChatSession, session_id)
                if sess is not None and not sess.closed:
                    if sess.actor_id != principal.id and principal.role not in ("owner", "mobile_owner"):
                        raise PermissionError("Sitzung gehört einem anderen Akteur")
                    if datetime.now(UTC) - sess.last_activity_at <= timeout:
                        return sess
                    sess.closed = True  # expired -> start a fresh one
            sess = ChatSession(channel=channel, actor_role=principal.role, actor_id=principal.id, title=title[:200])
            s.add(sess)
            await s.flush()
        await bus.publish("session.created", session_id=str(sess.id), channel=channel)
        return sess

    async def history(self, session_id: uuid.UUID, limit: int = 100) -> list[dict[str, Any]]:
        async with session_scope() as s:
            rows = (
                (
                    await s.execute(
                        select(ChatMessage)
                        .where(ChatMessage.session_id == session_id)
                        .order_by(ChatMessage.created_at.desc())
                        .limit(limit)
                    )
                )
                .scalars()
                .all()
            )
        return [
            {
                "id": str(m.id),
                "role": m.role,
                "content": m.content,
                "meta": m.meta,
                "created_at": m.created_at.isoformat(),
            }
            for m in reversed(rows)
        ]

    async def record_assistant(self, session_id: uuid.UUID, text: str, meta: dict[str, Any] | None = None) -> None:
        """Add a message Jarvis said outside a turn (e.g. the opening of a call) to the conversation context."""
        item = await append_message(
            self.timeline_store, self.seq, str(session_id), "assistant", text, publish=bus.publish
        )
        await self._store(session_id, "assistant", text, {**(meta or {}), "turn_id": item["turn_id"]})

    # ------------------------------------------------------------------ timeline
    async def timeline(
        self, session_id: uuid.UUID, *, turns: int | None = 80, before_seq: int | None = None
    ) -> dict[str, Any]:
        """Chronological items of a conversation (sorted by ``seq``), newest ``turns`` exchanges."""
        events, has_more = await self.timeline_store.list(str(session_id), turns=turns, before_seq=before_seq)
        messages: list[ChatMessage] = []
        if not has_more:  # all recorded turns are loaded: prepend what was stored before the timeline existed
            async with session_scope() as s:
                messages = list(
                    (
                        await s.execute(
                            select(ChatMessage)
                            .where(ChatMessage.session_id == session_id)
                            .order_by(ChatMessage.created_at)
                        )
                    )
                    .scalars()
                    .all()
                )
        return {"events": load_timeline(str(session_id), events, messages), "has_more": has_more}

    async def set_check(self, session_id: uuid.UUID, item_id: str, index: int, checked: bool) -> bool:
        """Toggle a task-list item (``- [ ]``) of a message; the state lives in the message itself."""
        if _is_uuid(item_id):  # a message stored before the timeline existed
            async with session_scope() as s:
                msg = await s.get(ChatMessage, uuid.UUID(item_id))
                if msg is None or msg.session_id != session_id:
                    return False
                meta = dict(msg.meta or {})
                meta["checks"] = {**(meta.get("checks") or {}), str(index): checked}
                msg.meta = meta
        else:
            item = await self.timeline_store.get(item_id)
            if item is None or item["session_id"] != str(session_id) or item["kind"] != "message":
                return False
            data = {**item["data"], "checks": {**(item["data"].get("checks") or {}), str(index): checked}}
            await self.timeline_store.upsert({**item, "data": data})
        await bus.publish("chat.check", session_id=str(session_id), event_id=item_id, index=index, checked=checked)
        return True

    async def on_approval_decided(self, ev: Event) -> None:
        """An action that ran after Sir's approval: what it shows (e.g. a generated image) belongs into the
        conversation that asked for it – the turn that requested it has long finished."""
        d = ev.data
        sid = d.get("session_id")
        result = d.get("result")
        if d.get("status") != "executed" or not isinstance(sid, str) or not isinstance(result, dict):
            return
        if result.get("status") != "ok":  # "duplicate": already shown when it ran the first time
            return
        display = artifacts.display_for(result)
        if display is None:
            return
        await append_tool_display(
            self.timeline_store, self.seq, sid, str(d.get("tool") or "werkzeug"), display, publish=bus.publish
        )

    async def record_turn(
        self, session_id: uuid.UUID, text: str, reply: str, meta: dict[str, Any] | None = None
    ) -> None:
        """Keep a turn that was answered without the agent (a fixed reply) in the transcript, both sides."""
        await self._store(session_id, "user", text, meta)
        await self._store(session_id, "assistant", reply, meta)

    async def _store(
        self, session_id: uuid.UUID, role: str, content: str, meta: dict[str, Any] | None = None
    ) -> uuid.UUID:
        async with session_scope() as s:
            msg = ChatMessage(session_id=session_id, role=role, content=content, meta=meta or {})
            s.add(msg)
            sess = await s.get(ChatSession, session_id)
            if sess is not None:
                sess.last_activity_at = datetime.now(UTC)
                sess.summarized_at = None  # new activity → the episode is summarised again later
                if not sess.title and role == "user":
                    sess.title = content[:80]
            await s.flush()
            return msg.id

    # ------------------------------------------------------------------ main entry
    async def handle(
        self,
        principal: Principal,
        channel: str,
        text: str,
        *,
        session_id: uuid.UUID | None = None,
        on_event: EventCallback | None = None,
        images: list[str] | None = None,
        call_context: str = "",
        attachments: list[AttachmentInfo] | None = None,
        project_hints: list[str] | None = None,
        internal: bool = False,
    ) -> TurnResult:
        """``project_hints``: task/job context (project path, title, parameters) – selects the project rules of the
        run. ``internal``: a turn the system wrote (agent-task prompts): no model-switch parsing, no auto-routing
        to a background task, no memory extraction from the prompt text."""
        sess = await self.get_or_create_session(principal, channel, session_id)
        with activity(session_id=str(sess.id)):
            return await self._handle_turn(
                sess,
                principal,
                channel,
                text,
                on_event,
                images,
                call_context,
                attachments or [],
                project_hints,
                internal,
            )

    async def _handle_turn(
        self,
        sess: ChatSession,
        principal: Principal,
        channel: str,
        text: str,
        on_event: EventCallback | None,
        images: list[str] | None,
        call_context: str = "",
        attachments: list[AttachmentInfo] | None = None,
        project_hints: list[str] | None = None,
        internal: bool = False,
    ) -> TurnResult:
        t0 = time.perf_counter()
        timings: dict[str, float] = {}
        attachments = attachments or []
        shown = [a.public() for a in attachments]
        # transcript, title, memory and model choice need words even when Sir only sent files
        said = text if text.strip() or not attachments else summary_line(attachments)
        turn = TurnRecorder(
            self.timeline_store, self.seq, str(sess.id), publish=bus.publish, plan_steps=self._plan_steps
        )
        for pattern in TURN_WATCH:
            bus.subscribe(pattern, turn.on_bus_event)
        try:
            # Memory recall runs while the user message is stored and the model is chosen (critical path for voice).
            recall = asyncio.create_task(self._recall(said, principal, channel))
            meta: dict[str, Any] = {"channel": channel, "turn_id": turn.turn_id}
            if shown:
                meta["attachments"] = shown
            user_msg_id = await self._store(sess.id, "user", said, meta)
            user_item = await turn.start(text, channel, attachments=shown)
            await bus.publish(
                "chat.user",
                session_id=str(sess.id),
                text=text,
                channel=channel,
                event_id=user_item.id if user_item else None,
                turn_id=turn.turn_id,
            )
            model, model_reason, confirmation, agent_text = await self._model_for_turn(
                sess, principal, channel, said, internal=internal
            )
            if confirmation is None and not internal and not images:
                confirmation = await self._background_confirmation(
                    sess, principal, channel, said, bool(attachments), project_hints
                )
            if attachments and agent_text == said and not text.strip():
                agent_text = ""  # only files: the agent gets them without the summary line as "text"
            agent_input = await build_agent_input(agent_text, attachments)
            if agent_input.suspicious:  # a document tries to give orders: side effects need approval from now on
                await self.state.executor.taint(sess.id, "chat_attachment")
                sess.tainted = True
            memory_context = await recall
            timings["recall_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            persona = self.state.personality
            instructions = turn_instructions(
                channel,
                memory_context=memory_context,
                tainted=sess.tainted,
                call_context="\n\n".join(
                    p for p in (call_context, model_hint(agent_text, spoken=is_call_channel(channel))) if p
                ),
                confirm_example=getattr(persona, "confirm_example", None) or "Sehr wohl, Sir. Ich kümmere mich darum.",
                project_rules=self._project_rules(project_hints, said, persona),
            )
            t_agent = time.perf_counter()

            async def emit(ev: AgentEvent) -> None:
                if ev.type == "delta" and "first_token_ms" not in timings:
                    timings["first_token_ms"] = round((time.perf_counter() - t_agent) * 1000, 1)
                ref = await turn.on_agent_event(ev)
                await bus.publish(
                    f"chat.{ev.type}", session_id=str(sess.id), text=ev.text, data=_safe_event_data(ev.data), **ref
                )
                if on_event:
                    await on_event(ev)

            if confirmation is not None:
                await emit(AgentEvent("delta", text=confirmation))
                result = TurnResult(sess.id, confirmation, [], provider="system")
            elif self.state.kill_switch.engaged:
                reply = "Der Not-Aus ist aktiv, Sir. Ich führe derzeit keine Aktionen aus."
                await emit(AgentEvent("delta", text=reply))
                result = TurnResult(sess.id, reply, [], provider="system")
            elif self.state.agent is not None and self.state.agent.available():
                await bus.publish("chat.model", session_id=str(sess.id), model=model, reason=model_reason)
                await turn.set_model(model, _model_label(model), model_reason)
                result = await self._run_claude(
                    sess,
                    principal,
                    agent_input.text,
                    instructions,
                    emit,
                    model,
                    images=agent_input.images,
                    effort=CALL_EFFORT if is_call_channel(channel) else None,
                )
                result.model = model
            elif self.state.hermes is not None and await self._hermes_ready():
                hermes_text = agent_input.text if attachments else text
                hermes_images = [*(images or []), *agent_input.data_urls] or None
                result = await self._run_hermes(sess, principal, hermes_text, instructions, emit, hermes_images)
            else:
                result = await self._run_fallback(sess, text, instructions, emit)

            timings["agent_ms"] = round((time.perf_counter() - t_agent) * 1000, 1)
            result.timings = timings
            if not internal and result.error:
                note = await self._continue_in_background(sess, principal, channel, said, result, project_hints)
                if note:
                    await emit(AgentEvent("delta", text="\n\n" + note))
                    result.text = f"{result.text}\n\n{note}".strip()
            await turn.finish(error=result.error, model_label=_model_label(result.model) if result.model else None)
        finally:
            for pattern in TURN_WATCH:
                bus.unsubscribe(pattern, turn.on_bus_event)
            if not turn.finished:  # an exception escaped: close the turn honestly instead of leaving it "running"
                await turn.finish(error="Unerwarteter Abbruch der Antwort")
        await self._store(
            sess.id,
            "assistant",
            result.text,
            {
                "tools": result.tools,
                "provider": result.provider,
                "error": result.error,
                "model": result.model,
                "timings": timings,
                "turn_id": turn.turn_id,
            },
        )
        await bus.publish(
            "chat.done",
            session_id=str(sess.id),
            text=result.text,
            error=result.error,
            provider=result.provider,
            model=result.model,
            timings=timings,
            turn_id=turn.turn_id,
        )
        if (
            result.text
            and not result.error
            and not internal
            and principal.role in OWNER_ROLES
            and not await self._is_tainted(sess.id)
        ):
            # a session that read untrusted content (web/mail) must not write "facts" into the long-term memory
            spawn(self._queue_extraction(sess.id, channel, said, result.text, user_msg_id), name="memory-extract")
        return result

    async def _background_confirmation(
        self,
        sess: ChatSession,
        principal: Principal,
        channel: str,
        text: str,
        has_files: bool,
        project_hints: list[str] | None,
    ) -> str | None:
        """A multi-step request from the phone becomes a persistent task at once (no model turn that dies with a
        timeout, restart or closed app). Returns the confirmation to show, or None for a normal turn."""
        svc = getattr(self.state, "agent_tasks", None)
        if (
            svc is None
            or principal.role not in OWNER_ROLES
            or not svc.should_background(channel, text, has_files=has_files)
        ):
            return None
        try:
            task = await svc.start(
                text, principal, channel=channel, project_hints=project_hints, origin_session=sess.id
            )
        except Exception:
            logger.warning("Hintergrundaufgabe konnte nicht gestartet werden – normaler Lauf", exc_info=True)
            return None
        return (
            f"Verstanden, Sir. Das ist ein mehrstufiger Auftrag – ich bearbeite ihn dauerhaft im Hintergrund "
            f"(Aufgabe „{task.title}“). Die App kann geschlossen werden; ich melde mich bei Abschluss, bei einem "
            "Blocker oder wenn ich eine Freigabe brauche."
        )

    async def _continue_in_background(
        self,
        sess: ChatSession,
        principal: Principal,
        channel: str,
        text: str,
        result: TurnResult,
        project_hints: list[str] | None,
    ) -> str | None:
        """A chat turn that died (timeout, crash, restart) after real work is not lost: it goes on as a task."""
        svc = getattr(self.state, "agent_tasks", None)
        cfg = getattr(getattr(getattr(self.state, "settings", None), "agent", None), "tasks", None)
        if svc is None or cfg is None or not cfg.enabled or not cfg.resume_failed_turns or is_call_channel(channel):
            return None
        if principal.role not in OWNER_ROLES or classify_error(result.error) != "transient":
            return None
        done = [t["name"] for t in result.tools if t.get("event") == "tool_completed"]
        if len(done) < 3:
            return None
        goal = (
            f"{text}\n\n[Hinweis: Ein erster Versuch brach nach {len(done)} Werkzeugaufrufen ab ({result.error}). "
            f"Bereits ausgeführt: {', '.join(dict.fromkeys(done))}. Prüfe zuerst den Stand und wiederhole keine "
            "Aktion mit Außenwirkung, die schon gelaufen ist.]"
        )
        try:
            task = await svc.start(
                goal, principal, channel=channel, project_hints=project_hints, origin_session=sess.id
            )
        except Exception:
            logger.warning("Fortsetzung als Hintergrundaufgabe fehlgeschlagen", exc_info=True)
            return None
        return f"Ich mache im Hintergrund weiter (Aufgabe „{task.title}“) und melde mich, sobald es erledigt ist."

    def _project_rules(self, hints: list[str] | None, text: str, persona: Any) -> str:
        """Project rules for this run (deterministic, from the vault): by task/job hints and by name in the message."""
        memory = getattr(self.state, "memory", None)
        if memory is None:
            return ""
        try:
            names = tuple(n for n in (getattr(persona, "name", ""), getattr(persona, "id", "")) if n)
            matched = match_projects(memory.rules.effective(), list(hints or []), [text], ignore=names)
            return render_project_rules(matched)
        except Exception:
            logger.warning("Projektregeln konnten nicht geladen werden", exc_info=True)
            return ""

    async def _plan_steps(self, task_id: str) -> list[str]:
        task = await self.state.tasks.get_task(uuid.UUID(task_id))
        return [s.name for s in task.steps] if task is not None else []

    async def _is_tainted(self, session_id: uuid.UUID) -> bool:
        async with session_scope() as s:
            row = await s.get(ChatSession, session_id)
            return bool(row is not None and row.tainted)

    async def _queue_extraction(
        self, session_id: uuid.UUID, channel: str, text: str, reply: str, user_msg_id: uuid.UUID
    ) -> None:
        recent = await self.history(session_id, limit=8)
        self.state.memory.enqueue_extraction(
            text,
            reply,
            {"session_id": str(session_id), "channel": channel},
            context=[{"role": m["role"], "content": m["content"]} for m in recent[:-2]],
            message_id=str(user_msg_id),
        )

    async def _recall(self, text: str, principal: Principal, channel: str = "desktop") -> str:
        """Hybrid memory lookup before the agent runs. Spoken turns get a tight budget (first audio matters)."""
        budget = 250.0 if channel in ("voice", "phone") else None
        try:
            return await self.state.memory.context_for(
                text, include_sensitive=principal.role == "owner", budget_ms=budget
            )
        except Exception:
            logger.warning("Memory recall failed", exc_info=True)
            return ""

    async def _run_hermes(
        self,
        sess: ChatSession,
        principal: Principal,
        text: str,
        instructions: str,
        emit: EventCallback,
        images: list[str] | None,
    ) -> TurnResult:
        hermes = self.state.hermes
        assert hermes is not None
        tools: list[dict[str, Any]] = []
        chunks: list[str] = []
        final_text = ""
        async with self._turn_slot(sess.id, exclusive=self._hermes_lock):
            if sess.id in self._cancel_pending:  # interrupted while waiting for its turn
                self._cancel_pending.discard(sess.id)
                return TurnResult(sess.id, "Abgebrochen, Sir.", tools, error="cancelled")
            ctx = RunContext(principal=principal, session_id=sess.id)
            self.active_runs[sess.id] = ctx
            try:
                hermes_sid = await self._hermes_session(sess, hermes)
                async for ev in hermes.chat_stream(hermes_sid, text, instructions=instructions, images=images):
                    if ev.type == "run_started":
                        ctx.run_id = str(ev.data.get("run_id") or ev.data.get("id") or "") or None
                        continue
                    if ev.type == "delta":
                        chunks.append(ev.text)
                    elif ev.type == "assistant_completed":
                        final_text = ev.text or final_text
                    elif ev.type in ("tool_started", "tool_completed", "tool_failed"):
                        tools.append(
                            {
                                "event": ev.type,
                                "name": ev.data.get("name") or ev.data.get("tool"),
                                "ts": datetime.now(UTC).isoformat(),
                            }
                        )
                    elif ev.type == "failed":
                        return TurnResult(sess.id, self._error_reply(ev.text), tools, error=ev.text or "run failed")
                    elif ev.type == "cancelled":
                        text_out = ("".join(chunks) or final_text).strip() or "Abgebrochen, Sir."
                        return TurnResult(sess.id, text_out, tools, error="cancelled")
                    await emit(ev)
            except (HermesError, OSError, TimeoutError) as e:
                logger.exception("Hermes run failed")
                reply = self._error_reply(str(e))
                await emit(AgentEvent("delta", text=reply))
                return TurnResult(sess.id, reply, tools, error=str(e)[:500])
            finally:
                self._end_run(ctx)
        return TurnResult(sess.id, (final_text or "".join(chunks)).strip(), tools)

    async def _hermes_session(self, sess: ChatSession, hermes: Any) -> str:
        if sess.hermes_session_id:
            return sess.hermes_session_id
        hsid: str = await hermes.create_session(f"jarvis:{sess.channel}:{sess.id}")
        async with session_scope() as s:
            row = await s.get(ChatSession, sess.id)
            if row is not None:
                row.hermes_session_id = hsid
        sess.hermes_session_id = hsid
        return hsid

    async def _hermes_ready(self, wait_s: float = 60.0) -> bool:
        """Healthy now, or wait while the supervised gateway is (re)starting."""
        hermes = self.state.hermes
        assert hermes is not None
        if await hermes.health():
            return True
        if not self.state.hermes_supervisor.is_running():
            return False
        deadline = asyncio.get_running_loop().time() + wait_s
        while asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(1.5)
            if await hermes.health():
                return True
        return False

    async def _model_for_turn(
        self, sess: ChatSession, principal: Principal, channel: str, text: str, internal: bool = False
    ) -> tuple[str, str, str | None, str]:
        """Apply model-switch commands; returns (model, reason, confirmation-or-None, text for the agent).
        System-written turns (``internal``) never contain commands – a goal that mentions "Opus" is not a switch."""
        router = self.state.model_router
        if internal:
            model, reason = router.choose(text, channel, str(sess.id))
            return model, reason, None, text
        cmd = parse_command(text)
        turn_model: str | None = None
        if is_call_channel(channel):
            # calls always run on CALL_MODEL / CALL_EFFORT: a spoken switch changes neither them nor the chat model
            if cmd is not None and not cmd.remainder:
                alias = resolve_alias(CALL_MODEL) or "haiku"
                # the model name sits in parentheses: the call style filter drops it (and the empty parentheses)
                # from what is spoken, the chat transcript keeps it
                said = f"Bei Anrufen bleibt das Modell fest eingestellt, Sir ({MODELS[alias]['label']})."
                return (alias, "Anruf: festes Modell", said, text)
            call_text = cmd.remainder if cmd else text
            model, reason = router.choose(call_text, channel, str(sess.id))
            return model, reason, None, call_text
        if cmd is not None and cmd.clarify:  # unclear model statement: ask, switch nothing, don't guess
            return ("sonnet", "Modellangabe unklar", cmd.clarify, text)
        if cmd is not None:
            if cmd.scope == "turn":
                turn_model = cmd.model
            elif principal.role in OWNER_ROLES:
                router.set(cmd.model, cmd.scope, str(sess.id))
                await audit(principal.label, "agent.model", details={"model": cmd.model, "scope": cmd.scope})
                status: dict[str, Any] = router.status(str(sess.id))
                await bus.publish("agent.model", **status)
            else:  # never confirm a switch that did not happen
                return (
                    "sonnet",
                    "Befehl abgelehnt",
                    "Das Modell darf ich auf diesem Kanal nicht umschalten, Sir.",
                    text,
                )
            if not cmd.remainder:
                label = MODELS[cmd.model]["label"] if cmd.model else "automatische Modellwahl"
                where = {
                    "default": "ab sofort als Standard",
                    "session": "für dieses Gespräch",
                    "turn": "für die nächste Antwort",
                }[cmd.scope]
                if cmd.scope == "turn" and cmd.model:
                    router.next_turn[str(sess.id)] = cmd.model  # a bare "only once" means: the next answer
                seen = f"Erkannt: {describe(cmd.model)}" if cmd.model else f"Erkannt: {label}"
                return (cmd.model or "sonnet", "Befehl", f"Sehr wohl, Sir – {seen}, {where}.", text)
            text = cmd.remainder
        model, reason = router.choose(text, channel, str(sess.id), turn_model)
        return model, reason, None, text

    async def _run_claude(
        self,
        sess: ChatSession,
        principal: Principal,
        text: str,
        instructions: str,
        emit: EventCallback,
        model: str | None = None,
        images: list[dict[str, Any]] | None = None,
        effort: str | None = None,
    ) -> TurnResult:
        agent = self.state.agent
        assert agent is not None
        extra: dict[str, Any] = {"images": images} if images else {}  # image content blocks of attachments
        if effort:  # fixed effort of this turn (calls); otherwise the chat effort of the router applies
            extra["effort"] = effort
        tools: list[dict[str, Any]] = []
        chunks: list[str] = []
        final_text = ""
        if sess.channel in ("voice", "phone") and self._session_busy(sess.id):
            # the previous answer of this conversation is still running: say so instead of leaving Sir in silence
            busy = "Einen Moment, Sir, ich bin noch mit einer anderen Aufgabe beschäftigt. "
            await emit(AgentEvent("delta", text=busy))
        async with self._turn_slot(sess.id):
            if sess.id in self._cancel_pending:  # interrupted while waiting for its turn
                self._cancel_pending.discard(sess.id)
                return TurnResult(sess.id, "Abgebrochen, Sir.", tools, error="cancelled", provider="claude_code")
            ctx = RunContext(principal=principal, session_id=sess.id)
            self.active_runs[sess.id] = ctx
            stream = agent.chat_stream(sess.id, sess.hermes_session_id, text, instructions, model, **extra)
            try:
                async with contextlib.aclosing(stream):  # closed right away: the process is free for the next turn
                    async for ev in stream:
                        if ev.type == "run_started":
                            ctx.run_id = str(ev.data.get("run_id") or "") or None
                            await self._remember_agent_session(sess, ctx.run_id)
                            continue
                        if ev.type == "delta":
                            chunks.append(ev.text)
                        elif ev.type == "assistant_completed":
                            final_text = ev.text or final_text
                            continue
                        elif ev.type in ("tool_started", "tool_completed", "tool_failed"):
                            tools.append(
                                {"event": ev.type, "name": ev.data.get("name"), "ts": datetime.now(UTC).isoformat()}
                            )
                        elif ev.type == "retry":  # Claude Code died on its own; the agent tries once more
                            logger.warning("Claude Code turn retried: %s", ev.text)
                            chunks.clear()
                            final_text = ""
                        elif ev.type == "cancelled" or (ev.type == "failed" and ctx.cancelled):
                            ctx.cancelled = True  # stopped by Sir / a barge-in – not an error
                            break
                        elif ev.type == "failed":
                            reply = self._error_reply(ev.text)
                            await emit(AgentEvent("delta", text=reply))
                            return TurnResult(sess.id, reply, tools, error=ev.text, provider="claude_code")
                        elif ev.type == "completed":
                            await self._remember_agent_session(sess, ev.data.get("session_id"))
                            break
                        await emit(ev)
            except (ClaudeUnavailable, OSError) as e:
                if ctx.cancelled:
                    logger.info("Claude Code run ended after an interrupt: %s", e)
                else:
                    logger.exception("Claude Code run failed")
                    reply = self._error_reply(str(e))
                    await emit(AgentEvent("delta", text=reply))
                    return TurnResult(sess.id, reply, tools, error=str(e)[:500], provider="claude_code")
            finally:
                self._end_run(ctx)
        if ctx.cancelled:
            return TurnResult(
                sess.id,
                ("".join(chunks)).strip() or "Abgebrochen, Sir.",
                tools,
                error="cancelled",
                provider="claude_code",
            )
        return TurnResult(sess.id, (final_text or "".join(chunks)).strip(), tools, provider="claude_code")

    async def _remember_agent_session(self, sess: ChatSession, agent_session_id: str | None) -> None:
        if not agent_session_id or sess.hermes_session_id == agent_session_id:
            return
        sess.hermes_session_id = agent_session_id  # column stores the agent provider's session id
        async with session_scope() as s:
            row = await s.get(ChatSession, sess.id)
            if row is not None:
                row.hermes_session_id = agent_session_id

    async def _run_fallback(self, sess: ChatSession, text: str, instructions: str, emit: EventCallback) -> TurnResult:
        """No agent available: answer honestly and deterministically — never pretend to have acted."""
        reason = (self.state.agent.last_error if self.state.agent is not None else None) or "nicht erreichbar"
        reply = (
            f"Mein Sprachmodell (Claude Code) ist gerade nicht verfügbar, Sir ({reason[:160]}). "
            "Ich kann deshalb im Moment weder antworten noch Aktionen ausführen – es wurde nichts angelegt, gesendet "
            "oder gestartet."
        )
        await emit(AgentEvent("delta", text=reply))
        return TurnResult(sess.id, reply, [], error="agent_unavailable", provider="system")

    def _error_reply(self, detail: str) -> str:
        base = error_phrase(self.state.personality)
        return f"{base} ({detail[:240]})" if detail else base

    @contextlib.asynccontextmanager
    async def _turn_slot(self, session_id: uuid.UUID, exclusive: asyncio.Lock | None = None) -> AsyncIterator[None]:
        """The slot of one turn: the lock of its conversation (a second message waits for the running answer of
        the same conversation; other conversations are not held up). ``exclusive``: an additional lock shared by
        all conversations (Hermes). While waiting the session counts as queued (for a targeted interrupt)."""
        self._waiting[session_id] += 1  # before any await: a lock with a waiter is never dropped (_release_slot)
        own = self._session_locks.setdefault(session_id, asyncio.Lock())
        wanted = [own, *([exclusive] if exclusive is not None else [])]
        held: list[asyncio.Lock] = []
        try:
            for lock in wanted:
                await lock.acquire()
                held.append(lock)
        finally:
            got_slot = len(held) == len(wanted)
            self._waiting[session_id] -= 1
            if self._waiting[session_id] <= 0:
                del self._waiting[session_id]
                if not got_slot:  # the queued turn was itself cancelled: its stop request must not outlive it
                    self._cancel_pending.discard(session_id)
            if not got_slot:
                self._release_slot(session_id, held)
        try:
            yield
        finally:
            self._release_slot(session_id, held)

    def _release_slot(self, session_id: uuid.UUID, held: list[asyncio.Lock]) -> None:
        for lock in reversed(held):
            lock.release()
        own = self._session_locks.get(session_id)
        if own is not None and not own.locked() and session_id not in self._waiting:
            del self._session_locks[session_id]  # nobody runs or waits in this conversation: no lock kept around

    def _session_busy(self, session_id: uuid.UUID) -> bool:
        """A turn of this conversation runs (or holds its slot) right now."""
        lock = self._session_locks.get(session_id)
        return lock is not None and lock.locked()

    def _end_run(self, ctx: RunContext) -> None:
        if self.active_runs.get(ctx.session_id) is ctx:
            del self.active_runs[ctx.session_id]

    def run_for_tool_call(self, agent_key: str | None) -> RunContext | None:
        """The turn an MCP tool call belongs to. Claude Code sends the key of its process (see ``ClaudeCodeAgent``),
        and the agent knows which conversation that process serves – so calls of turns running side by side never
        mix. A call without key (Hermes, whose turns run one at a time) belongs to the only running turn; with
        several running it cannot be attributed and gets no conversation (None → system role)."""
        if agent_key:
            lookup = getattr(self.state.agent, "session_for_key", None)
            sid = lookup(agent_key) if lookup is not None else None
            return self.active_runs.get(sid) if sid is not None else None
        if len(self.active_runs) == 1:
            return next(iter(self.active_runs.values()))
        return None

    async def interrupt(self, session_id: uuid.UUID | None = None) -> bool:
        """Stop a running agent turn. With ``session_id`` only that conversation's turn is stopped (the Stopp of
        one chat or a voice barge-in must never cancel what another conversation is doing); a turn of that
        session that is still waiting for its slot is skipped when it gets there. Nothing is remembered when no
        turn of that session runs or waits: a late barge-in (answer already finished, only speech playing) must
        not cancel the follow-up question that Sir is just asking. Without ``session_id`` (kill switch, clients
        that do not name their conversation) every running turn is stopped."""
        if session_id is None:
            stopped = [await self._stop_run(run) for run in list(self.active_runs.values())]
            return any(stopped)
        run = self.active_runs.get(session_id)
        if run is None:
            if session_id in self._waiting:
                self._cancel_pending.add(session_id)
            return False
        return await self._stop_run(run)

    async def _stop_run(self, run: RunContext) -> bool:
        run.cancelled = True
        if self.state.agent is not None:
            await self.state.agent.interrupt(run.session_id)
        elif run.run_id and self.state.hermes is not None:
            try:
                await self.state.hermes.stop_run(run.run_id)
            except Exception:
                logger.warning("Hermes stop failed", exc_info=True)
        await bus.publish("chat.interrupted", session_id=str(run.session_id))
        return True


def _model_label(model: str) -> str:
    return str(MODELS.get(model, {}).get("label") or model)


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _safe_event_data(data: dict[str, Any]) -> dict[str, Any]:
    keep = ("name", "tool", "tool_use_id", "status", "error", "duration_ms", "run_id", "preview", "args")
    out = {k: data[k] for k in keep if k in data}
    if "args" in out:
        out["args"] = str(out["args"])[:300]
    return out
