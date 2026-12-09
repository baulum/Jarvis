import { describe, expect, it, vi } from "vitest";
import type { IslandStatus } from "./native";
import { checkIslandPermission, permissionNotice } from "./permission";

const status = (patch: Partial<IslandStatus> = {}, settings: Partial<IslandStatus["settings"]> = {}): IslandStatus => ({
  supported: true,
  input_monitoring: "missing",
  fn_watcher: false,
  fallback_registered: true,
  fallback_error: null,
  fallback_choices: ["Alt+Space"],
  hold_threshold_ms: 250,
  ...patch,
  settings: { fn_enabled: true, fallback_enabled: true, fallback_shortcut: "Alt+Space", auto_close_s: 8, permission_prompted: false, ...settings },
});

describe("Input Monitoring notice", () => {
  it("explains the missing permission and names the fallback key", () => {
    const n = permissionNotice(status());
    expect(n?.title).toContain("Eingabenüberwachung");
    expect(n?.body).toContain("⌥ Leertaste");
    expect(n?.action?.view).toBe("settings");
  });

  it("stays quiet when granted, switched off or not on a Mac", () => {
    expect(permissionNotice(status({ input_monitoring: "granted" }))).toBeNull();
    expect(permissionNotice(status({}, { fn_enabled: false }))).toBeNull();
    expect(permissionNotice(status({ supported: false, input_monitoring: "unsupported" }))).toBeNull();
    expect(permissionNotice(null)).toBeNull();
  });

  it("shows the hint first and asks macOS only once", async () => {
    const calls: string[] = [];
    const push = vi.fn(() => calls.push("hint"));
    const request = vi.fn(async () => {
      calls.push("prompt");
      return false;
    });
    await checkIslandPermission(push, async () => status(), request);
    expect(calls).toEqual(["hint", "prompt"]);
    await checkIslandPermission(push, async () => status(), request); // once per app start
    expect(push).toHaveBeenCalledTimes(1);
  });
});
