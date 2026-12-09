// Agent monitor building blocks: live view of one coding job, controls (pause / resume / cancel / message)
// shared by jobs and tasks, and the chronological log also used for tool calls in conversations.
// Pause and cancel always ask first. Every state has its own ring shape and a label, never only a colour.
import {
  ArrowDown,
  ChevronDown,
  ChevronRight,
  CircleX,
  Loader2,
  MessageSquare,
  Pause,
  Pin,
  PinOff,
  Play,
  RotateCw,
  SendHorizontal,
  Square,
} from "lucide-react";
import { useId, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { useAction, useQuery } from "../hooks/useQuery";
import { useNow } from "../hooks/useNow";
import { answerText, detectQuestion, type AgentQuestion, type QuestionOption } from "../lib/agentQuestion";
import { formatClock, formatDuration, formatTokens, formatUsd, type Tone } from "../lib/format";
import {
  ENTRY_STATUS,
  NO_FILTER,
  filterEntries,
  groupEntries,
  groupSummary,
  itemSpan,
  entrySpan,
  jobEntries,
  jobPhase,
  parallelMarks,
  statusCounts,
  toolOptions,
  type EntryGroup,
  type EntryStatus,
  type MonitorEntry,
  type MonitorFilter,
  type ParallelMark,
  type StatusFilter,
  type TimelineItem,
} from "../lib/monitor";
import type { JobMonitor, MonitorStep } from "../lib/types";
import { api, useApp } from "../store/app";
import { ConfirmDialog } from "./ConfirmDialog";
import { Markdown } from "./Markdown";
import { StatusRing } from "./StatusRing";
import { Button, CodeBlock, ErrorState, RiskBadge, Skeleton, Tabs, Toggle } from "./ui";

// ------------------------------------------------------------------ controls

export interface ControlState {
  canPause: boolean;
  canResume: boolean;
  canCancel: boolean;
  canMessage: boolean;
}

/** Pause / resume / cancel as pills. Pause and cancel ask first. */
export function ControlButtons({
  subject,
  state,
  onPause,
  onResume,
  onCancel,
}: {
  /** what is being controlled, for the dialogs ("Job", "Aufgabe") */
  subject: string;
  state: Pick<ControlState, "canPause" | "canResume" | "canCancel">;
  onPause: () => Promise<unknown>;
  onResume: () => Promise<unknown>;
  onCancel: () => Promise<unknown>;
}) {
  const [confirm, setConfirm] = useState<"pause" | "cancel" | null>(null);
  const act = useAction();
  const run = (kind: "pause" | "cancel") =>
    act
      .run(kind, kind === "pause" ? onPause : onCancel, kind === "pause" ? `${subject} pausiert` : `${subject} abgebrochen`)
      .finally(() => setConfirm(null));

  if (!state.canPause && !state.canResume && !state.canCancel) return null;
  return (
    <div className="flex shrink-0 items-center gap-1.5">
      {state.canPause && (
        <Button size="sm" icon={<Pause className="size-3.5" aria-hidden />} onClick={() => setConfirm("pause")}>
          Pausieren
        </Button>
      )}
      {state.canResume && (
        <Button
          size="sm"
          variant="primary"
          icon={<Play className="size-3.5" aria-hidden />}
          busy={act.busy === "resume"}
          onClick={() => void act.run("resume", onResume, `${subject} läuft weiter`)}
        >
          Fortsetzen
        </Button>
      )}
      {state.canCancel && (
        <Button size="sm" variant="danger" icon={<Square className="size-3" aria-hidden />} onClick={() => setConfirm("cancel")}>
          Abbrechen
        </Button>
      )}
      <ConfirmDialog
        open={confirm === "pause"}
        title={`${subject} pausieren?`}
        confirmLabel="Pausieren"
        busy={act.busy === "pause"}
        onCancel={() => setConfirm(null)}
        onConfirm={() => void run("pause")}
      >
        {subject === "Job"
          ? "Der Agent hält genau an dieser Stelle an und macht mit „Fortsetzen“ dort weiter."
          : "Der laufende Schritt wird noch beendet. Danach hält die Aufgabe an und läuft mit „Fortsetzen“ weiter."}
      </ConfirmDialog>
      <ConfirmDialog
        open={confirm === "cancel"}
        title={`${subject} abbrechen?`}
        tone="danger"
        confirmLabel="Abbrechen"
        busy={act.busy === "cancel"}
        onCancel={() => setConfirm(null)}
        onConfirm={() => void run("cancel")}
      >
        Die Arbeit wird beendet und lässt sich nicht fortsetzen. Bereits geschriebene Dateien bleiben im Worktree erhalten.
      </ConfirmDialog>
    </div>
  );
}

/** Message to the running agent: one rounded field with a send button, "Sofort zustellen" as a switch. */
export function MessageComposer({
  subject,
  pending = 0,
  onMessage,
  inputRef,
}: {
  subject: string;
  pending?: number;
  onMessage: (text: string, immediate: boolean) => Promise<unknown>;
  inputRef?: RefObject<HTMLTextAreaElement | null>;
}) {
  const [text, setText] = useState("");
  const [immediate, setImmediate] = useState(false);
  const act = useAction();
  const id = useId();
  const ownRef = useRef<HTMLTextAreaElement>(null);
  const ref = inputRef ?? ownRef;

  async function send() {
    const t = text.trim();
    if (!t) return;
    const ok = await act.run(
      "message",
      async () => {
        await onMessage(t, immediate);
        return true;
      },
      immediate ? "Nachricht gesendet, der Schritt wird unterbrochen" : "Nachricht vorgemerkt",
    );
    if (ok) {
      setText("");
      if (ref.current) ref.current.style.height = "";
    }
  }

  const label = subject === "Job" ? "Nachricht an den Agenten" : "Nachricht an den laufenden Agenten";
  return (
    <form
      className="flex flex-col gap-1.5"
      onSubmit={(e) => {
        e.preventDefault();
        void send();
      }}
    >
      <div className="flex items-end gap-2 rounded-[1.25rem] border border-seam-hi bg-field py-1.5 pr-1.5 pl-3.5 transition-[border-color] duration-150 focus-within:border-[#6b6b6b]">
        <textarea
          ref={ref}
          value={text}
          rows={1}
          onChange={(e) => {
            setText(e.target.value);
            const el = e.target;
            el.style.height = "auto";
            el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              void send();
            }
          }}
          placeholder={`${label} …`}
          aria-label={label}
          className="min-h-8 flex-1 resize-none bg-transparent py-1.5 text-[0.875rem] leading-5 text-ink outline-none placeholder:text-ink-faint focus-visible:outline-none"
        />
        <button
          type="submit"
          aria-label="Nachricht senden"
          title="Senden (Enter)"
          disabled={!text.trim() || act.busy === "message"}
          className="inline-flex size-8 shrink-0 items-center justify-center rounded-full bg-arc text-void transition-[background-color,transform,opacity] duration-150 hover:bg-white active:scale-[0.97] disabled:opacity-30"
        >
          {act.busy === "message" ? <Loader2 className="size-4 spin-slow" aria-hidden /> : <SendHorizontal className="size-4" aria-hidden />}
        </button>
      </div>
      <div className="flex min-w-0 items-center gap-2 px-1 text-2xs">
        <Toggle id={`${id}-now`} describedBy={`${id}-hint`} checked={immediate} onChange={setImmediate} label="Sofort zustellen" />
        <label htmlFor={`${id}-now`} className="shrink-0 text-ink-dim">
          Sofort zustellen
        </label>
        <span id={`${id}-hint`} className="min-w-0 truncate text-ink-faint">
          {immediate ? "unterbricht den aktuellen Schritt" : "sonst nach dem aktuellen Lauf"}
        </span>
        {pending > 0 && <span className="ml-auto shrink-0 text-ember">{pending === 1 ? "1 Nachricht wartet" : `${pending} Nachrichten warten`}</span>}
      </div>
    </form>
  );
}

