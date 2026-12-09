// Everything Jarvis works on, as one list: coding jobs and multi-step tasks, sorted into
// "running", "waiting for Sir" and "finished today". Shared by the overview and the sidebar badge.
import { useMemo } from "react";
import { entryStatus, type EntryStatus } from "../lib/monitor";
import type { CodingJob, CodingLogLine, Task } from "../lib/types";
import { api, useApp, type ViewTarget } from "../store/app";
import { useNow } from "./useNow";
import { useQuery } from "./useQuery";

export interface WorkItem {
  id: string;
  kind: "job" | "task";
  title: string;
  status: EntryStatus;
  /** one line: what happens right now, or how it ended */
  detail: string;
  startedAt: string;
  finishedAt: string | null;
  /** 0..1 when the step count is known */
  progress: number | null;
  target: ViewTarget;
}

const DAY_MS = 86_400_000;
const clip = (s: string) => (s.length > 160 ? `${s.slice(0, 159)}…` : s);

function lastActivity(lines: CodingLogLine[] | undefined): string {
  if (!lines?.length) return "";
  for (let i = lines.length - 1; i >= 0; i--) {
    const l = lines[i]!;
    const text = (l.detail || l.text || "").replace(/\s+/g, " ").trim();
    if (l.tool && text) return `${l.tool}: ${text}`;
    if (text) return text;
    if (l.tool) return l.tool;
  }
  return "";
}

/** Summaries come as markdown: one calm line without headings, emphasis or list markers. */
export function plainLine(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/^\s{0,3}(#{1,6}|[-*+]|\d+\.)\s+/gm, "")
    .replace(/(\*\*|__|\*|_|`)/g, "")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/\s+/g, " ")
    .trim();
}

function jobItem(j: CodingJob, live: CodingLogLine[] | undefined): WorkItem {
  const status = j.status === "paused" ? "paused" : entryStatus(j.status);
  const result = (j.result ?? {}) as { summary?: string; error?: string; tests?: { passed?: boolean } };
  const detail =
    status === "running"
      ? lastActivity(live) || "Claude Code arbeitet"
      : status === "queued"
        ? "Wartet auf einen freien Platz"
        : status === "error"
          ? result.error || "Fehlgeschlagen"
          : result.summary || (status === "ok" ? "Fertig" : "Abgebrochen");
  return {
    id: j.id,
    kind: "job",
    title: j.title,
    status,
    detail: clip(plainLine(detail)),
    startedAt: j.created_at,
    finishedAt: j.finished_at,
    progress: null,
    target: { view: "agents", job: j.id },
  };
}

function taskItem(t: Task): WorkItem {
  const status = entryStatus(t.status);
  const total = t.agent?.plan_total || t.steps.length;
  const done = t.agent ? t.agent.plan_done : t.steps.filter((s) => s.status === "completed" || s.status === "skipped").length;
  const current = t.steps.find((s) => s.status === "running" || s.status === "waiting_approval");
  const detail =
    t.status === "waiting_input"
      ? t.question || "Braucht eine Angabe von dir"
      : t.status === "waiting_approval"
        ? "Wartet auf deine Freigabe"
        : status === "error"
          ? t.error || "Fehlgeschlagen"
          : t.agent?.activity || current?.name || (total ? `Schritt ${Math.min(done + 1, total)} von ${total}` : "");
  return {
    id: t.id,
    kind: "task",
    title: t.title,
    status: t.status === "waiting_input" ? "waiting" : status,
    detail: clip(plainLine(detail)),
    startedAt: t.created_at,
    finishedAt: status === "ok" || status === "error" || status === "aborted" ? t.updated_at : null,
    progress: total ? done / total : null,
    target: { view: "agents", task: t.id },
  };
}

export function useWork() {
  const jobs = useQuery(() => api.codingJobs(), "work-jobs", { topics: ["coding"], pollMs: 60_000 });
  const tasks = useQuery(() => api.tasks(), "work-tasks", { topics: ["task"], pollMs: 60_000 });
  const codingLive = useApp((s) => s.codingLive);
  // "today" moves with the clock: refreshed every minute
  const now = useNow(true, 60_000);

  return useMemo(() => {
    const items = [
      ...(jobs.data ?? []).map((j) => jobItem(j, codingLive[j.id])),
      ...(tasks.data ?? []).map(taskItem),
    ];
    const since = (iso: string | null) => (iso ? now - Date.parse(iso) : Infinity);
    const byStart = (a: WorkItem, b: WorkItem) => Date.parse(b.startedAt) - Date.parse(a.startedAt);
    const byEnd = (a: WorkItem, b: WorkItem) => Date.parse(b.finishedAt ?? b.startedAt) - Date.parse(a.finishedAt ?? a.startedAt);
    return {
      running: items.filter((i) => i.status === "running" || i.status === "queued").sort(byStart),
      waiting: items.filter((i) => i.status === "waiting" || i.status === "paused").sort(byStart),
      finished: items.filter((i) => (i.status === "ok" || i.status === "error") && since(i.finishedAt) < DAY_MS).sort(byEnd),
      loading: (jobs.loading && !jobs.data) || (tasks.loading && !tasks.data),
      error: jobs.error || tasks.error,
      refetch: () => {
        jobs.refetch();
        tasks.refetch();
      },
    };
  }, [jobs, tasks, codingLive, now]);
}
