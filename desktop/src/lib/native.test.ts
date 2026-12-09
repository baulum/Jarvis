import { describe, expect, it, vi } from "vitest";
import { NOTIFY_OPEN_WINDOW_MS, consumePendingOpen, rememberOpen } from "./native";

describe("open the target of a system notification", () => {
  it("opens the remembered target once when the app comes to the front in time", () => {
    const run = vi.fn();
    rememberOpen(run, 1_000);
    expect(consumePendingOpen(1_000 + 5_000)).toBe(true);
    expect(run).toHaveBeenCalledTimes(1);
    expect(consumePendingOpen(1_000 + 6_000)).toBe(false);
    expect(run).toHaveBeenCalledTimes(1);
  });

  it("forgets targets that are too old and keeps only the newest", () => {
    const old = vi.fn();
    rememberOpen(old, 0);
    expect(consumePendingOpen(NOTIFY_OPEN_WINDOW_MS + 1)).toBe(false);
    expect(old).not.toHaveBeenCalled();

    const first = vi.fn();
    const second = vi.fn();
    rememberOpen(first, 0);
    rememberOpen(second, 10);
    consumePendingOpen(20);
    expect(first).not.toHaveBeenCalled();
    expect(second).toHaveBeenCalledTimes(1);
  });
});
