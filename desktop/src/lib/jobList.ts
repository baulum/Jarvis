// Job list of the "Aufträge" view: search, status filter and the history grouped by day.
// Pure functions, no React: easy to unit-test.
import type { CodingJob } from "./types";

/** Job states that still run (the core can pause, resume, cancel and message them). */
export const JOB_ACTIVE = ["queued", "running", "paused"];

export type JobStatusFilter = "all" | "active" | "completed" | "failed" | "cancelled";

export const JOB_FILTER_LABEL: Record<JobStatusFilter, string> = {
  all: "Alle",
  active: "Läuft",
  completed: "Erledigt",
  failed: "Fehlgeschlagen",
  cancelled: "Abgebrochen",
};

export function isActiveJob(j: CodingJob): boolean {
  return JOB_ACTIVE.includes(j.status);
}

function matchesStatus(j: CodingJob, f: JobStatusFilter): boolean {
  if (f === "all") return true;
  if (f === "active") return isActiveJob(j);
  if (f === "cancelled") return j.status === "cancelled" || j.status === "aborted";
  return j.status === f;
}

/** Case-insensitive search in title and branch; every word has to match somewhere. */
export function filterJobs(jobs: CodingJob[], query: string, status: JobStatusFilter): CodingJob[] {
  const words = query.toLocaleLowerCase("de-DE").split(/\s+/).filter(Boolean);
  return jobs.filter((j) => {
    if (!matchesStatus(j, status)) return false;
    if (!words.length) return true;
    const hay = `${j.title} ${j.branch ?? ""}`.toLocaleLowerCase("de-DE");
    return words.every((w) => hay.includes(w));
  });
}

export interface JobDay {
  /** local calendar day, YYYY-MM-DD */
  key: string;
  /** "Heute", "Gestern", "Montag, 7. Dezember" */
  label: string;
  jobs: CodingJob[];
}

const pad = (n: number) => String(n).padStart(2, "0");

/** Local calendar day of an ISO time as YYYY-MM-DD ("" for unparseable times). */
export function dayKey(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function dayLabel(key: string, now: number = Date.now()): string {
  if (!key) return "Ohne Datum";
  const today = new Date(now);
  const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
  if (key === dayKey(today.toISOString())) return "Heute";
  if (key === dayKey(yesterday.toISOString())) return "Gestern";
  const [y, m, d] = key.split("-").map(Number) as [number, number, number];
  const date = new Date(y, m - 1, d);
  return date.toLocaleDateString("de-DE", {
    weekday: "long",
    day: "numeric",
    month: "long",
    ...(y !== today.getFullYear() ? { year: "numeric" } : {}),
  });
}

/** Newest day first; inside a day the given order (the core sends newest first). */
export function groupByDay(jobs: CodingJob[], now: number = Date.now()): JobDay[] {
  const days = new Map<string, CodingJob[]>();
  for (const j of jobs) {
    const key = dayKey(j.created_at);
    const list = days.get(key);
    if (list) list.push(j);
    else days.set(key, [j]);
  }
  return [...days]
    .sort(([a], [b]) => (a === b ? 0 : a === "" ? 1 : b === "" ? -1 : a < b ? 1 : -1))
    .map(([key, list]) => ({ key, label: dayLabel(key, now), jobs: list }));
}
