import { describe, expect, it } from "vitest";
import { classifyPress, HOLD_THRESHOLD_MS, initialIsland, reduce, shouldCountDown, type IslandEvent, type IslandState } from "./machine";

const online: IslandState = { ...initialIsland, online: true };

/** Runs events in order and collects every effect type. */
function play(start: IslandState, events: IslandEvent[]) {
  let s = start;
  const effects: string[] = [];
  for (const ev of events) {
    const step = reduce(s, ev);
    s = step.state;
    effects.push(...step.effects.map((e) => e.type));
  }
  return { s, effects };
}

const tap: IslandEvent[] = [{ type: "key.down" }, { type: "key.up", durationMs: 120, held: false }];
const hold: IslandEvent[] = [{ type: "key.down" }, { type: "key.hold" }];
const release: IslandEvent = { type: "key.up", durationMs: 900, held: true };

describe("classifyPress", () => {
  it("separates tap and hold at the threshold", () => {
    expect(HOLD_THRESHOLD_MS).toBe(250);
    expect(classifyPress(0, false)).toBe("tap");
    expect(classifyPress(HOLD_THRESHOLD_MS - 1, false)).toBe("tap");
    expect(classifyPress(HOLD_THRESHOLD_MS, false)).toBe("hold"); // the hold signal got lost: still not a tap
    expect(classifyPress(80, true)).toBe("hold"); // the Rust side's verdict wins
  });

  it("ignores chords (Fn + another key)", () => {
    expect(classifyPress(60, false, true)).toBe("ignore");
    expect(classifyPress(900, true, true)).toBe("ignore");
  });
});

describe("tap", () => {
  it("opens the closed pill with the history, without recording", () => {
    const { s, effects } = play(online, tap);
    expect(s.open).toBe(true);
    expect(s.phase).toBe("idle");
    expect(s.recording).toBe(false);
    expect(effects).toEqual(["show", "history"]);
  });

  it("closes the open pill when Jarvis is idle", () => {
    const { s, effects } = play({ ...online, open: true }, tap);
    expect(s.open).toBe(false);
    expect(effects).toEqual([]);
  });

  it("interrupts instead of closing while Jarvis speaks or thinks", () => {
    for (const phase of ["speaking", "processing"] as const) {
      const { s, effects } = play({ ...online, open: true, phase }, tap);
      expect(s.open).toBe(true);
      expect(s.phase).toBe("idle");
      expect(effects).toEqual(["interrupt"]);
    }
  });

  it("does nothing visible on key down alone (no flash for Fn+arrow)", () => {
    const { s, effects } = play(online, [{ type: "key.down" }]);
    expect(s.open).toBe(false);
    expect(s.pressed).toBe(true);
    expect(effects).toEqual([]);
  });
});

describe("hold to talk", () => {
  it("opens, listens while held and hands over on release", () => {
    const held = play(online, hold);
    expect(held.s.open).toBe(true);
    expect(held.s.phase).toBe("listening");
    expect(held.s.recording).toBe(true);
    expect(held.effects).toEqual(["show", "ptt.start"]);

    const done = play(held.s, [release]);
    expect(done.s.phase).toBe("processing");
    expect(done.s.recording).toBe(false);
    expect(done.s.pressed).toBe(false);
    expect(done.effects).toEqual(["ptt.stop"]);
  });

  it("holding on an open pill records without a second show", () => {
    const { effects } = play({ ...online, open: true, phase: "speaking" }, hold);
    expect(effects).toEqual(["ptt.start"]); // the daemon stops the running answer itself
  });

  it("ignores daemon states while the key is held", () => {
    const held = play(online, hold).s;
    const { s } = play(held, [{ type: "voice", state: "idle" }]);
    expect(s.phase).toBe("listening");
  });

  it("a chord before the threshold cancels the press", () => {
    const { s, effects } = play(online, [{ type: "key.down" }, { type: "key.chord" }, { type: "key.hold" }, { type: "key.up", durationMs: 400, held: false, chord: true }]);
    expect(s.open).toBe(false);
    expect(effects).toEqual([]);
  });

  it("fails visibly when the voice daemon is offline or muted", () => {
    const off = play(initialIsland, hold);
    expect(off.s.open).toBe(true);
    expect(off.s.phase).toBe("error");
    expect(off.s.error).toMatch(/nicht verbunden/);
    expect(off.effects).toEqual(["show"]);
    expect(play(off.s, [release]).effects).toEqual([]); // nothing to stop

    const muted = play({ ...online, muted: true }, hold);
    expect(muted.s.error).toMatch(/stumm/);
    expect(muted.effects).not.toContain("ptt.start");
  });
});

describe("daemon states and answers", () => {
  const open = { ...online, open: true };

  it("follows thinking → speaking → done", () => {
    let s = play(open, [{ type: "voice", state: "thinking" }]).s;
    expect(s.phase).toBe("processing");
    s = play(s, [{ type: "voice", state: "speaking" }]).s;
    expect(s.phase).toBe("speaking");
    s = play(s, [{ type: "voice", state: "listening", detail: "Gespräch aktiv" }]).s; // follow-up window
    expect(s.phase).toBe("idle");
  });

  it("flashes red on errors and returns to rest", () => {
    let s = play(open, [{ type: "turn.failed", error: "Zeitüberschreitung" }]).s;
    expect(s.phase).toBe("error");
    expect(s.error).toBe("Zeitüberschreitung");
    s = play(s, [{ type: "error.clear" }]).s;
    expect(s.phase).toBe("idle");
    expect(s.error).toBeNull();
  });

  it("keeps the transcript and the conversation of the turn", () => {
    const { s } = play(open, [{ type: "transcript", sessionId: "s1", text: "Wie wird das Wetter?" }]);
    expect(s.sessionId).toBe("s1");
    expect(s.transcript).toBe("Wie wird das Wetter?");
  });

  it("losing the connection while recording ends the recording", () => {
    const held = play(online, hold).s;
    const { s } = play(held, [{ type: "online", online: false }]);
    expect(s.recording).toBe(false);
    expect(s.phase).toBe("error");
  });
});

describe("closing", () => {
  it("Escape closes and interrupts a running answer", () => {
    const { s, effects } = play({ ...online, open: true, phase: "speaking" }, [{ type: "escape" }]);
    expect(s.open).toBe(false);
    expect(effects).toEqual(["interrupt"]);
  });

  it("Escape while recording stops the recording and the turn", () => {
    const held = play(online, hold).s;
    const { s, effects } = play(held, [{ type: "escape" }]);
    expect(s.open).toBe(false);
    expect(effects).toEqual(["ptt.stop", "interrupt"]);
  });

  it("counts down only when idle, untouched and not hovered", () => {
    const open = { ...online, open: true };
    expect(shouldCountDown(open)).toBe(true);
    expect(shouldCountDown({ ...open, hovered: true })).toBe(false);
    expect(shouldCountDown({ ...open, phase: "speaking" })).toBe(false);
    expect(shouldCountDown({ ...open, pressed: true })).toBe(false);
    expect(shouldCountDown({ ...open, recording: true, phase: "listening" })).toBe(false);
    expect(shouldCountDown(online)).toBe(false);
  });

  it("the timeout closes only a pill that may count down", () => {
    expect(play({ ...online, open: true }, [{ type: "timeout" }]).s.open).toBe(false);
    expect(play({ ...online, open: true, hovered: true }, [{ type: "timeout" }]).s.open).toBe(true);
    expect(play({ ...online, open: true, phase: "speaking" }, [{ type: "timeout" }]).s.open).toBe(true);
  });
});
