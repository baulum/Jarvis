// State machine of the voice pill under the notch. Pure: events in, next state plus side effects out.
// The store (./store.ts) runs the effects (voice commands, showing the window, loading the history);
// the components only render the state.
//
// Keys come from the Rust side (src-tauri/src/island.rs), which also owns the hold timer: hidden webviews
// throttle timers, and the pill window is hidden until a press needs it.
//   down  → nothing visible yet (Fn+arrow and other chords must not flash the pill)
//   hold  → still down after HOLD_THRESHOLD_MS: the pill opens and Jarvis listens (push-to-talk)
//   up    → after a hold: transcribe and answer · after a tap: open the pill (history), or close/interrupt it
//   chord → another key while Fn is held: this press is not meant for Jarvis

/** Tap vs. hold. Mirrors `HOLD_THRESHOLD_MS` in src-tauri/src/island.rs (the Rust side fires `hold`). */
export const HOLD_THRESHOLD_MS = 250;
/** Default inactivity before the pill closes by itself (configurable in the settings, 3–60 s). */
export const DEFAULT_AUTO_CLOSE_MS = 8_000;
/** How long an error stays red before the ring returns to rest. */
export const ERROR_FLASH_MS = 1_600;

export type Phase = "idle" | "listening" | "processing" | "speaking" | "error";

export interface IslandState {
  open: boolean;
  phase: Phase;
  /** the key is down right now */
  pressed: boolean;
  /** the current press turned into push-to-talk */
  recording: boolean;
  /** the recording was started by pressing the logo (toggle) instead of holding the key */
  toggled: boolean;
  /** the voice daemon listens for Sir (after the wake word or in the follow-up window) */
  daemonListening: boolean;
  /** the current press is a chord (Fn + another key) and is ignored */
  chord: boolean;
  /** the pill was open when the current press began */
  openAtPress: boolean;
  /** the pointer rests on the pill */
  hovered: boolean;
  /** Core reachable and voice daemon connected */
  online: boolean;
  /** microphone muted in the voice daemon */
  muted: boolean;
  error: string | null;
  /** voice conversation shown in the pill */
  sessionId: string | null;
  /** what Sir said in the current turn (final transcript; the daemon has no partials) */
  transcript: string | null;
  /** bumped on everything Sir or Jarvis does; restarts the inactivity timer */
  activity: number;
}

export type IslandEvent =
  | { type: "key.down" }
  | { type: "key.hold" }
  | { type: "key.up"; durationMs: number; held: boolean; chord?: boolean }
  | { type: "key.chord" }
  | { type: "escape" }
  /** the animated logo was pressed: interrupts Jarvis, ends a recording, or starts one */
  | { type: "logo" }
  | { type: "hover"; hovered: boolean }
  /** voice daemon state from `voice.status` */
  | { type: "voice"; state: string; muted?: boolean; detail?: string | null }
  | { type: "transcript"; sessionId: string; text: string }
  | { type: "turn.failed"; error?: string }
  | { type: "online"; online: boolean }
  /** a voice command or the history failed */
  | { type: "fail"; message: string }
  | { type: "error.clear" }
  /** the inactivity timer ran out */
  | { type: "timeout" };

export type Effect =
  | { type: "show" }
  | { type: "ptt.start" }
  | { type: "ptt.stop" }
  /** stops speech and the agent run (hook for the separate interrupt feature) */
  | { type: "interrupt" }
  | { type: "history" };

export interface Step {
  state: IslandState;
  effects: Effect[];
}

export const initialIsland: IslandState = {
  open: false,
  phase: "idle",
  pressed: false,
  recording: false,
  toggled: false,
  daemonListening: false,
  chord: false,
  openAtPress: false,
  hovered: false,
  online: false,
  muted: false,
  error: null,
  sessionId: null,
  transcript: null,
  activity: 0,
};

export type PressKind = "tap" | "hold" | "ignore";

/**
 * What a finished press was. `held` is the Rust side's verdict (it fired `hold`). A press as long as the
 * threshold is a hold even when that signal got lost: Sir meant to talk, so it must not toggle the pill like a tap.
 */
export function classifyPress(durationMs: number, held: boolean, chord = false, threshold = HOLD_THRESHOLD_MS): PressKind {
  if (chord) return "ignore";
  if (held || durationMs >= threshold) return "hold";
  return "tap";
}

/** What the ring around the logo shows (adds "offline" and "muted" to the phases). */
export type RingMode = "idle" | "listening" | "thinking" | "speaking" | "error" | "offline" | "muted";

export function ringMode(s: Pick<IslandState, "online" | "muted" | "phase">): RingMode {
  if (s.phase === "error") return "error";
  if (!s.online) return "offline";
  if (s.muted) return "muted";
  if (s.phase === "processing") return "thinking";
  return s.phase;
}

/** Jarvis is busy with Sir's request: a tap or Escape interrupts instead of only closing. */
export const isBusy = (p: Phase): boolean => p === "processing" || p === "speaking";

/** The pill counts down to closing only while nothing happens and nobody looks at it. */
export function shouldCountDown(s: IslandState): boolean {
  return s.open && !s.pressed && !s.hovered && !s.recording && (s.phase === "idle" || s.phase === "error");
}

const bump = (s: IslandState): IslandState => ({ ...s, activity: s.activity + 1 });

function openUp(s: IslandState, effects: Effect[]): IslandState {
  if (!s.open) effects.push({ type: "show" });
  return { ...s, open: true };
}

function fail(s: IslandState, message: string): IslandState {
  return bump({ ...s, phase: "error", error: message, recording: false });
}

