// Aufträge: what runs, what waits and what broke, then the coding jobs as list plus detail.
// One quiet status line on top, the job list with search and status filter on the left (history folded by
// day), the selected job on the right: title and controls, open question, current state, message, log.
import { ChevronRight, Search, TerminalSquare, X } from "lucide-react";
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { AgentControls, JobMonitorPanel, MonitorTimeline, StatusBadge } from "../components/AgentMonitor";
import { StatusRing } from "../components/StatusRing";
import { Button, Dot, EmptyState, ErrorState, KeyValue, Section, Skeleton } from "../components/ui";
import { useFocusedSelection } from "../hooks/useFocusedSelection";
import { useNow } from "../hooks/useNow";
import { useQuery } from "../hooks/useQuery";
import { formatDuration, statusLabel } from "../lib/format";
import { JOB_FILTER_LABEL, dayKey, filterJobs, groupByDay, isActiveJob, type JobStatusFilter } from "../lib/jobList";
import { entryStatus, liveEntries, type EntryStatus } from "../lib/monitor";
import type { CodingJob, Task } from "../lib/types";
import { api, useApp } from "../store/app";

const TASK_ACTIVE = ["queued", "running", "retrying", "paused", "waiting_approval", "waiting_input", "waiting_external"];
const DAY_MS = 86_400_000;

