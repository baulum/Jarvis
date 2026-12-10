// The pill under the notch. Presentational: state in, pixels out (wiring in IslandApp.tsx).
//
// Motion: the shape grows out of the notch (or the top edge on Macs without one) on a spring that settles
// almost without overshoot, and shrinks back the same way. Width and height follow the content on the same
// spring, so the pill is interrupted and retargeted from wherever it is (open → close → open mid-flight).
// The content is laid out at its final width and centred, the pill reveals it as it grows (no reflow while
// animating). Reduced motion: a short crossfade, sizes follow on a short tween without spring or blur.
import { AnimatePresence, motion, useReducedMotion, type Transition } from "framer-motion";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { ChatTimeline } from "../components/chat/ChatTimeline";
import { useStickToBottom } from "../hooks/useStickToBottom";
import { buildRows, type ChatThread } from "../lib/timeline";
import { IslandRing } from "./IslandRing";
import { ringMode, type IslandState, type RingMode } from "./machine";
import type { HitRect, IslandGeometry } from "./native";
import { transcriptEvent } from "./transcript";
import { WordReveal } from "./WordReveal";

/** Gap between the notch (menu bar) and the pill. */
const GAP = 8;
const COMPACT_W = 340;
const EXPANDED_W = 540;
const MIN_H = 54;
/** Upper bound of the pill; the conversation scrolls inside. */
export const PILL_MAX_H = 440;
/** newest rows of the conversation shown in the pill */
const ROWS = 14;

const GROW: Transition = { type: "spring", duration: 0.48, bounce: 0.14 };
const SHRINK: Transition = { type: "spring", duration: 0.34, bounce: 0 };
const FADE_IN = { duration: 0.18, ease: [0.23, 1, 0.32, 1] as const };
const FADE_OUT = { duration: 0.14, ease: [0.23, 1, 0.32, 1] as const };

export type IslandViewState = Pick<IslandState, "open" | "phase" | "online" | "muted" | "error" | "transcript" | "recording"> & { toggled?: boolean };

interface Props {
  state: IslandViewState;
  thread: ChatThread | null;
  geometry: IslandGeometry | null;
  /** key that summons Jarvis, for the hint ("Fn", "⌥ Leertaste") */
  keyLabel: string;
  onExitComplete?: () => void;
  /** the logo was pressed (interrupt, end the recording, or start listening) */
  onLogo?: () => void;
  /** where the pill will be (window coordinates): clicks outside go through to the app below */
  onRect?: (rect: HitRect) => void;
}

function headline(mode: RingMode, s: IslandViewState, keyLabel: string): { title: string; sub?: string } {
  switch (mode) {
    case "offline":
      return { title: "Nicht verbunden", sub: "Der Sprachdienst startet mit Jarvis" };
    case "muted":
      return { title: "Mikrofon stumm", sub: "In Jarvis unter Stimme einschalten" };
    case "error":
      return { title: s.error ?? "Etwas ist schiefgegangen" };
    case "listening":
      return { title: "Hört zu", sub: s.toggled ? "Logo tippen zum Senden" : "Loslassen zum Senden" };
    case "thinking":
      return { title: "Denkt nach" };
    case "speaking":
      return { title: "Spricht", sub: `${keyLabel} tippen zum Unterbrechen` };
    default:
      return { title: "Bereit", sub: `${keyLabel} halten zum Sprechen` };
  }
}