export function reduce(s: IslandState, ev: IslandEvent): Step {
  const effects: Effect[] = [];
  switch (ev.type) {
    case "key.down":
      return { state: { ...s, pressed: true, chord: false, openAtPress: s.open }, effects };

    case "key.chord":
      return { state: { ...s, chord: true }, effects };

    case "key.hold": {
      if (!s.pressed || s.chord || s.recording) return { state: s, effects };
      let next = openUp(s, effects);
      if (!s.online) return { state: fail(next, "Sprachdienst nicht verbunden"), effects };
      if (s.muted) return { state: fail(next, "Mikrofon ist stummgeschaltet"), effects };
      effects.push({ type: "ptt.start" }); // the daemon also stops any answer still playing
      next = { ...next, phase: "listening", recording: true, toggled: false, transcript: null, error: null };
      return { state: bump(next), effects };
    }

    case "logo": {
      if (!s.open) return { state: s, effects };
      if (s.recording) {
        // second press while Sir speaks: end the recording and process what was said
        effects.push({ type: "ptt.stop" });
        return { state: bump({ ...s, recording: false, toggled: false, phase: "processing" }), effects };
      }
      if (isBusy(s.phase)) {
        // Jarvis thinks or speaks: stop at once, ready for the next thing Sir says
        effects.push({ type: "interrupt" });
        return { state: bump({ ...s, phase: "idle", daemonListening: false }), effects };
      }
      if (s.phase === "error") return { state: bump({ ...s, phase: "idle", error: null }), effects };
      if (!s.online) return { state: fail(s, "Sprachdienst nicht verbunden"), effects };
      if (s.muted) return { state: fail(s, "Mikrofon ist stummgeschaltet"), effects };
      if (s.daemonListening) {
        // the daemon records by pause detection: end it now
        effects.push({ type: "ptt.stop" });
        return { state: bump({ ...s, phase: "processing", daemonListening: false }), effects };
      }
      effects.push({ type: "ptt.start" });
      return { state: bump({ ...s, phase: "listening", recording: true, toggled: true, transcript: null, error: null }), effects };
    }

    case "key.up": {
      const base = { ...s, pressed: false, chord: false };
      const kind = classifyPress(ev.durationMs, ev.held || s.recording, ev.chord || s.chord);
      if (kind === "ignore") return { state: base, effects };
      if (s.recording) {
        effects.push({ type: "ptt.stop" });
        return { state: bump({ ...base, recording: false, phase: "processing" }), effects };
      }
      if (kind === "hold") return { state: base, effects }; // held, but no recording started (offline, muted)
      // tap
      if (!s.openAtPress) {
        const next = openUp(base, effects);
        effects.push({ type: "history" });
        return { state: bump(next), effects };
      }
      if (isBusy(s.phase)) {
        effects.push({ type: "interrupt" });
        return { state: bump({ ...base, phase: "idle" }), effects };
      }
      return { state: { ...base, open: false }, effects };
    }

    case "escape": {
      if (!s.open) return { state: s, effects };
      if (s.recording) effects.push({ type: "ptt.stop" });
      if (s.recording || isBusy(s.phase)) effects.push({ type: "interrupt" });
      const phase: Phase = s.phase === "error" ? "error" : "idle";
      return { state: { ...s, open: false, recording: false, pressed: false, phase }, effects };
    }

    case "hover":
      if (s.hovered === ev.hovered) return { state: s, effects };
      return { state: bump({ ...s, hovered: ev.hovered }), effects };

    case "voice": {
      const muted = ev.muted ?? s.muted;
      if (ev.state === "error") return { state: fail({ ...s, muted }, ev.detail || "Sprachdienst meldet einen Fehler"), effects };
      const daemonListening = ev.state === "listening";
      if (s.recording && !(s.toggled && ["recording", "thinking", "speaking"].includes(ev.state))) {
        return { state: { ...s, muted }, effects }; // the key (or the next logo press) decides while it is recording
      }
      const base = s.recording ? { ...s, recording: false, toggled: false } : s; // the daemon ended the recording itself
      let phase: Phase = base.phase;
      switch (ev.state) {
        case "recording":
        case "thinking":
          phase = "processing";
          break;
        case "speaking":
          phase = "speaking";
          break;
        case "listening": // follow-up window after an answer: Sir may simply keep talking
        case "idle":
        case "muted":
          phase = s.phase === "error" ? "error" : "idle";
          break;
        default:
          break;
      }
      if (base === s && phase === s.phase && muted === s.muted && daemonListening === s.daemonListening) return { state: s, effects };
      return { state: bump({ ...base, phase, muted, daemonListening }), effects };
    }

    case "transcript":
      return { state: bump({ ...s, sessionId: ev.sessionId, transcript: ev.text }), effects };

    case "turn.failed":
      return { state: fail(s, ev.error || "Die Antwort ist fehlgeschlagen"), effects };

    case "online": {
      if (ev.online === s.online) return { state: s, effects };
      const next = { ...s, online: ev.online };
      if (!ev.online && s.recording) return { state: fail(next, "Verbindung verloren"), effects };
      return { state: next, effects };
    }

    case "fail":
      return { state: fail(s, ev.message), effects };

    case "error.clear":
      if (s.phase !== "error") return { state: s, effects };
      return { state: { ...s, phase: "idle", error: null }, effects };

    case "timeout":
      if (!shouldCountDown(s)) return { state: s, effects };
      return { state: { ...s, open: false }, effects };

    default:
      return { state: s, effects };
  }
}
