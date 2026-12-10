// Root of the pill window (island.html). Wires the state machine to what already exists:
// - keys, hover and screen geometry from the Rust side (island.rs),
// - the Core over the same store and WebSocket as the main window (useApp, startRealtime),
// - push-to-talk, transcription, the answer and its speech through the voice daemon (POST /api/voice/command
//   ptt_start / ptt_stop / interrupt → the daemon records, whisper transcribes, the Core answers, TTS speaks),
// - the conversation from the timeline the chat view uses (chat.* events, GET /api/sessions/{id}/events).
import { useCallback, useEffect, useState } from "react";
import { loadConnection } from "../lib/connection";
import { nativeLog } from "../lib/native";
import { startRealtime, useApp } from "../store/app";
import { Island } from "./Island";
import {
  hideIsland,
  islandGeometry,
  islandStatus,
  onIslandGeometry,
  onIslandHover,
  onIslandKey,
  onIslandSettings,
  reportHitRect,
  shortcutLabel,
  type IslandGeometry,
  type IslandSettings,
} from "./native";
import { keyEvent, onBusEvent, useIsland, voiceOnline } from "./wiring";

export function IslandApp() {
  const state = useIsland();
  const thread = useApp((s) => (state.sessionId ? (s.threads[state.sessionId] ?? null) : null));
  const [geometry, setGeometry] = useState<IslandGeometry | null>(null);
  const [settings, setSettings] = useState<IslandSettings | null>(null);

  useEffect(() => {
    const dispatch = useIsland.getState().dispatch;
    loadConnection()
      .then((c) => {
        useApp.getState().setConnection(c);
        startRealtime({ logs: false, checkBuild: false, onEvent: onBusEvent });
        void useApp.getState().refreshStatus();
      })
      .catch((e: unknown) => nativeLog(`pill: no core connection (${e instanceof Error ? e.message : String(e)})`));

    // daemon state and connectivity come through the shared store
    const sync = () => {
      const st = useApp.getState();
      dispatch({ type: "online", online: voiceOnline(st.connection, st.status, st.voice) });
      if (st.voice.state) dispatch({ type: "voice", state: st.voice.state, muted: Boolean(st.voice.muted), detail: st.voice.detail ?? null });
    };
    const unsubscribe = useApp.subscribe((st, prev) => {
      if (st.voice !== prev.voice || st.status !== prev.status || st.connection !== prev.connection) sync();
    });

    void islandGeometry().then((g) => g && setGeometry(g));
    void islandStatus().then((s) => {
      if (!s) return;
      setSettings(s.settings);
      useIsland.getState().setAutoCloseMs(s.settings.auto_close_s * 1000);
    });
    const unlisten = [
      onIslandKey((k) => {
        const ev = keyEvent(k);
        if (ev) dispatch(ev);
      }),
      onIslandHover((hovered) => dispatch({ type: "hover", hovered })),
      onIslandGeometry(setGeometry),
      onIslandSettings((s) => {
        setSettings(s);
        useIsland.getState().setAutoCloseMs(s.auto_close_s * 1000);
      }),
    ];
    // the window is never focused on purpose; Escape normally arrives from the Rust side
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") dispatch({ type: "escape" });
    };
    window.addEventListener("keydown", onKey);
    return () => {
      unsubscribe();
      unlisten.forEach((p) => void p.then((u) => u()));
      window.removeEventListener("keydown", onKey);
    };
  }, []);

  const onExitComplete = useCallback(() => {
    if (!useIsland.getState().open) void hideIsland();
  }, []);

  const onLogo = useCallback(() => useIsland.getState().dispatch({ type: "logo" }), []);

  const keyLabel = settings && !settings.fn_enabled && settings.fallback_enabled ? shortcutLabel(settings.fallback_shortcut) : "Fn";

  return <Island state={state} thread={thread} geometry={geometry} keyLabel={keyLabel} onExitComplete={onExitComplete} onLogo={onLogo} onRect={reportHitRect} />;
}