export function Island({ state, thread, geometry, keyLabel, onExitComplete, onLogo, onRect }: Props) {
  const reduce = useReducedMotion();
  const mode = ringMode(state);
  const { title, sub } = headline(mode, state, keyLabel);
  const rows = useMemo(() => (thread ? buildRows(thread.events).length : 0), [thread]);
  const said = transcriptEvent(thread, state.transcript);
  const pendingText = state.transcript && !said ? state.transcript : null;
  const waitingForWords = !state.transcript && (state.recording || state.phase === "processing");
  // compact while there is nothing to read: the ring alone shows that Jarvis listens
  const expanded = rows > 0 || Boolean(pendingText);

  const winW = geometry?.width ?? (typeof window !== "undefined" ? window.innerWidth : 640);
  const width = Math.min(expanded ? EXPANDED_W : COMPACT_W, winW - 32);
  const top = (geometry?.top_inset ?? 24) + GAP;
  const closedW = geometry?.notch ? Math.max(120, geometry.notch_width) : 160;
  const closedH = geometry?.notch ? Math.min(32, geometry.top_inset) : 24;

  // natural height of the content, measured at its final width
  const content = useRef<HTMLDivElement>(null);
  const [measured, setMeasured] = useState(MIN_H);
  useLayoutEffect(() => {
    const el = content.current;
    if (!el) return;
    const read = () => setMeasured(Math.ceil(el.getBoundingClientRect().height));
    read();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(read);
    ro.observe(el);
    return () => ro.disconnect();
  }, [state.open, expanded]);
  const height = Math.max(MIN_H, Math.min(PILL_MAX_H, measured));

  useLayoutEffect(() => {
    if (state.open) onRect?.({ x: (winW - width) / 2, y: top, width, height });
  }, [onRect, state.open, winW, width, height, top]);

  const { ref: scrollRef, onScroll } = useStickToBottom<HTMLDivElement>(thread?.events);

  // closed: notch-sized and tucked up into the notch (or behind the top edge), blurred and transparent
  const closed = reduce
    ? { opacity: 0 }
    : { width: closedW, height: closedH, borderRadius: closedH / 2, y: -(closedH + GAP), opacity: 0, filter: "blur(6px)" };
  const shown = reduce
    ? { opacity: 1, width, height, borderRadius: 26 }
    : { width, height, borderRadius: 26, y: 0, opacity: 1, filter: "blur(0px)" };
  const enter: Transition = reduce ? { duration: 0.16 } : { default: GROW, opacity: FADE_IN, filter: FADE_IN };
  const leave: Transition = reduce ? { duration: 0.12 } : { default: SHRINK, opacity: FADE_OUT, filter: FADE_OUT };

  return (
    <div className="island-stage" style={{ paddingTop: top }}>
      <AnimatePresence onExitComplete={onExitComplete}>
        {state.open && (
          <motion.section
            key="pill"
            className="island"
            data-mode={mode}
            aria-label="Jarvis"
            initial={closed}
            animate={{ ...shown, transition: enter }}
            exit={{ ...closed, transition: leave }}
            style={reduce ? { width, height, borderRadius: 26 } : undefined}
          >
            <div ref={content} className="island-content" style={{ width }}>
              <IslandRing mode={mode} onPress={onLogo} />
              <div className="island-body">
                <div className="island-head" role="status" aria-live="polite">
                  <span className={`island-title ${mode === "thinking" ? "shimmer" : ""} ${mode === "error" ? "island-title--error" : ""}`}>{title}</span>
                  {sub && <span className="island-sub">{sub}</span>}
                  <kbd className="island-kbd" title="Escape schließt">esc</kbd>
                </div>
                {expanded && (
                  <div ref={scrollRef} onScroll={onScroll} className="island-scroll">
                    <div className="island-log">
                      {thread && thread.events.length > 0 && <ChatTimeline thread={thread} compact lastRows={ROWS} revealKey={said ? (said.key ?? said.id) : null} />}
                      {pendingText && (
                        <p className="island-pending">
                          <WordReveal text={pendingText} />
                        </p>
                      )}
                      {waitingForWords && (
                        <p className="island-pending island-pending--wait" aria-label={state.recording ? "Sir spricht" : "Wird übertragen"}>
                          <span className="island-dots" aria-hidden>
                            <i />
                            <i />
                            <i />
                          </span>
                        </p>
                      )}
                    </div>
                  </div>
                )}
              </div>
            </div>
          </motion.section>
        )}
      </AnimatePresence>
    </div>
  );
}
