// Questions of a coding agent to Sir, read from its latest text.
// Coding jobs run Claude Code headless: there is no question tool, the agent asks in plain text
// ("Soll ich A oder B nehmen?" plus a list of options). This finds such a question at the end of the
// text so the monitor can show it as a card with one button per option. Pure function, easy to test.

export interface QuestionOption {
  /** what the button says and what is sent back */
  label: string;
  /** explanation after the label ("Option A: Postgres, weil …" → "weil …") */
  detail: string;
}

export interface AgentQuestion {
  /** the question itself (may contain inline Markdown) */
  question: string;
  options: QuestionOption[];
  /** stable identity of this question, to remember that it was answered */
  key: string;
}

const LIST_ITEM = /^\s*(?:\d{1,2}[.)]|[A-Ha-h][.)]|\(\s*(?:\d{1,2}|[A-Ha-h])\s*\)|[-*•+])\s+(.+)$/;
const OPTION_LINE = /^\s*(?:\*\*|__)?(?:Option|Variante|Möglichkeit)\s+([A-Za-z0-9]{1,2})(?:\*\*|__)?\s*[:.)]\s*(?:\*\*|__)?\s*(.+)$/i;
const MAX_OPTIONS = 6;

function stripInline(s: string): string {
  return s
    .replace(/\*\*(.+?)\*\*/g, "$1")
    .replace(/__(.+?)__/g, "$1")
    .replace(/(^|\s)\*(\S.*?)\*(?=\s|$)/g, "$1$2")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/\s+/g, " ")
    .trim();
}

function optionText(line: string): string | null {
  const opt = OPTION_LINE.exec(line);
  if (opt) return `${opt[1]}: ${opt[2]}`;
  const item = LIST_ITEM.exec(line);
  if (!item) return null;
  // task-list checkboxes are progress, not options
  if (/^\[[ xX]\]\s/.test(item[1] ?? "")) return null;
  return item[1] ?? null;
}

/** "**Postgres**: robust" → label "Postgres", detail "robust". Long items stay one label. */
export function parseOption(raw: string): QuestionOption {
  const bold = /^\s*(?:\*\*|__)(.+?)(?:\*\*|__)\s*(?:[:.]|[-–—](?=\s))?\s*(.*)$/.exec(raw);
  if (bold && bold[1]) return { label: stripInline(bold[1]).replace(/[:.]$/, ""), detail: stripInline(bold[2] ?? "") };
  const text = stripInline(raw);
  const split = /^(.{1,60}?)(?::\s|\s[-–—]\s)(.+)$/.exec(text);
  if (split && split[1] && split[2]) return { label: split[1].trim(), detail: split[2].trim() };
  return { label: text, detail: "" };
}

const isQuestion = (line: string) => /\?\s*(?:\*\*|__)?\s*$/.test(line) || /\?\s/.test(line);

/**
 * Question at the end of an agent text, with options when the text lists them.
 * Only the tail counts: a question in the middle of a report is no open question.
 */
export function detectQuestion(text: string | null | undefined): AgentQuestion | null {
  if (!text || !text.includes("?")) return null;
  const lines = text.split("\n").map((l) => l.trimEnd());
  while (lines.length && !lines[lines.length - 1]?.trim()) lines.pop();
  if (!lines.length) return null;

  // up to two lines after the option list ("Was meinst du?")
  let end = lines.length - 1;
  const after: string[] = [];
  while (end >= 0 && after.length < 2 && optionText(lines[end] ?? "") === null) {
    if (lines[end]?.trim()) after.unshift(lines[end] as string);
    end--;
  }

  // the option list itself (blank lines between items are fine)
  const items: string[] = [];
  let i = end;
  while (i >= 0) {
    const line = lines[i] ?? "";
    if (!line.trim()) {
      i--;
      continue;
    }
    const opt = optionText(line);
    if (opt === null) {
      // a continuation line of the item below (indented) belongs to it
      if (/^\s{2,}\S/.test(line) && items.length) {
        i--;
        continue;
      }
      break;
    }
    items.unshift(opt);
    i--;
  }

  if (items.length >= 2 && items.length <= MAX_OPTIONS) {
    const before = lines
      .slice(Math.max(0, i - 2), i + 1)
      .filter((l) => l.trim());
    const question = [...after].reverse().find(isQuestion) ?? [...before].reverse().find(isQuestion);
    if (question) {
      const options = items.map(parseOption).filter((o) => o.label);
      return { question: question.trim(), options, key: `${question.trim()}|${options.map((o) => o.label).join("|")}` };
    }
  }

  // no list: a plain question as the last line
  const last = lines[lines.length - 1]?.trim() ?? "";
  if (isQuestion(last) && /\?\s*(?:\*\*|__)?\s*$/.test(last)) return { question: last, options: [], key: last };
  return null;
}

/** Text sent back to the agent when Sir picks an option. */
export function answerText(option: QuestionOption): string {
  return `Entscheidung: ${option.label}`;
}
