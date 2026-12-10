// Dictation: the voice daemon records and transcribes, the Core forwards the text (`voice.dictation`), and the
// input field that asked for it inserts the text at the cursor. Nothing is sent: the text stays editable.
type Listener = (text: string) => void;
const listeners = new Set<Listener>();

export function onDictation(fn: Listener): () => void {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

export function emitDictation(text: string): void {
  listeners.forEach((fn) => fn(text));
}

/** Puts `text` at the selection of `draft` with sensible spacing; returns the new draft and the caret position. */
export function insertDictation(draft: string, text: string, start = draft.length, end = start): { value: string; caret: number } {
  const clean = text.trim();
  if (!clean) return { value: draft, caret: end };
  const before = draft.slice(0, start);
  const after = draft.slice(end);
  const lead = before && !/\s$/.test(before) ? " " : "";
  const trail = after && !/^[\s.,;:!?]/.test(after) ? " " : "";
  const value = `${before}${lead}${clean}${trail}${after}`;
  return { value, caret: before.length + lead.length + clean.length };
}