/** Buttons plus message field, for tasks (jobs place both separately in their panel). */
export function AgentControls({
  subject,
  state,
  pending = 0,
  onPause,
  onResume,
  onCancel,
  onMessage,
}: {
  subject: string;
  state: ControlState;
  pending?: number;
  onPause: () => Promise<unknown>;
  onResume: () => Promise<unknown>;
  onCancel: () => Promise<unknown>;
  onMessage: (text: string, immediate: boolean) => Promise<unknown>;
}) {
  return (
    <div className="flex flex-col gap-2">
      <ControlButtons subject={subject} state={state} onPause={onPause} onResume={onResume} onCancel={onCancel} />
      {state.canMessage && <MessageComposer subject={subject} pending={pending} onMessage={onMessage} />}
    </div>
  );
}

// ------------------------------------------------------------------ status

const TONE_TEXT: Record<Tone, string> = {
  ok: "text-ok",
  info: "text-run",
  warn: "text-ember",
  bad: "text-alarm",
  idle: "text-ink-faint",
};

/** State as the app's status ring: shape and colour both carry it; the label is the accessible name. */
export function StatusIcon({ status, size = 14, still = false }: { status: EntryStatus; size?: number; still?: boolean }) {
  return <StatusRing status={status} size={size} still={still} />;
}

/** Ring plus label, for places where the state is the main information (task list). */
export function StatusBadge({ status, label }: { status: EntryStatus; label?: string }) {
  return (
    <span className={`inline-flex shrink-0 items-center gap-1.5 text-[0.8125rem] ${TONE_TEXT[ENTRY_STATUS[status].tone]}`}>
      <StatusRing status={status} size={14} decorative still />
      {label ?? ENTRY_STATUS[status].label}
    </span>
  );
}

// ------------------------------------------------------------------ log rows

/** Time | parallel bracket | state | tool + summary | duration | chevron. Same columns in every row. */
const ROW_GRID = "grid grid-cols-[4.25rem_0.5rem_0.875rem_minmax(0,1fr)_auto_0.75rem] items-center gap-x-2";
/** left edge of the text column, for the opened details */
const DETAIL_INSET = "pl-[calc(1rem+4.25rem+0.5rem+0.875rem+1.5rem)]";

/** tools whose result is file content or terminal output: shown as code, never as Markdown */
const CODE_TOOLS = new Set(["Read", "Bash", "Grep", "Glob", "Edit", "Write", "MultiEdit", "NotebookEdit", "LS"]);

function liveDuration(e: { status: EntryStatus; at: string | null; durationS: number | null }, now: number): string {
  if (e.durationS != null) return formatDuration(e.durationS);
  if (e.status === "running" && e.at) return formatDuration(Math.max(0, (now - Date.parse(e.at)) / 1000));
  return "";
}

/** The start time, shown only when it differs from the row above (bursts of parallel calls share one). */
function TimeCell({ at, shown }: { at: string | null; shown: boolean }) {
  const clock = formatClock(at);
  return (
    <span className="type-data text-ink-faint">
      {shown ? clock : <span className="sr-only">{clock}</span>}
    </span>
  );
}