export function AgentsView() {
  const live = useApp((s) => s.liveTools);
  const approvals = useApp((s) => s.pendingApprovals);
  const setView = useApp((s) => s.setView);
  const jobs = useQuery(() => api.codingJobs(), "coding-jobs", { topics: ["coding"] });
  const tasks = useQuery(() => api.tasks(), "agent-tasks", { topics: ["task"] });
  const [selected, setSelected] = useFocusedSelection("job");
  const all = jobs.data ?? [];
  const activeJobs = all.filter(isActiveJob);
  // without a click the monitor shows what is running right now, otherwise the newest job
  const job = all.find((j) => j.id === selected) ?? activeJobs[0] ?? all[0];
  const activeTasks = (tasks.data ?? []).filter((t) => TASK_ACTIVE.includes(t.status));
  const toolEntries = liveEntries(live, approvals);
  const now = useNow(true, 60_000);
  const recentFailures = all.filter((j) => j.status === "failed" && now - Date.parse(j.finished_at ?? j.created_at) < DAY_MS);
  const tasksRef = useRef<HTMLDivElement>(null);

  return (
    <div className="flex h-full flex-col">
      <StatusStrip
        items={[
          {
            status: "running",
            count: activeJobs.length,
            label: activeJobs.length === 1 ? "Coding-Job läuft" : "Coding-Jobs laufen",
            run: activeJobs[0] ? () => setSelected(activeJobs[0]!.id) : undefined,
            hint: "Laufenden Job anzeigen",
          },
          {
            status: "running",
            count: activeTasks.length,
            label: activeTasks.length === 1 ? "Aufgabe aktiv" : "Aufgaben aktiv",
            run: activeTasks.length ? () => tasksRef.current?.scrollIntoView({ block: "start" }) : undefined,
            hint: "Zu den Aufgaben",
          },
          {
            status: "waiting",
            count: approvals.length,
            label: approvals.length === 1 ? "Freigabe offen" : "Freigaben offen",
            run: approvals.length ? () => setView("approvals") : undefined,
            hint: "Freigaben prüfen",
          },
          {
            status: "error",
            count: recentFailures.length,
            label: "fehlgeschlagen in 24 h",
            run: recentFailures[0] ? () => setSelected(recentFailures[0]!.id) : undefined,
            hint: "Letzten Fehlschlag anzeigen",
          },
        ]}
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex max-w-[80rem] flex-col gap-6 px-8 py-6">
          <section aria-label="Coding-Jobs" className="plate">
            {jobs.loading && (
              <div className="p-5">
                <Skeleton rows={5} />
              </div>
            )}
            {jobs.error && (
              <div className="p-5">
                <ErrorState message={jobs.error} onRetry={jobs.refetch} />
              </div>
            )}
            {jobs.data && all.length === 0 && (
              <div className="px-6">
                <EmptyState icon={<TerminalSquare className="size-6" aria-hidden />} title="Noch keine Coding-Jobs.">
                  Bitte Jarvis um eine Entwicklungsaufgabe. Sie läuft dann hier in einem eigenen Git-Worktree, mit jedem Schritt live.
                </EmptyState>
              </div>
            )}
            {jobs.data && all.length > 0 && (
              <div className="grid min-h-[30rem] grid-cols-[16rem_minmax(0,1fr)] xl:grid-cols-[18rem_minmax(0,1fr)]">
                <JobList jobs={all} selected={job?.id} explicit={selected} onSelect={setSelected} now={now} />
                <div className="min-w-0 border-l border-seam">
                  {job && <JobMonitorPanel key={job.id} jobId={job.id} title={job.title} branch={job.branch} />}
                </div>
              </div>
            )}
          </section>

          <div ref={tasksRef} className="grid scroll-mt-6 gap-6 lg:grid-cols-2">
            <Section title="Aufgaben" meta={activeTasks.length ? `${activeTasks.length} aktiv` : "Task-Engine"}>
              {tasks.loading && (
                <div className="p-4">
                  <Skeleton rows={3} />
                </div>
              )}
              {tasks.error && (
                <div className="p-4">
                  <ErrorState message={tasks.error} onRetry={tasks.refetch} />
                </div>
              )}
              {tasks.data && activeTasks.length === 0 && <p className="px-4 py-5 text-[0.8125rem] text-ink-faint">Keine aktiven Aufgaben.</p>}
              <ul className="divide-y divide-seam">
                {activeTasks.map((t) => (
                  <TaskRow key={t.id} task={t} onChanged={tasks.refetch} />
                ))}
              </ul>
            </Section>

            <Section title="Werkzeugaufrufe" meta="in Gesprächen seit App-Start">
              <MonitorTimeline
                entries={toolEntries}
                live={toolEntries.some((e) => e.status === "running")}
                maxHeight="max-h-[24rem]"
                empty="Noch keine Werkzeugaufrufe in dieser Sitzung."
                action={(e) =>
                  e.kind === "approval" ? (
                    <Button size="sm" variant="primary" onClick={() => setView("approvals")}>
                      Zu den Freigaben
                    </Button>
                  ) : null
                }
              />
            </Section>
          </div>

          <AgentService />
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ status strip

interface StripItem {
  status: EntryStatus;
  count: number;
  label: string;
  run?: () => void;
  hint: string;
}

/** The four numbers that answer "runs anything, waits anything for me, broke anything?" in one line. */
function StatusStrip({ items }: { items: StripItem[] }) {
  return (
    <div className="border-b border-seam px-8 py-2">
      <ul className="mx-auto flex max-w-[80rem] flex-wrap items-center gap-x-1 gap-y-1 [&>li:first-child]:-ml-3" aria-label="Lage">
        {items.map((it) => {
          const quiet = it.count === 0;
          const body = (
            <>
              {quiet ? <span aria-hidden className="size-3.5 rounded-full border border-seam-hi" /> : <StatusRing status={it.status} size={14} decorative still />}
              <span className={`type-data font-semibold ${quiet ? "text-ink-faint" : "text-ink"}`}>{it.count}</span>
              <span className={quiet ? "text-ink-faint" : "text-ink-dim"}>{it.label}</span>
            </>
          );
          return (
            <li key={it.label}>
              {it.run && !quiet ? (
                <button
                  type="button"
                  onClick={it.run}
                  title={it.hint}
                  className="inline-flex h-8 items-center gap-2 rounded-full px-3 text-[0.8125rem] transition-colors duration-100 hover:bg-plate-hi"
                >
                  {body}
                </button>
              ) : (
                <span className="inline-flex h-8 items-center gap-2 px-3 text-[0.8125rem]">{body}</span>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

// ------------------------------------------------------------------ job list

/** Arrow keys move between the job rows of the list. */
function onListKey(e: KeyboardEvent<HTMLElement>) {
  if (e.key !== "ArrowDown" && e.key !== "ArrowUp" && e.key !== "Home" && e.key !== "End") return;
  const rows = [...e.currentTarget.querySelectorAll<HTMLButtonElement>("[data-job-row]")];
  if (!rows.length) return;
  const at = rows.indexOf(document.activeElement as HTMLButtonElement);
  e.preventDefault();
  const next =
    e.key === "Home" ? 0 : e.key === "End" ? rows.length - 1 : e.key === "ArrowDown" ? Math.min(rows.length - 1, at + 1) : Math.max(0, at - 1);
  rows[next]?.focus();
}

function JobList({
  jobs,
  selected,
  explicit,
  onSelect,
  now,
}: {
  jobs: CodingJob[];
  /** job shown on the right (also the implicit default) */
  selected: string | undefined;
  /** job picked by a click or a notification (null: default selection) */
  explicit: string | null;
  onSelect: (id: string) => void;
  now: number;
}) {
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<JobStatusFilter>("all");
  const searchId = useId();
  const shown = filterJobs(jobs, query, status);
  const running = shown.filter(isActiveJob);
  const past = shown.filter((j) => !isActiveJob(j));
  const days = groupByDay(past, now);
  const searching = query.trim() !== "" || status !== "all";

  // history starts folded; it opens by itself when a job in it gets picked (click on a failure, notification),
  // also when the view opens on such a job straight from a notification
  const pickedAtStart = jobs.find((j) => j.id === explicit && !isActiveJob(j));
  const [historyOpen, setHistoryOpen] = useState(pickedAtStart !== undefined);
  const [openDays, setOpenDays] = useState<Set<string>>(
    () => new Set([days[0]?.key, pickedAtStart ? dayKey(pickedAtStart.created_at) : undefined].filter((k): k is string => k !== undefined)),
  );
  const [seen, setSeen] = useState(explicit);
  if (explicit !== seen) {
    setSeen(explicit);
    const picked = jobs.find((j) => j.id === explicit);
    if (picked && !isActiveJob(picked)) {
      setHistoryOpen(true);
      setOpenDays((s) => new Set(s).add(dayKey(picked.created_at)));
    }
  }

  const listRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!explicit) return;
    listRef.current?.querySelector<HTMLElement>(`[data-job-id="${CSS.escape(explicit)}"]`)?.scrollIntoView({ block: "nearest" });
  }, [explicit, historyOpen]);

  const toggleDay = (key: string) =>
    setOpenDays((s) => {
      const n = new Set(s);
      if (n.has(key)) n.delete(key);
      else n.add(key);
      return n;
    });

  return (
    <div className="flex min-h-0 min-w-0 flex-col">
      <div className="flex items-center gap-1.5 border-b border-seam px-3 py-2.5">
        <div className="relative min-w-0 flex-1">
          <label htmlFor={searchId} className="sr-only">
            Jobs durchsuchen
          </label>
          <Search aria-hidden className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-ink-faint" />
          <input
            id={searchId}
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => e.key === "Escape" && setQuery("")}
            placeholder="Suchen"
            className="field h-8 py-0 pr-7 pl-8 text-[0.8125rem] [&::-webkit-search-cancel-button]:hidden"
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery("")}
              aria-label="Suche leeren"
              className="absolute top-1/2 right-1 inline-flex size-6 -translate-y-1/2 items-center justify-center rounded-full text-ink-faint hover:bg-plate-hi hover:text-ink"
            >
              <X className="size-3.5" aria-hidden />
            </button>
          )}
        </div>
        <select
          aria-label="Nach Status filtern"
          value={status}
          onChange={(e) => setStatus(e.target.value as JobStatusFilter)}
          className="field h-8 w-[6.75rem] shrink-0 py-0 pr-6 pl-2.5 text-[0.8125rem]"
        >
          {(Object.keys(JOB_FILTER_LABEL) as JobStatusFilter[]).map((k) => (
            <option key={k} value={k}>
              {JOB_FILTER_LABEL[k]}
            </option>
          ))}
        </select>
      </div>

      <nav ref={listRef} aria-label="Coding-Jobs" onKeyDown={onListKey} className="max-h-[46rem] min-h-0 flex-1 overflow-y-auto overscroll-contain pb-2">
        {shown.length === 0 && (
          <div className="flex flex-col items-start gap-2 px-4 py-5 text-[0.8125rem] text-ink-faint">
            <p>Kein Job passt zu dieser Suche.</p>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setQuery("");
                setStatus("all");
              }}
            >
              Suche zurücksetzen
            </Button>
          </div>
        )}

        {(running.length > 0 || !searching) && (
          <div>
            <GroupHeading label="Läuft" count={running.length} />
            {running.length === 0 ? (
              <p className="px-4 pb-2 text-[0.8125rem] text-ink-faint">Gerade läuft kein Job.</p>
            ) : (
              <ul>
                {running.map((j) => (
                  <JobRow key={j.id} job={j} active={selected === j.id} onSelect={onSelect} now={now} />
                ))}
              </ul>
            )}
          </div>
        )}

        {past.length > 0 && (
          <Disclosure
            label="Verlauf"
            count={past.length}
            open={searching || historyOpen}
            onToggle={searching ? undefined : () => setHistoryOpen(!historyOpen)}
          >
            {days.map((d) => (
              <Disclosure
                key={d.key}
                label={d.label}
                count={d.jobs.length}
                level={2}
                open={searching || openDays.has(d.key)}
                onToggle={searching ? undefined : () => toggleDay(d.key)}
              >
                <ul>
                  {d.jobs.map((j) => (
                    <JobRow key={j.id} job={j} active={selected === j.id} onSelect={onSelect} now={now} />
                  ))}
                </ul>
              </Disclosure>
            ))}
          </Disclosure>
        )}
      </nav>
    </div>
  );
}

function GroupHeading({ label, count }: { label: string; count: number }) {
  return (
    <h3 className="flex items-baseline gap-2 px-4 pt-3 pb-1.5 text-[0.8125rem] font-semibold text-ink-dim">
      {label}
      <span className="type-data font-normal text-ink-faint">{count}</span>
    </h3>
  );
}

/** A foldable list group; without onToggle (while searching) it stays open and is not a button. */
function Disclosure({
  label,
  count,
  open,
  onToggle,
  level = 1,
  children,
}: {
  label: string;
  count: number;
  open: boolean;
  onToggle?: () => void;
  level?: 1 | 2;
  children: ReactNode;
}) {
  const id = useId();
  const head =
    level === 1
      ? "px-4 pt-3 pb-1.5 text-[0.8125rem] font-semibold text-ink-dim"
      : "px-4 pt-2 pb-1 text-[0.8125rem] text-ink-faint";
  const Tag = level === 1 ? "h3" : "h4";
  return (
    <div>
      <Tag className="m-0">
        {onToggle ? (
          <button
            type="button"
            aria-expanded={open}
            aria-controls={open ? id : undefined}
            onClick={onToggle}
            className={`flex w-full items-center gap-1.5 text-left transition-colors duration-100 hover:text-ink focus-visible:-outline-offset-2 ${head}`}
          >
            <ChevronRight aria-hidden className={`size-3.5 shrink-0 text-ink-faint transition-transform duration-150 ${open ? "rotate-90" : ""}`} />
            <span className="min-w-0 truncate">{label}</span>
            <span className="type-data font-normal text-ink-faint">{count}</span>
          </button>
        ) : (
          <span className={`flex items-center gap-1.5 ${head}`}>
            <span className="min-w-0 truncate">{label}</span>
            <span className="type-data font-normal text-ink-faint">{count}</span>
          </span>
        )}
      </Tag>
      {open && (
        <div id={id} className="disclose">
          {children}
        </div>
      )}
    </div>
  );
}

const STATUS_TEXT: Partial<Record<EntryStatus, string>> = {
  error: "text-alarm",
  waiting: "text-ember",
  paused: "text-ember",
  running: "text-run",
};

function hm(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
}

/** One title line, then state and time in one quiet line. */
function JobRow({ job, active, onSelect, now }: { job: CodingJob; active: boolean; onSelect: (id: string) => void; now: number }) {
  const st = entryStatus(job.status);
  const running = isActiveJob(job);
  const when = running
    ? `seit ${formatDuration(Math.max(0, (now - Date.parse(job.created_at)) / 1000)).replace(/ \d+ s$/, "")}`
    : hm(job.finished_at ?? job.created_at);
  return (
    <li>
      <button
        type="button"
        data-job-row
        data-job-id={job.id}
        aria-current={active ? "true" : undefined}
        onClick={() => onSelect(job.id)}
        title={job.title}
        className={`mx-2 grid w-[calc(100%-1rem)] grid-cols-[0.875rem_minmax(0,1fr)] items-center gap-x-2.5 gap-y-0.5 rounded-[10px] px-2.5 py-2 text-left transition-colors duration-100 focus-visible:-outline-offset-2 ${
          active ? "bg-plate-hi" : "hover:bg-plate-hi/60"
        }`}
      >
        <StatusRing status={st} size={14} decorative still />
        <span className={`truncate text-sm ${active ? "font-medium text-ink" : "text-ink"}`}>{job.title}</span>
        <span aria-hidden />
        <span className="flex min-w-0 items-baseline gap-1.5 text-[0.8125rem] text-ink-faint">
          <span className={`shrink-0 ${STATUS_TEXT[st] ?? ""}`}>{statusLabel(job.status)}</span>
          <span aria-hidden>·</span>
          <span className="type-data truncate">{when}</span>
        </span>
      </button>
    </li>
  );
}

// ------------------------------------------------------------------ tasks and agent service

function TaskRow({ task, onChanged }: { task: Task; onChanged: () => Promise<void> }) {
  const openTarget = useApp((s) => s.openTarget);
  const done = task.steps.filter((s) => s.status === "completed" || s.status === "skipped").length;
  const current = task.steps.find((s) => !["completed", "skipped"].includes(s.status));
  const controllable = task.status === "queued" || task.status === "running" || task.status === "retrying" || task.status === "paused";
  const after = (p: Promise<unknown>) => p.then(onChanged);
  const question = task.status === "waiting_input" ? task.question || task.agent?.waiting?.question || "Die Aufgabe braucht eine Angabe von dir." : null;
  return (
    <li className="flex flex-col gap-2 px-4 py-3">
      <div className="flex items-center gap-2">
        <StatusBadge status={entryStatus(task.status)} label={statusLabel(task.status)} />
        <span className="min-w-0 flex-1 truncate text-sm text-ink" title={task.title}>
          {task.title}
        </span>
        <span className="type-data shrink-0 text-ink-faint" title="erledigte Schritte">
          {done}/{task.steps.length}
        </span>
      </div>
      {current && <p className="truncate text-[0.8125rem] text-ink-dim">Schritt {current.idx + 1}: {current.name}</p>}
      {task.error && (
        <p className="line-clamp-2 text-[0.8125rem] text-alarm" title={task.error}>
          {task.error}
        </p>
      )}
      {question && (
        <div className="flex items-start gap-3 rounded-xl border border-ember/35 bg-ember-deep/30 px-3 py-2.5">
          <span className="wait-dot mt-1.5" aria-hidden />
          <div className="min-w-0 flex-1">
            <p className="text-[0.8125rem] font-semibold text-ember">Rückfrage</p>
            <p className="mt-0.5 text-[0.8125rem] text-ink">{question}</p>
          </div>
          <Button size="sm" variant="primary" onClick={() => openTarget({ view: "tasks", task: task.id })}>
            Beantworten
          </Button>
        </div>
      )}
      {task.status === "waiting_approval" && (
        <p className="text-[0.8125rem] text-ember">Wartet auf deine Freigabe.</p>
      )}
      <AgentControls
        subject="Aufgabe"
        state={{
          canPause: task.status === "queued" || task.status === "running",
          canResume: task.status === "paused",
          canCancel: !["completed", "failed", "cancelled"].includes(task.status),
          canMessage: controllable || task.status === "waiting_external",
        }}
        onPause={() => after(api.taskPause(task.id))}
        onResume={() => after(api.taskResume(task.id))}
        onCancel={() => after(api.taskCancel(task.id))}
        onMessage={(text, immediate) => api.taskMessage(task.id, text, immediate)}
      />
    </li>
  );
}

/** Claude Code as the agent behind chat and tasks, folded into one line. */
function AgentService() {
  const status = useApp((s) => s.status);
  const ok = status?.components.agent === "ok";
  const routing = status?.agent?.routing;
  return (
    <details className="group plate">
      <summary className="flex cursor-default list-none items-center gap-2.5 px-4 py-3 text-[0.8125rem] [&::-webkit-details-marker]:hidden">
        <ChevronRight aria-hidden className="size-3.5 text-ink-faint transition-transform duration-150 group-open:rotate-90" />
        <span className="font-semibold text-ink">Agent-Dienst</span>
        <Dot tone={ok ? "ok" : "bad"} />
        <span className="text-ink-dim">{status?.components.agent ?? "unbekannt"}</span>
        <span className="text-ink-faint">· Claude Code, Abo</span>
        {status?.agent?.last_error && <span className="min-w-0 truncate text-alarm">· letzter Fehler vorhanden</span>}
      </summary>
      <div className="disclose border-t border-seam px-4 py-4">
        <KeyValue
          rows={[
            ["Status", status?.components.agent ?? "unbekannt"],
            ["Aktive Gespräche", String(status?.agent?.active_sessions ?? 0)],
            ["Bereitschaftsprozess", status?.agent?.standby_ready ? "bereit" : "startet"],
            [
              "Modellwahl",
              routing ? (routing.default === "sonnet" && routing.auto_downgrade ? "Auto (Sonnet, Einfaches mit Haiku)" : routing.default) : "unbekannt",
            ],
            ["Letzter Fehler", status?.agent?.last_error ?? "keiner"],
            ["Offene Aufgaben", String(status?.open_tasks ?? 0)],
          ]}
        />
      </div>
    </details>
  );
}
