// Sir's words fade in one after another (opacity + a little blur; reduced motion: opacity only).
// Words that were already shown keep their place and do not animate again when the text grows (partial
// transcripts would append, so the key is the word's position).
const WORD_STAGGER_MS = 28;
const MAX_DELAY_MS = 560;

export function WordReveal({ text, className = "" }: { text: string; className?: string }) {
  const words = text.split(/\s+/).filter(Boolean);
  return (
    <span className={`island-words ${className}`} aria-label={text}>
      {words.map((w, i) => (
        <span key={i} aria-hidden className="island-word" style={{ animationDelay: `${Math.min(i * WORD_STAGGER_MS, MAX_DELAY_MS)}ms` }}>
          {w}
          {i < words.length - 1 ? " " : ""}
        </span>
      ))}
    </span>
  );
}