/** Vertical bracket that joins calls which ran at the same time. */
function ParallelBracket({ mark }: { mark: ParallelMark }) {
  if (mark === "none") return <span aria-hidden />;
  const top = mark === "start" ? "top-1/2" : "top-0";
  const bottom = mark === "end" ? "bottom-1/2" : "bottom-0";
  return (
    <span className="relative -my-1.5 self-stretch" title="Lief parallel zu den verbundenen Aufrufen">
      <span aria-hidden className={`absolute left-1/2 w-px -translate-x-1/2 bg-ink-faint/70 ${top} ${bottom}`} />
      {(mark === "start" || mark === "end") && (
        <span aria-hidden className="absolute top-1/2 left-1/2 h-px w-1 -translate-y-1/2 bg-ink-faint/70" />
      )}
      {mark === "start" && <span className="sr-only">parallel:</span>}
    </span>
  );
}

function RowIcon({ entry, still }: { entry: MonitorEntry; still: boolean }) {
  if (entry.kind === "message") {
    return <MessageSquare role="img" aria-label="Nachricht" className="size-3.5 shrink-0 text-ink-faint" />;
  }
  return <StatusIcon status={entry.status} still={still} />;
}

function looksLikeMarkdown(s: string): boolean {
  return /\*\*[^*\n]+\*\*|^#{1,6}\s|\|\s*:?-{3,}|^\s*[-*]\s+\S|^\s*\d+\.\s+\S/m.test(s);
}

function ResultBody({ entry }: { entry: MonitorEntry }) {
  const value = entry.result ?? "";
  if (entry.status === "error") return <CodeBlock value={value} className="max-h-56 border-alarm/30!" />;
  if (entry.kind === "tool" && CODE_TOOLS.has(entry.tool)) return <CodeBlock value={value} className="max-h-56" />;
  if (entry.kind === "approval" || looksLikeMarkdown(value) || !/[{}<>;=]/.test(value)) {
    return (
      <div className="selectable max-h-72 overflow-auto rounded-xl border border-seam bg-hull px-3.5 py-2.5">
        <Markdown text={value} compact />
      </div>
    );
  }
  return <CodeBlock value={value} className="max-h-56" />;
}

function EntryDetails({ id, entry, action }: { id: string; entry: MonitorEntry; action?: ReactNode }) {
  const extra: ReactNode[] = [];
  if (entry.scope) extra.push(<span key="s">Von {entry.scope}</span>);
  if (entry.risk) extra.push(<span key="r" className="inline-flex items-center gap-1.5">Risiko <RiskBadge risk={entry.risk} /></span>);
  return (
    <div id={id} className={`disclose flex flex-col gap-2.5 pt-1 pr-4 pb-3 ${DETAIL_INSET}`}>
      {extra.length > 0 && <p className="flex flex-wrap items-center gap-x-4 gap-y-1 text-2xs text-ink-faint">{extra}</p>}
      {entry.kind === "message" ? (
        <div className="selectable">
          <Markdown text={entry.summary} compact />
        </div>
      ) : (
        <>
          {entry.params && (
            <div>
              <p className="mb-1 text-2xs text-ink-faint">Eingabe</p>
              <CodeBlock value={entry.params} className="max-h-48" />
            </div>
          )}
          {entry.result && (
            <div>
              <p className="mb-1 text-2xs text-ink-faint">
                {entry.status === "error" ? "Fehlermeldung" : entry.kind === "approval" ? "Begründung" : "Ergebnis (gekürzt)"}
              </p>
              <ResultBody entry={entry} />
            </div>
          )}
          {!entry.params && !entry.result && (
            <p className="text-2xs text-ink-faint">{entry.status === "running" ? "Läuft noch, das Ergebnis folgt." : "Keine weiteren Details."}</p>
          )}
        </>
      )}
      {action && <div>{action}</div>}
    </div>
  );
}

/** "/a/b/src/views/AgentsView.tsx" → file name first, folder dimmed behind it (the end of a path matters most). */
function splitPath(s: string): { name: string; dir: string } | null {
  const t = s.trim();
  if (/\s/.test(t) || !/^(?:~|\.{0,2})?\/[^/]/.test(t) || t.endsWith("/")) return null;
  const at = t.lastIndexOf("/");
  return { name: t.slice(at + 1), dir: t.slice(0, at) };
}

