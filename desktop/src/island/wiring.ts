// Glue between the pill's state machine and what already exists in the app: the shared store and REST client,
// the voice daemon commands and the Rust key events. Kept out of IslandApp.tsx so it can be tested on its own.
import { nativeLog } from "../lib/native";
import type { ConnectionState } from "../lib/realtime";
import type { BusEvent, SystemStatus, VoiceState } from "../lib/types";
import { api, useApp } from "../store/app";
import type { IslandEvent } from "./machine";
import { showIsland, type IslandKey } from "./native";
import { createIslandStore } from "./store";

/** Same rule as the voice view: the daemon counts as there while the Core says so or it reported itself. */
export function voiceOnline(connection: ConnectionState, status: SystemStatus | null, voice: VoiceState): boolean {
  if (connection !== "open") return false;
  return status?.components.voice_daemon === "ok" || Boolean(voice.connected && status?.components.voice_daemon !== "offline");
}

export function keyEvent(k: IslandKey): IslandEvent | null {
  switch (k.kind) {
    case "down":
      return { type: "key.down" };
    case "hold":
      return { type: "key.hold" };
    case "up":
      return { type: "key.up", durationMs: k.duration_ms ?? 0, held: Boolean(k.held), chord: Boolean(k.chord) };
    case "chord":
      return { type: "key.chord" };
    case "escape":
      return { type: "escape" };
    default:
      return null;
  }
}

/** The newest voice conversation (or the known one), loaded into the shared store. */
async function loadHistory(sessionId: string | null): Promise<string | null> {
  let sid = sessionId;
  if (!sid) {
    const sessions = await api.sessions(20);
    sid = sessions.find((s) => s.channel === "voice")?.id ?? null;
  }
  if (sid) await useApp.getState().loadThread(sid);
  return sid;
}

export const useIsland = createIslandStore({
  voiceCommand: (action) => api.voiceCommand(action),
  show: async () => {
    void useApp.getState().refreshStatus(); // a daemon that stopped since the last status shows as offline
    await showIsland();
  },
  history: loadHistory,
  onInterrupt: () => nativeLog("pill: interrupt"),
});

export function onBusEvent(ev: BusEvent): void {
  const d = ev.data as Record<string, unknown>;
  const dispatch = useIsland.getState().dispatch;
  if (ev.type === "chat.user" && d.channel === "voice" && typeof d.session_id === "string") {
    dispatch({ type: "transcript", sessionId: d.session_id, text: String(d.text ?? "") });
    const thread = useApp.getState().threads[d.session_id];
    if (!thread?.loaded) void useApp.getState().loadThread(d.session_id).catch(() => undefined);
    return;
  }
  if (ev.type === "chat.event" && d.session_id === useIsland.getState().sessionId) {
    const item = d.event as { kind?: string; data?: { status?: string; error?: string } } | undefined;
    if (item?.kind === "turn" && item.data?.status === "failed") dispatch({ type: "turn.failed", error: item.data.error });
  }
}
