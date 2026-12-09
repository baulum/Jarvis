// @vitest-environment jsdom
// Job monitor: an open question of the agent shows as a card with one button per option, the pick goes to
// the agent at once; the message field only exists while the job can still take messages.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { JobMonitor } from "../lib/types";

const h = vi.hoisted(() => ({
  monitor: null as unknown as JobMonitor,
  codingMessage: vi.fn(async () => ({ queued: true, interrupted: true, pending: 0 })),
}));

vi.mock("../store/app", async () => {
  const { create } = await import("zustand");
  const useApp = create(() => ({ token: "t", versions: {}, codingLive: {}, pushToast: () => undefined }));
  const api = {
    codingMonitor: async () => h.monitor,
    codingMessage: h.codingMessage,
    codingLog: async () => [],
    codingPause: async () => ({ paused: true }),
    codingResume: async () => ({ resumed: true }),
    codingCancel: async () => ({ cancelled: true }),
  };
  return { useApp, api };
});

import { JobMonitorPanel } from "./AgentMonitor";

afterEach(cleanup);

const monitor = (over: Partial<JobMonitor>): JobMonitor => ({
  job_id: "j1",
  title: "Aufträge-Ansicht entschlacken",
  status: "running",
  model: "claude-opus-5-5",
  effort: "high",
  branch: "jarvis/j1",
  created_at: "2026-12-09T20:00:00Z",
  finished_at: null,
  elapsed_s: 60,
  snapshot_at: "2026-12-09T20:01:00Z",
  current: { kind: "thinking", label: "Denkt nach" },
  steps: [],
  step_count: 0,
  running_tools: [],
  last_text: "",
  messages: [],
  pending_messages: 0,
  usage: { input_tokens: 1, output_tokens: 1, cache_read_tokens: 0, cache_creation_tokens: 0, total_tokens: 2, cost_usd: null, cost_final: false },
  error: null,
  can_pause: true,
  can_resume: false,
  can_cancel: true,
  can_message: true,
  ...over,
});

describe("JobMonitorPanel", () => {
  it("shows the agent's question with options and sends the pick right away", async () => {
    h.monitor = monitor({ last_text: "Welche Variante?\n\n1. **Eingeklappt**: ruhig\n2. **Offen**: wie bisher" });
    render(<JobMonitorPanel jobId="j1" title="Aufträge-Ansicht entschlacken" branch="jarvis/j1" />);
    expect(await screen.findByText("Rückfrage des Agenten")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Eingeklappt/ }));
    await waitFor(() => expect(h.codingMessage).toHaveBeenCalledWith("j1", "Entscheidung: Eingeklappt", true));
    await waitFor(() => expect(screen.queryByText("Rückfrage des Agenten")).toBeNull());
    // pause and cancel stay reachable, the message field is there while the job runs
    expect(screen.getByRole("button", { name: /Pausieren/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Abbrechen/ })).toBeTruthy();
    expect(screen.getByLabelText("Nachricht an den Agenten")).toBeTruthy();
  });

  it("asks before cancelling and hides the message field once the job is over", async () => {
    h.monitor = monitor({ status: "failed", current: { kind: "done", label: "Fehlgeschlagen" }, error: "Build rot", can_pause: false, can_cancel: false, can_message: false, last_text: "Soll ich weitermachen?" });
    render(<JobMonitorPanel jobId="j1" title="x" branch={null} />);
    expect(await screen.findByText("Build rot")).toBeTruthy();
    expect(screen.queryByLabelText("Nachricht an den Agenten")).toBeNull();
    expect(screen.queryByText("Rückfrage des Agenten")).toBeNull();
    expect(screen.queryByRole("button", { name: /Abbrechen/ })).toBeNull();

    h.monitor = monitor({});
    cleanup();
    render(<JobMonitorPanel jobId="j1" title="x" branch={null} />);
    fireEvent.click(await screen.findByRole("button", { name: /Abbrechen/ }));
    expect(screen.getByRole("dialog", { name: "Job abbrechen?" })).toBeTruthy();
  });
});
