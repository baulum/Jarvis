import { describe, expect, it } from "vitest";
import { answerText, detectQuestion, parseOption } from "./agentQuestion";

describe("detectQuestion", () => {
  it("finds a question with a numbered option list at the end", () => {
    const q = detectQuestion(
      [
        "Ich habe zwei Wege gefunden.",
        "",
        "Welche Datenbank soll ich nehmen?",
        "",
        "1. **Postgres**: robust, schon im Projekt",
        "2. **SQLite** – einfacher, aber ohne RLS",
      ].join("\n"),
    );
    expect(q?.question).toBe("Welche Datenbank soll ich nehmen?");
    expect(q?.options).toEqual([
      { label: "Postgres", detail: "robust, schon im Projekt" },
      { label: "SQLite", detail: "einfacher, aber ohne RLS" },
    ]);
  });

  it("accepts the question after the list and Option A/B lines", () => {
    const q = detectQuestion(["Option A: Tabs oben", "Option B: Seitenleiste", "", "Was ist dir lieber?"].join("\n"));
    expect(q?.question).toBe("Was ist dir lieber?");
    expect(q?.options.map((o) => o.label)).toEqual(["A", "B"]);
    expect(q?.options[0]?.detail).toBe("Tabs oben");
  });

  it("keeps a plain question at the end without options", () => {
    const q = detectQuestion("Build ist grün.\n\nSoll ich gleich nach main mergen?");
    expect(q).toEqual({ question: "Soll ich gleich nach main mergen?", options: [], key: "Soll ich gleich nach main mergen?" });
  });

  it("ignores reports whose question is not at the end and lists without a question", () => {
    expect(detectQuestion("Warum war der Test rot? Ein Tippfehler. Ist behoben, alles grün.")).toBeNull();
    expect(detectQuestion("Erledigt:\n- Liste kompakt\n- Filter in einer Zeile")).toBeNull();
    expect(detectQuestion("Fortschritt?\n- [x] Liste\n- [ ] Filter")).toBeNull();
    expect(detectQuestion("")).toBeNull();
    expect(detectQuestion(null)).toBeNull();
  });

  it("gives every question its own key", () => {
    const a = detectQuestion("Weiter?\n1. Ja\n2. Nein");
    const b = detectQuestion("Weiter?\n1. Ja\n2. Später");
    expect(a?.key).not.toBe(b?.key);
  });
});

describe("parseOption", () => {
  it("splits label and detail and leaves long items whole", () => {
    expect(parseOption("`main` direkt: schneller")).toEqual({ label: "main direkt", detail: "schneller" });
    expect(parseOption("Erst einen PR öffnen und warten, bis die Prüfungen durch sind")).toEqual({
      label: "Erst einen PR öffnen und warten, bis die Prüfungen durch sind",
      detail: "",
    });
  });

  it("builds the answer sent to the agent", () => {
    expect(answerText({ label: "Postgres", detail: "" })).toBe("Entscheidung: Postgres");
  });
});
