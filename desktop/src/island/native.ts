// Bridge to the pill's Rust side (src-tauri/src/island.rs). Everything degrades to "not available" outside
// the desktop app, so the settings card and tests run in a plain browser too.
import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import { inTauri } from "../lib/native";

export interface IslandSettings {
  fn_enabled: boolean;
  fallback_enabled: boolean;
  /** one of IslandStatus.fallback_choices, e.g. "Alt+Space" */
  fallback_shortcut: string;
  auto_close_s: number;
  permission_prompted: boolean;
}

export interface IslandStatus {
  supported: boolean;
  input_monitoring: "granted" | "missing" | "unsupported";
  fn_watcher: boolean;
  fallback_registered: boolean;
  fallback_error: string | null;
  fallback_choices: string[];
  hold_threshold_ms: number;
  settings: IslandSettings;
}

export interface IslandGeometry {
  notch: boolean;
  notch_width: number;
  top_inset: number;
  width: number;
  height: number;
  x: number;
}

export interface IslandKey {
  kind: "down" | "hold" | "up" | "chord" | "escape";
  source: "fn" | "fallback";
  duration_ms?: number;
  held?: boolean;
  chord?: boolean;
}

export interface HitRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

/** "Alt+Space" → "⌥ Leertaste" (labels as macOS prints them). */
export function shortcutLabel(key: string): string {
  const names: Record<string, string> = { Alt: "⌥", Control: "⌃", Shift: "⇧", Super: "⌘", Space: "Leertaste" };
  const parts = key.split("+").map((p) => names[p] ?? p);
  const mods = parts.slice(0, -1).join("");
  return mods ? `${mods} ${parts[parts.length - 1]}` : parts.join("");
}

export const islandStatus = (): Promise<IslandStatus | null> =>
  inTauri() ? invoke<IslandStatus>("island_status").catch(() => null) : Promise.resolve(null);

export const saveIslandSettings = (settings: IslandSettings): Promise<IslandStatus> => invoke<IslandStatus>("island_settings_set", { settings });

export const requestInputMonitoring = (): Promise<boolean> => invoke<boolean>("island_request_permission");

export const openSystemSettings = (page: "input" | "keyboard"): Promise<void> => invoke("island_open_system_settings", { page });

export const islandGeometry = (): Promise<IslandGeometry | null> =>
  inTauri() ? invoke<IslandGeometry | null>("island_geometry").catch(() => null) : Promise.resolve(null);

export const showIsland = (): Promise<void> => (inTauri() ? invoke("island_show") : Promise.resolve());

export const hideIsland = (): Promise<void> => (inTauri() ? invoke("island_hide") : Promise.resolve());

export function reportHitRect(rect: HitRect): void {
  if (inTauri()) void invoke("island_hit_rect", { rect }).catch(() => undefined);
}

function on<T>(event: string, cb: (payload: T) => void): Promise<UnlistenFn> {
  if (!inTauri()) return Promise.resolve(() => undefined);
  return listen<T>(event, (e) => cb(e.payload));
}

export const onIslandKey = (cb: (k: IslandKey) => void) => on<IslandKey>("island-key", cb);
export const onIslandHover = (cb: (hover: boolean) => void) => on<boolean>("island-hover", cb);
export const onIslandGeometry = (cb: (g: IslandGeometry) => void) => on<IslandGeometry>("island-geometry", cb);
export const onIslandSettings = (cb: (s: IslandSettings) => void) => on<IslandSettings>("island-settings", cb);
