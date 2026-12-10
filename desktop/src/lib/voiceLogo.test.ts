import { describe, expect, it } from "vitest";
import { insertDictation } from "./dictation";
import { logoAction } from "./voiceLogo";

const base = { online: true, muted: false, state: "idle" as string | undefined };

describe("logoAction", () => {
  it("stops Jarvis while he speaks, thinks or his answer is being prepared", () => {
    for (const state of ["speaking", "thinking", "recording"]) expect(logoAction({ ...base, state })).toBe("interrupt");
    expect(logoAction({ ...base, running: true })).toBe("interrupt");
  });

  it("ends a recording, also one the wake word started (no local flag needed)", () => {
    expect(logoAction({ ...base, state: "listening" })).toBe("stop_listening");
    expect(logoAction({ ...base, localListening: true })).toBe("stop_listening");
  });

  it("starts listening when ready", () => {
    expect(logoAction(base)).toBe("start_listening");
    expect(logoAction({ ...base, state: undefined })).toBe("start_listening");
  });

  it("does nothing offline; muted only blocks starting", () => {
    expect(logoAction({ ...base, online: false })).toBe("none");
    expect(logoAction({ ...base, muted: true })).toBe("none");
    expect(logoAction({ ...base, muted: true, state: "speaking" })).toBe("interrupt");
  });
});

describe("insertDictation", () => {
  it("fills an empty field", () => {
    expect(insertDictation("", " Hallo Welt. ")).toEqual({ value: "Hallo Welt.", caret: 11 });
  });

  it("appends with a space and puts the caret after the new text", () => {
    expect(insertDictation("Bitte", "mach das")).toEqual({ value: "Bitte mach das", caret: 14 });
  });

  it("inserts at the cursor and replaces a selection", () => {
    expect(insertDictation("Anfang Ende", "Mitte", 6, 6).value).toBe("Anfang Mitte Ende");
    expect(insertDictation("a XXX b", "y", 2, 5).value).toBe("a y b");
  });

  it("keeps the draft when nothing was understood", () => {
    expect(insertDictation("Text", "   ")).toEqual({ value: "Text", caret: 4 });
  });
});
