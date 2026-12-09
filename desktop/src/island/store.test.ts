import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DEFAULT_AUTO_CLOSE_MS, ERROR_FLASH_MS } from "./machine";
import { createIslandStore, type IslandDeps } from "./store";

function setup(overrides: Partial<IslandDeps> = {}) {
  const voiceCommand = vi.fn<IslandDeps["voiceCommand"]>(async () => ({ ok: true }));
  const deps = {
    voiceCommand,
    show: vi.fn(async () => undefined),
    history: vi.fn(async () => "voice-1"),
    onInterrupt: vi.fn(),
    ...overrides,
  };
  const store = createIslandStore(deps);
  store.getState().dispatch({ type: "online", online: true });
  return { deps, voiceCommand, store, d: store.getState().dispatch };
}

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

describe("island store", () => {
  it("hold: ptt_start while held, ptt_stop on release", async () => {
    const { deps, voiceCommand, store, d } = setup();
    d({ type: "key.down" });
    d({ type: "key.hold" });
    d({ type: "key.up", durationMs: 1200, held: true });
    await vi.runOnlyPendingTimersAsync();
    expect(deps.show).toHaveBeenCalledTimes(1);
    expect(voiceCommand.mock.calls.map((c) => c[0])).toEqual(["ptt_start", "ptt_stop"]);
    expect(store.getState().phase).toBe("processing");
  });

  it("tap: shows the newest voice conversation, no voice command", async () => {
    const { deps, store, d } = setup();
    d({ type: "key.down" });
    d({ type: "key.up", durationMs: 90, held: false });
    await vi.advanceTimersByTimeAsync(0); // settle the mocked request
    expect(deps.voiceCommand).not.toHaveBeenCalled();
    expect(deps.history).toHaveBeenCalledWith(null);
    expect(store.getState().sessionId).toBe("voice-1");
  });

  it("closes after the inactivity delay, restarted by activity and held off by hover", () => {
    const { store, d } = setup();
    d({ type: "key.down" });
    d({ type: "key.up", durationMs: 90, held: false });
    vi.advanceTimersByTime(DEFAULT_AUTO_CLOSE_MS - 100);
    d({ type: "hover", hovered: true });
    vi.advanceTimersByTime(DEFAULT_AUTO_CLOSE_MS * 3);
    expect(store.getState().open).toBe(true); // the pointer rests on it
    d({ type: "hover", hovered: false });
    vi.advanceTimersByTime(DEFAULT_AUTO_CLOSE_MS - 1);
    expect(store.getState().open).toBe(true);
    vi.advanceTimersByTime(1);
    expect(store.getState().open).toBe(false);
  });

  it("stays open while Jarvis answers and closes after the answer", () => {
    const { store, d } = setup();
    d({ type: "key.down" });
    d({ type: "key.hold" });
    d({ type: "key.up", durationMs: 800, held: true });
    d({ type: "voice", state: "thinking" });
    d({ type: "voice", state: "speaking" });
    vi.advanceTimersByTime(DEFAULT_AUTO_CLOSE_MS * 4);
    expect(store.getState().open).toBe(true);
    d({ type: "voice", state: "listening" }); // answer done, follow-up window
    vi.advanceTimersByTime(DEFAULT_AUTO_CLOSE_MS);
    expect(store.getState().open).toBe(false);
  });

  it("uses the configured delay", () => {
    const { store, d } = setup();
    store.getState().setAutoCloseMs(3000);
    d({ type: "key.down" });
    d({ type: "key.up", durationMs: 90, held: false });
    vi.advanceTimersByTime(3000);
    expect(store.getState().open).toBe(false);
  });

  it("a failed voice command flashes the error, then the ring returns to rest", async () => {
    const { store, d } = setup({ voiceCommand: vi.fn(async () => Promise.reject(new Error("Core nicht erreichbar."))) });
    d({ type: "key.down" });
    d({ type: "key.hold" });
    await vi.advanceTimersByTimeAsync(0); // settle the mocked request
    expect(store.getState().phase).toBe("error");
    expect(store.getState().error).toContain("Core nicht erreichbar");
    vi.advanceTimersByTime(ERROR_FLASH_MS);
    expect(store.getState().phase).toBe("idle");
  });

  it("interrupting calls the hook and the voice command", () => {
    const { deps, d } = setup();
    d({ type: "key.down" });
    d({ type: "key.up", durationMs: 90, held: false });
    d({ type: "voice", state: "speaking" });
    d({ type: "key.down" });
    d({ type: "key.up", durationMs: 90, held: false });
    expect(deps.onInterrupt).toHaveBeenCalledTimes(1);
    expect(deps.voiceCommand).toHaveBeenCalledWith("interrupt");
  });
});