/** Inline Markdown markers are noise in a one-line summary: **x** and `x` read as x. */
function plainInline(s: string): string {
  return s.replace(/\*\*(.+?)\*\*/g, "$1").replace(/__(.+?)__/g, "$1").replace(/`([^`]+)`/g, "$1");
}

function RowSummary({ text, mono, error }: { text: string; mono: boolean; error: boolean }) {
  const tone = error ? "text-alarm" : "text-ink-dim";
  const path = mono ? splitPath(text) : null;
  if (path) {
    return (
      <span className="flex min-w-0 items-baseline gap-1.5" title={text}>
        <span className={`type-code shrink-0 text-[0.75rem] ${tone}`}>{path.name}</span>
        <span className="type-code min-w-0 truncate text-[0.75rem] text-ink-faint">{path.dir}</span>
      </span>
    );
  }
  return (
    <span className={`min-w-0 truncate ${mono ? "type-code text-[0.75rem]" : "text-[0.8125rem]"} ${tone}`} title={text.length > 80 ? text : undefined}>
      {mono ? text : plainInline(text)}
    </span>
  );
}

const ROW_TINT: Partial<Record<EntryStatus, string>> = {
  error: "bg-alarm-deep/25",
  waiting: "bg-ember-deep/30",
};

function EntryRow({
  entry,
  now,
  action,
  showTime,
  mark,
}: {
  entry: MonitorEntry;
  now: number;
  action?: (e: MonitorEntry) => ReactNode;
  showTime: boolean;
  mark: ParallelMark;
}) {
  const [open, setOpen] = useState(false);
  // a row that mounts finished shows its ring without the pop; a live change from running to done pops
  const [mountedAs] = useState(entry.status);
  const detailsId = useId();
  const mono = entry.kind === "tool" && !!entry.params && entry.summary === entry.params;
  return (
    <li className={ROW_TINT[entry.status] ?? ""}>
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        aria-controls={open ? detailsId : undefined}
        className={`${ROW_GRID} w-full px-4 py-1.5 text-left transition-colors duration-100 hover:bg-plate-hi/60 focus-visible:-outline-offset-2`}
      >
        <TimeCell at={entry.at} shown={showTime} />
        <ParallelBracket mark={mark} />
        <RowIcon entry={entry} still={entry.status === mountedAs} />
        <span className="flex min-w-0 items-baseline gap-2">
          <span className={`shrink-0 text-[0.8125rem] font-medium ${entry.kind === "message" ? "text-ink-dim" : "text-ink"}`}>{entry.tool}</span>
          {entry.risk && entry.risk !== "read" && (
            <span className="shrink-0 self-center">
              <RiskBadge risk={entry.risk} />
            </span>
          )}
          {entry.summary && <RowSummary text={entry.summary} mono={mono} error={entry.status === "error"} />}
        </span>
        <span className="type-data text-right text-ink-faint">{liveDuration(entry, now)}</span>
        <ChevronRight aria-hidden className={`size-3 text-ink-faint transition-transform duration-150 ${open ? "rotate-90" : ""}`} />
      </button>
      {open && <EntryDetails id={detailsId} entry={entry} action={action?.(entry)} />}
    </li>
  );
}

/** Rows with time shown once per second and parallel brackets, computed over one list level. */
function rowLayout(items: TimelineItem[], prevClock = ""): { showTime: boolean; mark: ParallelMark }[] {
  const marks = parallelMarks(items.map(itemSpan));
  let last = prevClock;
  return items.map((it, i) => {
    const clock = formatClock(it.type === "entry" ? it.entry.at : it.group.at);
    const showTime = clock !== last;
    last = clock;
    return { showTime, mark: marks[i] ?? "none" };
  });
}

function GroupRow({
  group,
  now,
  action,
  showTime,
  mark,
}: {
  group: EntryGroup;
  now: number;
  action?: (e: MonitorEntry) => ReactNode;
  showTime: boolean;
  mark: ParallelMark;
}) {
  // open by default while something in it needs attention; a click overrides that
  const [userOpen, setUserOpen] = useState<boolean | null>(null);
  const [mountedAs] = useState(group.status);
  const auto = group.status === "error" || group.status === "waiting" || group.status === "running";
  const open = userOpen ?? auto;
  const listId = useId();
  const inner: TimelineItem[] = group.entries.map((entry) => ({ type: "entry", entry }));
  const layout = rowLayout(inner, formatClock(group.at));
  const innerMarks = parallelMarks(group.entries.map(entrySpan));
  const running = group.entries.some((e) => e.status === "running");
  const errors = group.entries.some((e) => e.status === "error");
  return (
    <li>
      <button
        type="button"
        onClick={() => setUserOpen(!open)}
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        className={`${ROW_GRID} w-full px-4 py-1.5 text-left transition-colors duration-100 hover:bg-plate-hi/60 focus-visible:-outline-offset-2`}
      >
        <TimeCell at={group.at} shown={showTime} />
        <ParallelBracket mark={mark} />
        <StatusIcon status={group.status} still={group.status === mountedAs} />
        <span className="flex min-w-0 items-baseline gap-2">
          <span className="shrink-0 text-[0.8125rem] font-medium text-ink">{group.tool}</span>
          <span className="type-data shrink-0 text-ink-faint">× {group.entries.length}</span>
          <span className={`min-w-0 truncate text-[0.8125rem] ${errors ? "text-alarm" : running ? "text-run" : "text-ink-dim"}`}>
            {groupSummary(group)}
          </span>
        </span>
        <span className="type-data text-right text-ink-faint">{group.durationS != null ? formatDuration(group.durationS) : ""}</span>
        <ChevronRight aria-hidden className={`size-3 text-ink-faint transition-transform duration-150 ${open ? "rotate-90" : ""}`} />
      </button>
      {open && (
        <ul id={listId} className="disclose divide-y divide-seam/50 bg-hull/50" aria-label={`${group.tool}, ${group.entries.length} Aufrufe`}>
          {group.entries.map((e, i) => (
            <EntryRow key={e.id} entry={e} now={now} action={action} showTime={layout[i]?.showTime ?? true} mark={innerMarks[i] ?? "none"} />
          ))}
        </ul>
      )}
    </li>
  );
}

// ------------------------------------------------------------------ timeline

/**
 * Chronological log (oldest at the top, newest at the bottom) with status/tool filter in one line, grouping
 * of repeated calls and auto-scroll to the newest entry. Scrolling up or "Mitlaufen" off holds the position.
 */
export function MonitorTimeline({
  entries,
  live,
  empty,
  note,
  action,
  maxHeight = "max-h-[28rem]",
}: {
  entries: MonitorEntry[];
  /** something is still running: durations of running entries count up */
  live: boolean;
  empty: ReactNode;
  /** small hint in the toolbar (e.g. "letzte 200 von 340") */
  note?: string;
  /** extra content in the details of an entry (e.g. a link to the approvals) */
  action?: (e: MonitorEntry) => ReactNode;
  maxHeight?: string;
}) {
  const [filter, setFilter] = useState<MonitorFilter>(NO_FILTER);
  const [follow, setFollow] = useState(true);
  const [atBottom, setAtBottom] = useState(true);
  const bottomRef = useRef(true);
  const scrollRef = useRef<HTMLDivElement>(null);
  const now = useNow(live);

  const tools = toolOptions(entries);
  const tool = filter.tool && tools.some((t) => t.tool === filter.tool) ? filter.tool : null;
  const counts = statusCounts(entries, tool);
  const visible = filterEntries(entries, { status: filter.status, tool });
  const filtered = filter.status !== "all" || tool != null;
  // grouping only in the full view: a filtered list is short and every hit should be visible
  const items: TimelineItem[] = filtered ? visible.map((entry) => ({ type: "entry", entry })) : groupEntries(visible);
  const layout = rowLayout(items);
  const last = visible[visible.length - 1];
  const signal = `${visible.length}:${last?.id ?? ""}:${last?.status ?? ""}:${filter.status}:${tool ?? ""}`;

  useLayoutEffect(() => {
    const el = scrollRef.current;
    if (el && follow && bottomRef.current) el.scrollTop = el.scrollHeight;
  }, [signal, follow]);

  const onScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    const bottom = el.scrollHeight - el.scrollTop - el.clientHeight < 32;
    bottomRef.current = bottom;
    setAtBottom(bottom);
  };
  const toNewest = () => {
    bottomRef.current = true;
    setAtBottom(true);
    setFollow(true);
    const el = scrollRef.current;
    const smooth = !window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: smooth ? "smooth" : "auto" });
  };

  return (
    <div className="flex min-w-0 flex-col">
      {entries.length > 0 && (
        <div className="flex min-w-0 flex-nowrap items-center gap-2 border-b border-seam px-4 py-2">
          <Tabs<StatusFilter>
            value={filter.status}
            onChange={(status) => setFilter({ ...filter, status })}
            items={[
              { id: "all", label: "Alle" },
              { id: "active", label: "Aktiv", count: counts.active || undefined },
              { id: "error", label: "Fehler", count: counts.error || undefined },
            ]}
          />
          {tools.length > 1 && (
            <select
              aria-label="Nach Werkzeug filtern"
              className="field h-8 w-auto max-w-[11rem] min-w-[7.5rem] shrink py-0 pr-7 text-[0.8125rem]"
              value={tool ?? ""}
              onChange={(e) => setFilter({ ...filter, tool: e.target.value || null })}
            >
              <option value="">Alle Werkzeuge</option>
              {tools.map((t) => (
                <option key={t.tool} value={t.tool}>
                  {t.tool}
                </option>
              ))}
            </select>
          )}
          {note && <span className="min-w-0 truncate text-2xs text-ink-faint" title={note}>{note}</span>}
          <Button
            size="sm"
            variant="ghost"
            className="ml-auto"
            aria-pressed={follow}
            title={follow ? "Springt zum neuesten Eintrag. Klicken zum Anhalten." : "Auto-Scroll angehalten. Klicken zum Mitlaufen."}
            icon={follow ? <Pin className="size-3.5" aria-hidden /> : <PinOff className="size-3.5" aria-hidden />}
            onClick={() => (follow ? setFollow(false) : toNewest())}
          >
            {follow ? "Mitlaufen" : "Angehalten"}
          </Button>
        </div>
      )}
      <div className="relative">
        <div ref={scrollRef} onScroll={onScroll} className={`${maxHeight} overflow-y-auto overscroll-contain`}>
          {entries.length === 0 ? (
            <div className="px-4 py-5 text-[0.8125rem] text-ink-faint">{empty}</div>
          ) : visible.length === 0 ? (
            <div className="flex flex-col items-start gap-2 px-4 py-5 text-[0.8125rem] text-ink-faint">
              <p>{filter.status === "error" ? "Keine Fehler in diesem Protokoll." : "Keine Einträge für diesen Filter."}</p>
              <Button size="sm" variant="ghost" onClick={() => setFilter(NO_FILTER)}>
                Filter zurücksetzen
              </Button>
            </div>
          ) : (
            <ul className="divide-y divide-seam/60 py-1" aria-label="Protokoll">
              {items.map((it, i) =>
                it.type === "group" ? (
                  <GroupRow key={it.group.id} group={it.group} now={now} action={action} showTime={layout[i]?.showTime ?? true} mark={layout[i]?.mark ?? "none"} />
                ) : (
                  <EntryRow key={it.entry.id} entry={it.entry} now={now} action={action} showTime={layout[i]?.showTime ?? true} mark={layout[i]?.mark ?? "none"} />
                ),
              )}
            </ul>
          )}
        </div>
        {!atBottom && visible.length > 0 && (
          <Button size="sm" variant="outline" className="absolute right-4 bottom-3 bg-plate shadow-[0_8px_24px_-8px_rgba(0,0,0,0.6)]" icon={<ArrowDown className="size-3.5" aria-hidden />} onClick={toNewest}>
            Zum neuesten
          </Button>
        )}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ job monitor

function MonitorSkeleton() {
  return (
    <div className="flex flex-col gap-4 px-5 py-4" aria-busy="true" aria-label="Job lädt">
      <div className="flex items-center gap-3">
        <div className="size-[18px] animate-pulse rounded-full bg-plate-hi" />
        <div className="h-4 w-48 animate-pulse rounded-full bg-plate-hi" />
      </div>
      <Skeleton rows={5} />
    </div>
  );
}

/** Live monitor of one coding job: title and controls, open question, current state, message field, log. */
export function JobMonitorPanel({ jobId, title, branch }: { jobId: string; title: string; branch: string | null }) {
  const q = useQuery(() => api.codingMonitor(jobId), `monitor-${jobId}`, { topics: ["coding"], pollMs: 5000 });
  const m = q.data;
  const active = m ? m.status === "running" : false;
  const now = useNow(active);
  const composerRef = useRef<HTMLTextAreaElement>(null);
  const [answered, setAnswered] = useState<string | null>(null);
  const question = m?.can_message ? detectQuestion(m.last_text) : null;

  const header = (
    <header className="flex flex-wrap items-start gap-x-3 gap-y-2 border-b border-seam px-5 py-3">
      <div className="min-w-[min(100%,18rem)] flex-1">
        <h2 className="type-title line-clamp-3 text-[1rem] leading-snug text-ink" title={m?.title ?? title}>
          {m?.title ?? title}
        </h2>
        <p className="type-code mt-0.5 truncate text-[0.75rem] text-ink-faint" title={m?.branch ?? branch ?? undefined}>
          {m?.branch ?? branch ?? "ohne Branch"}
        </p>
      </div>
      {m && (
        <ControlButtons
          subject="Job"
          state={{ canPause: m.can_pause, canResume: m.can_resume, canCancel: m.can_cancel }}
          onPause={() => api.codingPause(jobId).then(q.refetch)}
          onResume={() => api.codingResume(jobId).then(q.refetch)}
          onCancel={() => api.codingCancel(jobId).then(q.refetch)}
        />
      )}
    </header>
  );

  if (q.loading)
    return (
      <div className="flex min-w-0 flex-col">
        {header}
        <MonitorSkeleton />
      </div>
    );
  if (q.error && !m)
    return (
      <div className="flex min-w-0 flex-col">
        {header}
        <div className="p-5">
          <ErrorState message={q.error} onRetry={q.refetch} />
        </div>
      </div>
    );
  if (!m) return null;

  const send = (text: string, immediate: boolean) => api.codingMessage(jobId, text, immediate).then(() => q.refetch());
  const entries = jobEntries(m);

  return (
    <div className="flex min-w-0 flex-col">
      {header}
      {q.error && (
        <div role="status" className="flex items-center gap-2 border-b border-seam bg-ember-deep/30 px-5 py-2 text-[0.8125rem] text-ember">
          <span className="min-w-0 flex-1">Live-Aktualisierung unterbrochen. Stand {formatClock(m.snapshot_at)}.</span>
          <Button size="sm" variant="ghost" icon={<RotateCw className="size-3.5" aria-hidden />} onClick={() => void q.refetch()}>
            Erneut laden
          </Button>
        </div>
      )}
      {question && question.key !== answered && (
        <QuestionCard
          question={question}
          onAnswer={async (o) => {
            await send(answerText(o), true);
            setAnswered(question.key);
          }}
          onOwnAnswer={() => composerRef.current?.focus()}
        />
      )}
      <CurrentState m={m} now={now} />
      {m.can_message && (
        <div className="px-5 pb-4">
          <MessageComposer subject="Job" pending={m.pending_messages} onMessage={send} inputRef={composerRef} />
        </div>
      )}
      <Protocol m={m} entries={entries} live={active} />
      <RawLog jobId={jobId} />
    </div>
  );
}

/** A question of the agent with one button per option; the answer goes to the agent right away. */
function QuestionCard({
  question,
  onAnswer,
  onOwnAnswer,
}: {
  question: AgentQuestion;
  onAnswer: (o: QuestionOption) => Promise<unknown>;
  onOwnAnswer: () => void;
}) {
  const act = useAction();
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className="mx-5 mt-4 rounded-2xl border border-ember/35 bg-ember-deep/30 px-4 pt-3 pb-3.5">
      <div className="flex items-center gap-2.5">
        <span className="wait-dot" aria-hidden />
        <h3 id={headingId} className="text-[0.8125rem] font-semibold text-ember">
          Rückfrage des Agenten
        </h3>
      </div>
      <div className="selectable mt-2">
        <Markdown text={question.question} compact />
      </div>
      {question.options.length > 0 && (
        <ul className="mt-3 flex flex-col gap-1.5" aria-label="Antwortmöglichkeiten">
          {question.options.map((o, i) => (
            <li key={`${i}-${o.label}`}>
              <button
                type="button"
                disabled={act.busy !== null}
                onClick={() => void act.run(`opt-${i}`, () => onAnswer(o), "Antwort an den Agenten gesendet")}
                className="flex w-full items-start gap-3 rounded-xl border border-seam-hi bg-plate px-3.5 py-2.5 text-left transition-[background-color,border-color,transform] duration-150 hover:border-[#5a5a5a] hover:bg-plate-hi active:scale-[0.99] disabled:opacity-50"
              >
                <span className="min-w-0 flex-1">
                  <span className="block text-sm font-medium text-ink">{o.label}</span>
                  {o.detail && <span className="mt-0.5 block text-[0.8125rem] text-ink-dim">{o.detail}</span>}
                </span>
                {act.busy === `opt-${i}` ? (
                  <Loader2 className="mt-0.5 size-4 shrink-0 text-ink-dim spin-slow" aria-hidden />
                ) : (
                  <ChevronRight className="mt-0.5 size-4 shrink-0 text-ink-faint" aria-hidden />
                )}
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1">
        <Button size="sm" variant="ghost" onClick={onOwnAnswer}>
          {question.options.length ? "Eigene Antwort schreiben" : "Antworten"}
        </Button>
        {question.options.length > 0 && <span className="text-2xs text-ink-faint">Die Auswahl wird sofort zugestellt.</span>}
      </div>
    </section>
  );
}

const PHASE_TINT: Partial<Record<EntryStatus, string>> = {
  error: "text-alarm",
  paused: "text-ember",
  waiting: "text-ember",
  running: "text-ink",
  ok: "text-ink",
  queued: "text-ink-dim",
  aborted: "text-ink-dim",
};

/** What the agent does right now (or how it ended), then the numbers as one quiet line. */
function CurrentState({ m, now }: { m: JobMonitor; now: number }) {
  const phase = jobPhase(m);
  const since = phase.since ? Math.max(0, (now - Date.parse(phase.since)) / 1000) : null;
  const done = m.current.kind === "done";
  const active = m.status === "running";
  const elapsed = m.elapsed_s + (active ? Math.max(0, (now - Date.parse(m.snapshot_at)) / 1000) : 0);
  const u = m.usage;
  return (
    <section aria-label={done ? "Ergebnis" : "Aktueller Stand"} className="px-5 pt-4 pb-4">
      <div className="flex min-w-0 items-center gap-2.5">
        <StatusRing status={phase.status} size={18} />
        <p aria-live="polite" className="flex min-w-0 items-baseline gap-2">
          <span className={`shrink-0 text-[0.9375rem] font-semibold ${PHASE_TINT[phase.status] ?? "text-ink"}`}>{phase.title}</span>
          {phase.tool && <span className="truncate text-[0.9375rem] text-ink-dim">{phase.tool}</span>}
        </p>
        {since != null && Number.isFinite(since) && (
          <span className="type-data ml-auto shrink-0 text-ink-faint" title="Dauer des aktuellen Schritts">
            seit {formatDuration(since)}
          </span>
        )}
      </div>

      <div className="mt-2 flex flex-col gap-3 pl-[1.75rem]">
        {(phase.detail || m.running_tools.length > 1) && <CommandLine detail={phase.detail} running={m.running_tools} />}
        {m.error && (
          <div role="alert" className="flex items-start gap-2 rounded-xl border border-alarm/30 bg-alarm-deep/50 px-3 py-2">
            <CircleX aria-hidden className="mt-0.5 size-4 shrink-0 text-alarm" />
            <p className="selectable min-w-0 text-[0.8125rem] break-words whitespace-pre-wrap text-ink">{m.error}</p>
          </div>
        )}
        {m.last_text && <AgentText text={m.last_text} done={done} />}
        <dl className="flex flex-wrap items-baseline gap-x-1.5 gap-y-1 text-[0.8125rem] text-ink-faint">
          <Meta label="Laufzeit" value={formatDuration(elapsed)} hint="ohne Pausen" />
          <Meta label="Schritte" value={String(m.step_count)} />
          <Meta
            label="Tokens"
            value={formatTokens(u.input_tokens + u.output_tokens)}
            hint={`Ein ${u.input_tokens} · Aus ${u.output_tokens} · Cache gelesen ${u.cache_read_tokens} · Cache geschrieben ${u.cache_creation_tokens}`}
          />
          <Meta
            label="Kosten"
            value={u.cost_usd == null ? "noch offen" : `${u.cost_final ? "" : "≥ "}${formatUsd(u.cost_usd)}`}
            hint="API-Gegenwert; das Abo berechnet nichts. Die CLI meldet Kosten erst am Ende eines Laufs."
          />
          {m.model && <Meta label="Modell" value={`${m.model}${m.effort ? ` · ${m.effort}` : ""}`} last />}
        </dl>
      </div>
    </section>
  );
}

function Meta({ label, value, hint, last = false }: { label: string; value: string; hint?: string; last?: boolean }) {
  return (
    <div className="inline-flex min-w-0 items-baseline gap-1" title={hint}>
      <dt>{label}</dt>
      <dd className="type-data truncate text-ink-dim">{value}</dd>
      {!last && (
        <span aria-hidden className="pl-0.5 text-seam-hi">
          ·
        </span>
      )}
    </div>
  );
}

/** The running command on one line; a click shows it in full (and every call when several run at once). */
function CommandLine({ detail, running }: { detail: string; running: MonitorStep[] }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const many = running.length > 1;
  const line = detail || running.map((s) => s.tool).join(", ");
  return (
    <div className="min-w-0">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen(!open)}
        className="flex w-full min-w-0 items-center gap-2 rounded-lg bg-hull px-2.5 py-1.5 text-left transition-colors duration-100 hover:bg-plate-hi"
      >
        <code className="type-code min-w-0 flex-1 truncate text-[0.75rem] text-ink-dim">{line}</code>
        {many && <span className="type-data shrink-0 text-ink-faint">{running.length} parallel</span>}
        <span className="sr-only">{open ? "einklappen" : "vollständig anzeigen"}</span>
        <ChevronDown aria-hidden className={`size-3.5 shrink-0 text-ink-faint transition-transform duration-150 ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div id={id} className="disclose mt-1.5 flex flex-col gap-1.5">
          {many ? (
            running.map((s) => (
              <div key={s.id} className="rounded-lg border border-seam bg-hull px-2.5 py-1.5">
                <p className="text-[0.8125rem] font-medium text-ink">{s.tool}</p>
                {s.detail && <p className="type-code selectable mt-0.5 text-[0.75rem] break-all whitespace-pre-wrap text-ink-dim">{s.detail}</p>}
              </div>
            ))
          ) : (
            <CodeBlock value={detail} className="max-h-48 text-[0.75rem]" />
          )}
        </div>
      )}
    </div>
  );
}

