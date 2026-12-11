"""System connector: tasks/playbooks, scheduler, notifications, status and time."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from croniter import croniter

from jarvis.agent.persona import TZ
from jarvis.connectors.base import Connector, Health, Manifest
from jarvis.events import bus
from jarvis.jobs.task_status import phase as task_phase
from jarvis.security.audit import audit
from jarvis.security.auth import OWNER_ROLES
from jarvis.tools.executor import ToolUserError
from jarvis.tools.registry import ToolContext, ToolSpec


def _obj(props: dict[str, Any], req: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": req, "additionalProperties": False}


async def _active_coding_jobs() -> list[dict[str, str]]:
    """Queued, running or paused coding jobs (empty if they cannot be read: switching the chat model must not fail)."""
    from sqlalchemy import select

    from jarvis.db import session_scope
    from jarvis.db.models import CodingJob

    try:
        async with session_scope() as s:
            rows = (
                await s.execute(select(CodingJob).where(CodingJob.status.in_(["queued", "running", "paused"])).limit(5))
            ).scalars()
            return [{"job_id": str(j.id), "model": str(j.model), "effort": str(j.effort)} for j in rows]
    except Exception:
        return []


class SystemConnector(Connector):
    manifest = Manifest(
        id="system",
        name="Jarvis System",
        description="Aufgaben (Playbooks), Zeitplanung, Benachrichtigungen und Systemstatus.",
        category="system",
        auth="none",
        default_enabled=True,
    )

    async def health(self) -> Health:
        return Health("ok", "Kernfunktionen aktiv")

    def tools(self) -> list[ToolSpec]:
        st = self.state

        async def now(ctx: ToolContext, a: dict[str, Any]) -> Any:
            n = datetime.now(TZ)
            return {
                "iso": n.isoformat(timespec="seconds"),
                "weekday": n.strftime("%A"),
                "human": n.strftime("%d.%m.%Y %H:%M"),
            }

        async def status(ctx: ToolContext, a: dict[str, Any]) -> Any:
            return await st.system_status(brief=True)

        async def playbooks(ctx: ToolContext, a: dict[str, Any]) -> Any:
            return [
                {"name": p.name, "title": p.title, "description": p.description, "params": p.params_schema}
                for p in st.tasks.playbooks.values()
            ]

        async def start_playbook(ctx: ToolContext, a: dict[str, Any]) -> Any:
            if a["playbook"] not in st.tasks.playbooks:
                raise ToolUserError(f"Unbekanntes Playbook. Verfügbar: {', '.join(st.tasks.playbooks)}")
            task = await st.tasks.create(
                a["playbook"],
                a.get("params") or {},
                ctx.principal,
                session_id=ctx.session_id,
                idempotency_key=ctx.idempotency_key,
            )
            return {
                "task_id": str(task.id),
                "title": task.title,
                "status": task.status,
                "steps": [s.name for s in task.steps],
                "note": "Die Aufgabe läuft im Hintergrund; Fortschritt in der App oder per task_status.",
                "nicht_eingerichtet": [
                    conn.manifest.name
                    for cid, conn in st.connectors.connectors.items()
                    if cid in ("lexware", "google", "telegram", "github") and not conn.active
                ],
                "hinweis": "Schritte mit nicht eingerichteten Connectoren werden übersprungen – sag Sir das ehrlich.",
            }

        async def start_agent(ctx: ToolContext, a: dict[str, Any]) -> Any:
            if not st.settings.agent.tasks.enabled:
                raise ToolUserError("Agent-Aufgaben sind deaktiviert")
            if ctx.session_id is not None and str(ctx.session_id) in st.agent_tasks._sessions:
                raise ToolUserError("Du arbeitest bereits in einer Hintergrundaufgabe – führe die Schritte selbst aus.")
            channel = ctx.principal.channel if ctx.principal.channel in ("desktop", "mobile", "api") else "mobile"
            task = await st.agent_tasks.start(
                a["goal"],
                ctx.principal,
                title=a.get("title", ""),
                channel=channel,
                project_hints=[a["project"]] if a.get("project") else None,
                origin_session=ctx.session_id,
                idempotency_key=ctx.idempotency_key,
            )
            return {
                "task_id": str(task.id),
                "title": task.title,
                "status": task.status,
                "note": "Die Aufgabe läuft dauerhaft im Hintergrund (auch bei geschlossener App), wird gegen Ziel und "
                "Plan geprüft und meldet sich bei Abschluss, Blocker oder nötiger Freigabe. Bestätige Sir kurz.",
            }

        async def task_status(ctx: ToolContext, a: dict[str, Any]) -> Any:
            task = await st.tasks.get_task(_uuid(a["task_id"]))
            if task is None:
                raise ToolUserError("Aufgabe nicht gefunden")
            from jarvis.jobs.agent_task import AgentTaskService

            return {
                "id": str(task.id),
                "title": task.title,
                "status": task.status,
                "phase": task_phase(task.status),
                "agent": AgentTaskService.view(task),
                "error": task.error,
                "question": task.pending_question,
                "steps": [{"name": s.name, "status": s.status, "error": s.error} for s in task.steps],
            }

        async def task_list(ctx: ToolContext, a: dict[str, Any]) -> Any:
            tasks = await st.tasks.list_tasks(a.get("status"), limit=15)
            return [
                {
                    "id": str(t.id),
                    "title": t.title,
                    "status": t.status,
                    "created": t.created_at.isoformat(timespec="minutes"),
                }
                for t in tasks
            ]

        async def task_input(ctx: ToolContext, a: dict[str, Any]) -> Any:
            task = await st.tasks.provide_input(_uuid(a["task_id"]), a["values"], ctx.principal.label)
            return {"status": task.status if task else "unknown"}

        async def task_cancel(ctx: ToolContext, a: dict[str, Any]) -> Any:
            return {"cancelled": await st.tasks.cancel(_uuid(a["task_id"]), ctx.principal.label)}

        async def schedule_create(ctx: ToolContext, a: dict[str, Any]) -> Any:
            if not croniter.is_valid(a["cron"]):
                raise ToolUserError("Ungültiger Cron-Ausdruck (Format: Minute Stunde Tag Monat Wochentag)")
            try:
                sched = await st.scheduler.create(
                    a["name"], a["cron"], {"type": "prompt", "prompt": a["prompt"]}, ctx.principal.label
                )
            except ValueError as e:
                raise ToolUserError(str(e)) from e
            return {"id": str(sched.id), "next_run": sched.next_run_at.isoformat() if sched.next_run_at else None}

        async def schedule_list(ctx: ToolContext, a: dict[str, Any]) -> Any:
            schedules = await st.scheduler.list()
            if a.get("id"):
                return _schedule_detail(_find_schedule(schedules, str(a["id"])), int(a.get("offset") or 0))
            if query := str(a.get("query") or "").strip().lower():
                schedules = [
                    s for s in schedules if query in (s.name or "").lower() or query in (_prompt_of(s) or "").lower()
                ]
            return _schedule_overview(schedules)

        async def schedule_update(ctx: ToolContext, a: dict[str, Any]) -> Any:
            changes = {k: a[k] for k in ("name", "cron", "prompt", "enabled") if a.get(k) is not None}
            if not changes:
                raise ToolUserError("Nichts zu ändern: name, cron, prompt oder enabled angeben")
            try:
                sched = await st.scheduler.update(_uuid(a["id"]), ctx.principal.label, **changes)
            except ValueError as e:
                raise ToolUserError(str(e)) from e
            if sched is None:
                raise ToolUserError("Zeitplan nicht gefunden")
            return {
                "id": str(sched.id),
                "name": sched.name,
                "cron": sched.cron,
                "enabled": sched.enabled,
                "next_run": sched.next_run_at.isoformat() if sched.next_run_at else None,
            }

        async def notify(ctx: ToolContext, a: dict[str, Any]) -> Any:
            delivered = await st.notifier.notify(
                "agent.notify", a["title"], a.get("body", ""), channels=a.get("channels"), level=a.get("level", "info")
            )
            return {"delivered": delivered}

        async def get_model(ctx: ToolContext, a: dict[str, Any]) -> Any:
            return {
                **st.model_router.status(str(ctx.session_id) if ctx.session_id else None),
                "quota": st.usage.status(),
            }

        async def set_model(ctx: ToolContext, a: dict[str, Any]) -> Any:
            if ctx.principal.role not in OWNER_ROLES:
                raise ToolUserError("Das Modell darf nur Sir selbst umschalten.")
            choice = a["model"]
            model = None if choice == "auto" else choice
            scope = a.get("scope", "session")
            try:
                st.model_router.apply(model, scope, str(ctx.session_id) if ctx.session_id else None)
            except ValueError as e:
                raise ToolUserError(str(e)) from e
            await audit(ctx.principal.label, "agent.model", details={"model": model, "scope": scope, "via": "tool"})
            status: dict[str, Any] = st.model_router.status(str(ctx.session_id) if ctx.session_id else None)
            await bus.publish("agent.model", **status)
            where = {
                "turn": "für die nächste Antwort",
                "session": "für dieses Gespräch",
                "default": "ab sofort als Standard",
            }
            result: dict[str, Any] = {
                "ok": True,
                "model": model or "automatisch",
                "gilt": where[scope],
                "hinweis": "Wirkt ab der nächsten Antwort.",
            }
            if jobs := await _active_coding_jobs():
                result["warnung_coding_job"] = (
                    "Geändert wurde nur das CHAT-Modell. Es läuft ein Coding-Job: "
                    + ", ".join(f"{j['job_id'][:8]} ({j['model']}, {j['effort']})" for j in jobs)
                    + ". Wollte Sir Modell oder Effort dieses Jobs ändern, hat das nichts bewirkt: Brich ihn mit "
                    "`coding_cancel_job` ab und starte ihn mit `coding_start_job` neu (model/effort wie von Sir "
                    "genannt) – und stelle das Chat-Modell auf seinen vorigen Wert zurück."
                )
            return result

        async def usage(ctx: ToolContext, a: dict[str, Any]) -> Any:
            return st.usage.status()

        return [
            ToolSpec(
                "agent_get_model",
                "Welches Claude-Modell (Haiku/Sonnet/Opus) gerade benutzt wird, inkl. Kontingent-Stand.",
                _obj({}, []),
                get_model,
                "read",
                "system",
            ),
            ToolSpec(
                "agent_set_model",
                "Schaltet nur das CHAT-Modell (Jarvis' eigenes Modell in diesem Gespräch) um, und nur wenn Sir "
                "ausdrücklich vom Chat, vom Gespräch oder von Jarvis' eigenem Modell spricht (z. B. „nimm im Chat "
                "Opus“, „du sollst Haiku nutzen“, „wieder automatisch“). NIEMALS verwenden, wenn Sir im "
                "Zusammenhang mit einem Coding-Job (laufend, gerade abgeschlossen oder gerade erwähnt) ein Modell "
                "oder einen Effort nennt („mach das auf medium“, „es soll Sonnet sein“): Das betrifft den Job, nicht "
                "den Chat – dann `coding_cancel_job` und `coding_start_job` mit model/effort. "
                "model: haiku (schnell/günstig), sonnet (Standard), opus (stärkste Denkleistung) oder auto. "
                "Bei unklarer Modellangabe (nur „5.5“, andere Version als 5.5, unbekanntes Wort) nicht raten, "
                "erst bei Sir nachfragen; die erkannte Angabe vorher kurz zurückspiegeln "
                "(„Erkannt: Haiku 5.5 (claude-haiku-5-5)“). "
                "scope: turn = nur nächste Antwort, session = dieses Gespräch (Standard), default = dauerhaft.",
                _obj(
                    {
                        "model": {"type": "string", "enum": ["haiku", "sonnet", "opus", "auto"]},
                        "scope": {"type": "string", "enum": ["turn", "session", "default"]},
                    },
                    ["model"],
                ),
                set_model,
                "low",
                "system",
                summarize=lambda a: f"Modell wechseln: {a['model']} ({a.get('scope', 'session')})",
            ),
            ToolSpec(
                "agent_usage",
                "Auslastung des Claude-Kontingents (5-Stunden- und 7-Tage-Fenster) und Nutzung heute.",
                _obj({}, []),
                usage,
                "read",
                "system",
            ),
            ToolSpec(
                "system_time", "Aktuelles Datum und Uhrzeit (Europe/Berlin).", _obj({}, []), now, "read", "system"
            ),
            ToolSpec(
                "system_status",
                "Status aller Jarvis-Komponenten, Connectors und offenen Freigaben.",
                _obj({}, []),
                status,
                "read",
                "system",
            ),
            ToolSpec(
                "task_list_playbooks",
                "Listet verfügbare mehrstufige Abläufe (Playbooks) mit Parametern.",
                _obj({}, []),
                playbooks,
                "read",
                "system",
            ),
            ToolSpec(
                "task_start_playbook",
                "Startet einen mehrstufigen, nachvollziehbaren Ablauf im Hintergrund. Beispiel: "
                "playbook='new_customer_project', params={customer_name, project_type, price_eur, ...} "
                "für 'neuer Kunde + Rechnung + Website-Projekt'.",
                _obj({"playbook": {"type": "string"}, "params": {"type": "object"}}, ["playbook", "params"]),
                start_playbook,
                "low",
                "system",
                summarize=lambda a: f"Ablauf '{a['playbook']}' starten",
            ),
            ToolSpec(
                "task_start_agent",
                "Startet einen mehrstufigen oder längeren Auftrag als dauerhafte Hintergrundaufgabe: ein Agent plant, "
                "führt aus, prüft das Ergebnis gegen das Ziel und macht weiter, bis es erreicht ist (oder ein echter "
                "Blocker vorliegt) – unabhängig davon, ob die App offen ist. goal = der vollständige Auftrag mit allem "
                "Kontext, den Sir genannt hat (der Agent kann nicht nachfragen); project = Projektname, falls bekannt.",
                _obj(
                    {
                        "goal": {"type": "string", "minLength": 3, "maxLength": 20000},
                        "title": {"type": "string", "maxLength": 200},
                        "project": {"type": "string", "maxLength": 120},
                    },
                    ["goal"],
                ),
                start_agent,
                "low",
                "system",
                summarize=lambda a: f"Hintergrundaufgabe starten: {str(a.get('title') or a['goal'])[:80]}",
            ),
            ToolSpec(
                "task_status",
                "Status einer Aufgabe inkl. aller Schritte.",
                _obj({"task_id": {"type": "string"}}, ["task_id"]),
                task_status,
                "read",
                "system",
            ),
            ToolSpec(
                "task_list",
                "Listet aktuelle Aufgaben.",
                _obj({"status": {"type": "string"}}, []),
                task_list,
                "read",
                "system",
            ),
            ToolSpec(
                "task_provide_input",
                "Liefert fehlende Angaben für eine wartende Aufgabe nach.",
                _obj({"task_id": {"type": "string"}, "values": {"type": "object"}}, ["task_id", "values"]),
                task_input,
                "low",
                "system",
            ),
            ToolSpec(
                "task_cancel",
                "Bricht eine Aufgabe ab.",
                _obj({"task_id": {"type": "string"}}, ["task_id"]),
                task_cancel,
                "low",
                "system",
            ),
            ToolSpec(
                "schedule_create",
                "Plant eine wiederkehrende Aufgabe (Cron, Europe/Berlin), die Jarvis "
                "zum Zeitpunkt als Anweisung ausführt.",
                _obj(
                    {"name": {"type": "string"}, "cron": {"type": "string"}, "prompt": {"type": "string"}},
                    ["name", "cron", "prompt"],
                ),
                schedule_create,
                "medium",  # a persistent, self-running prompt: more than a one-off action
                "system",
                summarize=lambda a: f"Zeitplan '{a['name']}' ({a['cron']}) anlegen",
            ),
            ToolSpec(
                "schedule_list",
                "Listet ALLE geplanten Aufgaben mit id, name, cron, enabled und next_run (aktive zuerst). "
                "Lange Anweisungen (prompt) erscheinen in der Liste nur gekürzt. id = vollständige Anweisung "
                "eines einzelnen Zeitplans (sehr lange Anweisungen abschnittsweise: offset = next_offset der "
                "vorigen Antwort); query = nur Zeitpläne, deren Name oder Anweisung den Text enthält.",
                _obj(
                    {
                        "id": {"type": "string", "description": "Zeitplan-ID (oder eindeutiger Anfang davon)"},
                        "query": {"type": "string", "description": "Filter auf Name/Anweisung (ohne Groß/klein)"},
                        "offset": {"type": "integer", "minimum": 0, "description": "Nur mit id: Startzeichen"},
                    },
                    [],
                ),
                schedule_list,
                "read",
                "system",
            ),
            ToolSpec(
                "schedule_update",
                "Ändert eine bestehende geplante Aufgabe anhand ihrer ID: Name, Cron-Ausdruck, Anweisung (prompt) "
                "und/oder aktiv/inaktiv. Nur die angegebenen Felder ändern sich; die ID bleibt. Die Anweisung vorher "
                "mit schedule_list lesen und gezielt erweitern statt blind zu ersetzen.",
                _obj(
                    {
                        "id": {"type": "string"},
                        "name": {"type": "string"},
                        "cron": {"type": "string"},
                        "prompt": {"type": "string"},
                        "enabled": {"type": "boolean"},
                    },
                    ["id"],
                ),
                schedule_update,
                "medium",  # ändert eine persistente, selbstlaufende Anweisung wie schedule_create
                "system",
                summarize=_summarize_schedule_update,
            ),
            ToolSpec(
                "notify_owner",
                "Benachrichtigt Sir (Desktop, Telegram oder Anruf je nach Regel).",
                _obj(
                    {
                        "title": {"type": "string"},
                        "body": {"type": "string"},
                        "level": {"type": "string", "enum": ["info", "warning", "critical"]},
                        "channels": {
                            "type": "array",
                            "items": {"type": "string", "enum": ["desktop", "telegram", "voice"]},
                        },
                    },
                    ["title"],
                ),
                notify,
                "low",
                "system",
            ),
        ]


def _summarize_schedule_update(a: dict[str, Any]) -> str:
    fields = ", ".join(k for k in ("name", "cron", "prompt", "enabled") if a.get(k) is not None)
    return f"Zeitplan {a.get('id', '?')} ändern ({fields or 'nichts'})"


# schedule_list: The MCP server cuts every tool result at 12,000 characters (mcp/server.py). One very long
# prompt must never push the following schedules (and their IDs) out of the overview, so prompts are
# shortened per entry and the list keeps within its own budget; the full prompt comes via id.
SCHEDULE_PREVIEW_CHARS = 400
SCHEDULE_PREVIEW_MIN = 60  # below this, a preview says nothing; then only the length is shown
SCHEDULE_LIST_BUDGET = 9000  # characters for the overview, safely below the MCP limit incl. JSON escaping
SCHEDULE_ROW_CHARS = 220  # rough size of a row without prompt
SCHEDULE_DETAIL_CHUNK = 8000  # prompt characters per id request (JSON escaping makes the payload larger)


def _prompt_of(s: Any) -> str | None:
    action = s.action or {}
    return str(action.get("prompt") or "") if action.get("type") == "prompt" else None


def _schedule_row(s: Any) -> dict[str, Any]:
    return {
        "id": str(s.id),
        "name": s.name,
        "cron": s.cron,
        "enabled": s.enabled,
        "next_run": s.next_run_at.isoformat() if s.next_run_at else None,
    }


def _schedule_overview(schedules: list[Any]) -> list[dict[str, Any]]:
    """All schedules, active first; prompts shortened so that every entry stays visible."""
    ordered = sorted(schedules, key=lambda s: not s.enabled)  # stable: otherwise in creation order
    with_prompt = sum(1 for s in ordered if _prompt_of(s) is not None)
    budget = max(0, SCHEDULE_LIST_BUDGET - SCHEDULE_ROW_CHARS * len(ordered))
    limit = min(SCHEDULE_PREVIEW_CHARS, budget // with_prompt) if with_prompt else 0
    rows = []
    for s in ordered:
        row = _schedule_row(s)
        prompt = _prompt_of(s)
        if prompt is not None:
            if len(prompt) <= limit:
                row["prompt"] = prompt
            elif limit >= SCHEDULE_PREVIEW_MIN:
                row["prompt"] = (
                    prompt[:limit].rstrip()
                    + f"… ({len(prompt)} Zeichen, vollständig per schedule_list mit id abrufbar)"
                )
            else:
                row["prompt_zeichen"] = len(prompt)  # too many schedules for previews: read via id
        rows.append(row)
    return rows


def _find_schedule(schedules: list[Any], wanted: str) -> Any:
    wanted = wanted.strip().lower()
    exact = [s for s in schedules if str(s.id).lower() == wanted]
    if exact:
        return exact[0]
    matches = [s for s in schedules if len(wanted) >= 4 and str(s.id).lower().startswith(wanted)]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise ToolUserError("ID-Anfang ist nicht eindeutig: " + ", ".join(str(s.id) for s in matches))
    raise ToolUserError("Zeitplan nicht gefunden")


def _schedule_detail(s: Any, offset: int) -> dict[str, Any]:
    """One schedule with its full prompt; very long prompts in chunks (offset/next_offset)."""
    row: dict[str, Any] = {**_schedule_row(s), "action_type": (s.action or {}).get("type")}
    prompt = _prompt_of(s)
    if prompt is None:
        return row
    if offset < 0 or (offset and offset >= len(prompt)):
        raise ToolUserError(f"offset außerhalb der Anweisung (Länge {len(prompt)})")
    end = offset + SCHEDULE_DETAIL_CHUNK
    row["prompt"] = prompt[offset:end]
    row["prompt_zeichen"] = len(prompt)
    if offset or end < len(prompt):
        row["offset"] = offset
        row["next_offset"] = end if end < len(prompt) else None
    return row


def _uuid(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as e:
        raise ToolUserError("Ungültige ID") from e
