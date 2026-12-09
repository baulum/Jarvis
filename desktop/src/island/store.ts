// Runs the pill's state machine (./machine.ts): dispatch → reduce → effects and timers.
// IO is injected so the tap/hold flow can be tested with fake timers and without Tauri or the Core.
import { create } from "zustand";
import { DEFAULT_AUTO_CLOSE_MS, ERROR_FLASH_MS, initialIsland, reduce, shouldCountDown, type Effect, type IslandEvent, type IslandState } from "./machine";

export type VoiceAction = "ptt_start" | "ptt_stop" | "interrupt";

export interface IslandDeps {
  /** POST /api/voice/command (existing endpoint; the voice daemon records, transcribes and answers) */
  voiceCommand: (action: VoiceAction) => Promise<unknown>;
  /** makes the window visible (the window is hidden by the pill itself after its exit animation) */
  show: () => Promise<void>;
  /** loads the conversation to show (the newest voice conversation when none is known); returns its id */
  history: (sessionId: string | null) => Promise<string | null>;
  /**
   * Hook for the separate interrupt feature: called whenever the pill interrupts Jarvis (tap or Escape while
   * he thinks or speaks). The voice daemon already stops playback and the agent run on "interrupt".
   */
  onInterrupt?: () => void;
}

export interface IslandStore extends IslandState {
  autoCloseMs: number;
  dispatch: (ev: IslandEvent) => void;
  setAutoCloseMs: (ms: number) => void;
}

const FAIL_TEXT: Record<VoiceAction, string> = {
  ptt_start: "Zuhören konnte nicht starten",
  ptt_stop: "Aufnahme konnte nicht enden",
  interrupt: "Unterbrechen fehlgeschlagen",
};

export function createIslandStore(deps: IslandDeps, autoCloseMs = DEFAULT_AUTO_CLOSE_MS) {
  let closeTimer: ReturnType<typeof setTimeout> | null = null;
  let closeFor: number | null = null; // activity value the running countdown belongs to
  let errorTimer: ReturnType<typeof setTimeout> | null = null;

  const useIsland = create<IslandStore>((set, get) => {
    const run = (effect: Effect) => {
      const failed = (action: VoiceAction) => (e: unknown) =>
        get().dispatch({ type: "fail", message: `${FAIL_TEXT[action]}: ${e instanceof Error ? e.message : String(e)}` });
      switch (effect.type) {
        case "show":
          void deps.show().catch(() => undefined);
          break;
        case "ptt.start":
          void deps.voiceCommand("ptt_start").catch(failed("ptt_start"));
          break;
        case "ptt.stop":
          void deps.voiceCommand("ptt_stop").catch(failed("ptt_stop"));
          break;
        case "interrupt":
          deps.onInterrupt?.();
          void deps.voiceCommand("interrupt").catch(failed("interrupt"));
          break;
        case "history":
          void deps
            .history(get().sessionId)
            .then((sid) => {
              if (sid && !get().sessionId) set({ sessionId: sid });
            })
            .catch(() => undefined); // the pill still works without the earlier conversation
          break;
      }
    };

    const timers = (prev: IslandState, next: IslandStore) => {
      if (next.phase === "error" && (prev.phase !== "error" || prev.error !== next.error)) {
        if (errorTimer) clearTimeout(errorTimer);
        errorTimer = setTimeout(() => {
          errorTimer = null;
          get().dispatch({ type: "error.clear" });
        }, ERROR_FLASH_MS);
      }
      if (shouldCountDown(next)) {
        if (closeFor !== next.activity) {
          if (closeTimer) clearTimeout(closeTimer);
          closeFor = next.activity;
          closeTimer = setTimeout(() => {
            closeTimer = null;
            closeFor = null;
            get().dispatch({ type: "timeout" });
          }, next.autoCloseMs);
        }
      } else if (closeTimer) {
        clearTimeout(closeTimer);
        closeTimer = null;
        closeFor = null;
      }
    };

    return {
      ...initialIsland,
      autoCloseMs,
      dispatch: (ev) => {
        const prev = get();
        const { state, effects } = reduce(prev, ev);
        if (state !== prev) set(state);
        effects.forEach(run);
        timers(prev, get());
      },
      setAutoCloseMs: (ms) => {
        set({ autoCloseMs: ms });
        closeFor = null; // the next check restarts the countdown with the new delay
        timers(get(), get());
      },
    };
  });
  return useIsland;
}

export type IslandHook = ReturnType<typeof createIslandStore>;