/** The agent's latest text as Markdown: short while it works, the full result once the job is over. */
function AgentText({ text, done }: { text: string; done: boolean }) {
  const [full, setFull] = useState(false);
  const id = useId();
  const long = done ? text.length > 900 || text.split("\n").length > 14 : text.length > 240 || text.includes("\n");
  const clamp = long && !full && done ? "max-h-[16rem]" : "";
  // folded while running: three clean lines of plain text; the Markdown follows when opened
  const preview = long && !full && !done;
  return (
    <div className="min-w-0">
      {done && <h3 className="mb-1.5 text-[0.8125rem] font-semibold text-ink">Ergebnis</h3>}
      <div id={id} className={`selectable overflow-hidden ${clamp} ${done ? "" : "text-ink-dim"}`}>
        {preview ? (
          <p className="line-clamp-3 text-[0.875rem] leading-relaxed whitespace-pre-line text-ink-dim">
            {plainInline(text.replace(/^#{1,6}\s+/gm, "").replace(/\n{2,}/g, "\n"))}
          </p>
        ) : (
          <Markdown text={text} compact />
        )}
      </div>
      {long && (
        <button
          type="button"
          aria-expanded={full}
          aria-controls={id}
          onClick={() => setFull(!full)}
          className="mt-1 text-[0.8125rem] text-ink-dim underline decoration-seam-hi underline-offset-4 hover:text-ink hover:decoration-ink-faint"
        >
          {full ? "Weniger zeigen" : done ? "Ganzes Ergebnis zeigen" : "Ganze Nachricht zeigen"}
        </button>
      )}
    </div>
  );
}

/** The log of tool calls and messages. Open while the job runs, folded once it is over. */
function Protocol({ m, entries, live }: { m: JobMonitor; entries: MonitorEntry[]; live: boolean }) {
  const [open, setOpen] = useState(live || m.status === "queued" || m.status === "paused");
  const id = useId();
  const errors = entries.filter((e) => e.status === "error").length;
  const notes = entries.filter((e) => e.kind === "message").length;
  const summary = [
    m.step_count === 1 ? "1 Werkzeugaufruf" : `${m.step_count} Werkzeugaufrufe`,
    notes ? (notes === 1 ? "1 Nachricht" : `${notes} Nachrichten`) : null,
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <section className="border-t border-seam">
      <h3>
        <button
          type="button"
          aria-expanded={open}
          aria-controls={open ? id : undefined}
          onClick={() => setOpen(!open)}
          className="flex w-full items-center gap-2 px-5 py-3 text-left transition-colors duration-100 hover:bg-plate-hi/50 focus-visible:-outline-offset-2"
        >
          <ChevronRight aria-hidden className={`size-3.5 text-ink-faint transition-transform duration-150 ${open ? "rotate-90" : ""}`} />
          <span className="text-sm font-semibold text-ink">Protokoll</span>
          <span className="type-data min-w-0 truncate text-ink-faint">{summary}</span>
          {!open && errors > 0 && <span className="type-data shrink-0 text-alarm">{errors} Fehler</span>}
        </button>
      </h3>
      {open && (
        <div id={id} className="disclose border-t border-seam">
          <MonitorTimeline
            entries={entries}
            live={live}
            maxHeight="max-h-[34rem]"
            note={m.step_count > m.steps.length ? `letzte ${m.steps.length} von ${m.step_count}` : undefined}
            empty={m.status === "queued" ? "Der Job wartet auf seinen Start." : "Noch keine Werkzeugaufrufe."}
          />
        </div>
      )}
    </section>
  );
}

/** Original raw stream (text, tool lines, result), kept for debugging next to the structured log. */
function RawLog({ jobId }: { jobId: string }) {
  const [open, setOpen] = useState(false);
  const codingLive = useApp((s) => s.codingLive[jobId]);
  const log = useQuery(() => api.codingLog(jobId), `coding-log-${jobId}`, { topics: ["coding"], enabled: open });
  const lines = [...(log.data ?? []), ...(codingLive ?? [])].filter((l) => l.type !== "tool_result" && l.type !== "control");
  return (
    <details className="group border-t border-seam" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className="flex cursor-default list-none items-center gap-2 px-5 py-2.5 text-[0.8125rem] text-ink-faint hover:text-ink-dim [&::-webkit-details-marker]:hidden">
        <ChevronRight aria-hidden className="size-3.5 transition-transform duration-150 group-open:rotate-90" />
        Rohprotokoll für die Fehlersuche
      </summary>
      <div className="selectable max-h-80 overflow-y-auto px-5 pb-4">
        {log.loading && <Skeleton rows={3} />}
        {!log.loading && lines.length === 0 && <span className="text-[0.8125rem] text-ink-faint">Noch keine Ausgabe.</span>}
        <div className="flex flex-col gap-1.5">
          {lines.map((l, i) =>
            l.tool ? (
              <p key={i} className="type-code text-[0.75rem] break-words text-ink-dim">
                <span className="text-ink">{l.tool}</span> {l.detail}
              </p>
            ) : l.type === "result" ? (
              <div key={i} className={`rounded-lg border px-3 py-2 ${l.is_error ? "border-alarm/30" : "border-seam"}`}>
                <Markdown text={l.text ?? ""} compact />
              </div>
            ) : l.type === "user_message" ? (
              <p key={i} className="text-[0.8125rem] text-ember">
                Nachricht von dir: {l.text}
              </p>
            ) : l.text ? (
              <Markdown key={i} text={l.text} compact />
            ) : null,
          )}
        </div>
      </div>
    </details>
  );
}
