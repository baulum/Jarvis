// @vitest-environment jsdom
// The pill: headline per state, the conversation with tool calls in their real place (same rows as the chat),
// Sir's fresh transcript fading in word by word, and the rectangle that catches clicks.
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

vi.mock("../store/app", async () => {
  const { create } = await import("zustand");
  const useApp = create(() => ({ toggleCheck: vi.fn(), pushToast: vi.fn(), threads: {} }));
  return { useApp, api: {}, startRealtime: vi.fn() };
});

import type { ChatThread, TimelineEvent } from "../lib/timeline";
import { Island, type IslandViewState } from "./Island";
import { transcriptEvent } from "./transcript";
import { keyEvent, voiceOnline } from "./wiring";
import type { IslandGeometry } from "./native";

beforeAll(() => {
  window.matchMedia ??= ((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    addListener: () => undefined,
    removeListener: () => undefined,
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
});
afterEach(cleanup);

const item = (id: string, seq: number, kind: TimelineEvent["kind"], data: Record<string, unknown>, turn: string | null = "t1"): TimelineEvent =>
  ({ id, key: id, session_id: "v1", turn_id: turn, seq, ts: 1_700_000_000_000 + seq * 1000, kind, data }) as unknown as TimelineEvent;
const thread = (events: TimelineEvent[], running = false): ChatThread => ({ sessionId: "v1", events, running, hasMore: false, loaded: true });

const geometry: IslandGeometry = { notch: true, notch_width: 188, top_inset: 38, width: 640, height: 538, x: 436 };
const base: IslandViewState = { open: true, phase: "idle", online: true, muted: false, error: null, transcript: null, recording: false };

describe("Island", () => {
  it("renders nothing while closed", () => {
    const { container } = render(<Island state={{ ...base, open: false }} thread={null} geometry={geometry} keyLabel="Fn" />);
    expect(container.querySelector(".island")).toBeNull();
  });

  it("says what Jarvis does, with a shape-carrying ring per state", () => {
    const { rerender } = render(<Island state={base} thread={null} geometry={geometry} keyLabel="Fn" />);
    expect(screen.getByRole("status").textContent).toContain("Bereit");
    expect(screen.getByText("Fn halten zum Sprechen")).toBeTruthy();
    expect(screen.getByRole("img", { name: "Bereit" })).toBeTruthy();

    rerender(<Island state={{ ...base, phase: "listening", recording: true }} thread={null} geometry={geometry} keyLabel="Fn" />);
    expect(screen.getByRole("img", { name: "Hört zu" }).getAttribute("data-mode")).toBe("listening");
    expect(screen.getByText("Loslassen zum Senden")).toBeTruthy();
    expect(screen.queryByLabelText("Sir spricht")).toBeNull(); // nothing to read yet: the pill stays compact

    rerender(<Island state={{ ...base, online: false }} thread={null} geometry={geometry} keyLabel="⌥ Leertaste" />);
    expect(screen.getByRole("img", { name: "Nicht verbunden" }).getAttribute("data-mode")).toBe("offline");

    rerender(<Island state={{ ...base, phase: "error", error: "Zuhören konnte nicht starten" }} thread={null} geometry={geometry} keyLabel="Fn" />);
    expect(screen.getByRole("status").textContent).toContain("Zuhören konnte nicht starten");
    expect(screen.getByRole("img", { name: "Fehler" })).toBeTruthy();

    rerender(<Island state={{ ...base, phase: "speaking" }} thread={null} geometry={geometry} keyLabel="Fn" />);
    expect(screen.getByText("Fn tippen zum Unterbrechen")).toBeTruthy();
  });

  it("shows the conversation chronologically with tool calls in place and their status", () => {
    const t = thread(
      [
        item("u0", 1, "message", { role: "user", text: "Vorhin", status: "done" }, null),
        item("a0", 2, "message", { role: "assistant", text: "Erledigt, Sir.", status: "done" }, "t0"),
        item("u1", 3, "message", { role: "user", text: "Wie wird das Wetter in Berlin?", status: "done" }, null),
        item("turn", 4, "turn", { status: "running" }),
        item("tool-a", 5, "tool", { name: "weather_lookup", status: "ok", started_ts: 1000, ended_ts: 1600, duration_ms: 600, input: "{\"city\":\"Berlin\"}", result: "12 Grad" }),
        item("m1", 6, "message", { role: "assistant", text: "Ich prüfe noch den Kalender.", status: "done" }),
        item("tool-b", 7, "tool", { name: "calendar_list", status: "running", started_ts: 1700 }),
        item("tool-c", 8, "tool", { name: "maps_route", status: "failed", started_ts: 1750, ended_ts: 1900, error: "Kein Netz" }),
      ],
      true,
    );
    const { container } = render(
      <Island state={{ ...base, phase: "processing", transcript: "Wie wird das Wetter in Berlin?" }} thread={t} geometry={geometry} keyLabel="Fn" />,
    );
    const text = container.querySelector(".island-log")?.textContent ?? "";
    const order = ["Vorhin", "Erledigt, Sir.", "Wie wird das Wetter in Berlin?", "weather_lookup", "Ich prüfe noch den Kalender.", "calendar_list", "maps_route"];
    const positions = order.map((s) => text.indexOf(s));
    expect(positions.every((p) => p >= 0)).toBe(true);
    expect([...positions].sort((a, b) => a - b)).toEqual(positions);

    const toolButton = (name: string) => screen.getByText(name).closest("button") as HTMLButtonElement;
    expect(toolButton("weather_lookup").title).toBe("weather_lookup: erfolgreich");
    expect(toolButton("calendar_list").title).toBe("calendar_list: läuft");
    expect(toolButton("maps_route").title).toBe("maps_route: fehlgeschlagen");
    expect(screen.getByText("Kein Netz")).toBeTruthy(); // a failed call shows its error collapsed
    expect(screen.getAllByText("parallel").length).toBeGreaterThan(0); // calendar_list and maps_route overlap

    // Sir's words of this turn fade in one by one, the older message does not
    const reveal = container.querySelector(".island-words");
    expect(reveal?.getAttribute("aria-label")).toBe("Wie wird das Wetter in Berlin?");
    expect(reveal?.querySelectorAll(".island-word")).toHaveLength(6);
    expect(container.querySelectorAll(".island-words")).toHaveLength(1);
    expect(screen.queryByLabelText("Wird übertragen")).toBeNull(); // the transcript is there
  });

  it("with a conversation shown, a slot waits for Sir's words while he speaks", () => {
    const t = thread([item("u0", 1, "message", { role: "user", text: "Vorhin", status: "done" }, null)]);
    render(<Island state={{ ...base, phase: "listening", recording: true }} thread={t} geometry={geometry} keyLabel="Fn" />);
    expect(screen.getByLabelText("Sir spricht")).toBeTruthy();
  });

  it("shows the transcript before the conversation has it", () => {
    const { container } = render(
      <Island state={{ ...base, phase: "processing", transcript: "Licht aus" }} thread={thread([])} geometry={geometry} keyLabel="Fn" />,
    );
    expect(container.querySelector(".island-pending .island-words")?.getAttribute("aria-label")).toBe("Licht aus");
  });

  it("reports the pill's rectangle, centred under the notch", () => {
    const onRect = vi.fn();
    render(<Island state={base} thread={null} geometry={geometry} keyLabel="Fn" onRect={onRect} />);
    const rect = onRect.mock.calls.at(-1)?.[0] as { x: number; y: number; width: number; height: number };
    expect(rect.y).toBe(38 + 8);
    expect(rect.x * 2 + rect.width).toBe(640);
    expect(rect.height).toBeGreaterThanOrEqual(54);
  });
});

describe("transcriptEvent", () => {
  it("matches only the newest message from Sir", () => {
    const t = thread([
      item("u1", 1, "message", { role: "user", text: "Hallo", status: "done" }, null),
      item("u2", 2, "message", { role: "user", text: "Wie spät ist es?", status: "done" }, null),
    ]);
    expect(transcriptEvent(t, " Wie spät ist es? ")?.id).toBe("u2");
    expect(transcriptEvent(t, "Hallo")).toBeNull();
    expect(transcriptEvent(null, "Hallo")).toBeNull();
  });
});

describe("wiring", () => {
  it("maps Rust key events onto the machine", () => {
    expect(keyEvent({ kind: "up", source: "fn", duration_ms: 120, held: false, chord: false })).toEqual({
      type: "key.up",
      durationMs: 120,
      held: false,
      chord: false,
    });
    expect(keyEvent({ kind: "hold", source: "fallback" })).toEqual({ type: "key.hold" });
    expect(keyEvent({ kind: "escape", source: "fn" })).toEqual({ type: "escape" });
  });

  it("counts the voice daemon as online like the voice view does", () => {
    const status = { components: { voice_daemon: "ok" } } as never;
    expect(voiceOnline("open", status, {})).toBe(true);
    expect(voiceOnline("reconnecting", status, {})).toBe(false);
    expect(voiceOnline("open", { components: { voice_daemon: "offline" } } as never, { connected: true })).toBe(false);
    expect(voiceOnline("open", null, { connected: true })).toBe(true);
  });
});

describe("Island logo", () => {
  it("is a button that reports the press, and says what the press does", () => {
    const onLogo = vi.fn();
    render(<Island state={{ ...base, phase: "speaking" }} thread={null} geometry={geometry} keyLabel="Fn" onLogo={onLogo} />);
    const logo = screen.getByRole("button", { name: /Spricht: Sprachausgabe stoppen/ });
    fireEvent.click(logo);
    expect(onLogo).toHaveBeenCalledTimes(1);
  });

  it("stays a plain image without a handler", () => {
    render(<Island state={base} thread={null} geometry={geometry} keyLabel="Fn" />);
    expect(screen.queryByRole("button", { name: /Bereit/ })).toBeNull();
    expect(screen.getByRole("img", { name: "Bereit" })).toBeTruthy();
  });
});
