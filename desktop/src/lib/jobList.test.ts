import { describe, expect, it } from "vitest";
import { dayKey, dayLabel, filterJobs, groupByDay } from "./jobList";
import type { CodingJob } from "./types";

const job = (id: string, status: string, created: Date, title = `Job ${id}`, branch: string | null = `jarvis/${id}`): CodingJob => ({
  id,
  title,
  status,
  repo_path: "/repo",
  branch,
  worktree_path: null,
  result: null,
  test_command: null,
  created_at: created.toISOString(),
  finished_at: null,
});

const NOW = new Date(2026, 11, 9, 22, 0).getTime();
const at = (d: number, h = 12) => new Date(2026, 11, d, h, 0);

describe("filterJobs", () => {
  const jobs = [
    job("a", "running", at(9), "Aufträge-Ansicht entschlacken"),
    job("b", "failed", at(9), "Fn-Taste Pille", "jarvis/fn-pille"),
    job("c", "completed", at(8), "Blog Zeitplan"),
    job("d", "cancelled", at(7), "Alter Versuch"),
  ];

  it("searches title and branch, every word has to match", () => {
    expect(filterJobs(jobs, "auftr", "all").map((j) => j.id)).toEqual(["a"]);
    expect(filterJobs(jobs, "fn-pille", "all").map((j) => j.id)).toEqual(["b"]);
    expect(filterJobs(jobs, "blog plan", "all").map((j) => j.id)).toEqual(["c"]);
    expect(filterJobs(jobs, "blog nichts", "all")).toEqual([]);
  });

  it("filters by status", () => {
    expect(filterJobs(jobs, "", "active").map((j) => j.id)).toEqual(["a"]);
    expect(filterJobs(jobs, "", "failed").map((j) => j.id)).toEqual(["b"]);
    expect(filterJobs(jobs, "", "completed").map((j) => j.id)).toEqual(["c"]);
    expect(filterJobs(jobs, "", "cancelled").map((j) => j.id)).toEqual(["d"]);
    expect(filterJobs(jobs, "", "all")).toHaveLength(4);
  });
});

describe("groupByDay", () => {
  it("groups newest day first and names today and yesterday", () => {
    const days = groupByDay([job("a", "completed", at(9, 20)), job("b", "failed", at(9, 8)), job("c", "completed", at(8)), job("d", "completed", at(1))], NOW);
    expect(days.map((d) => d.label)).toEqual(["Heute", "Gestern", "Dienstag, 1. Dezember"]);
    expect(days[0]?.jobs.map((j) => j.id)).toEqual(["a", "b"]);
  });

  it("adds the year for older years and keeps unparseable dates last", () => {
    expect(dayLabel(dayKey(new Date(2025, 0, 3).toISOString()), NOW)).toBe("Freitag, 3. Januar 2025");
    const broken = { ...job("x", "completed", at(9)), created_at: "kaputt" };
    const days = groupByDay([broken, job("y", "completed", at(9))], NOW);
    expect(days.map((d) => d.label)).toEqual(["Heute", "Ohne Datum"]);
  });
});
