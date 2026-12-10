// Jarvis' mark inside a ring that says what he is doing. Shape carries the state as much as colour does:
// idle breathes slowly · listening swells with the microphone · thinking spins segments · speaking swells with
// the voice output · error flashes red once · offline/muted lie dashed and dim.
// The live levels (voice.level, ~12 Hz from the voice daemon) are read imperatively in one rAF loop, so the
// ring never re-renders React per frame.
import { useReducedMotion } from "framer-motion";
import { useEffect, useRef } from "react";
import { useBrain } from "../holo/store";
import type { RingMode } from "./machine";

const LABEL: Record<RingMode, string> = {
  idle: "Bereit",
  listening: "Hört zu",
  thinking: "Denkt nach",
  speaking: "Spricht",
  error: "Fehler",
  offline: "Nicht verbunden",
  muted: "Mikrofon stumm",
};

/** Twelve segments around a core: the old app icon's figure, flat and in ink instead of cyan glow. */
export function JarvisMark({ size = 20 }: { size?: number }) {
  const c = 12;
  const segments = Array.from({ length: 12 }, (_, i) => {
    const a0 = ((i * 30 + 3 - 90) * Math.PI) / 180;
    const a1 = ((i * 30 + 27 - 90) * Math.PI) / 180;
    const p = (r: number, a: number) => `${(c + r * Math.cos(a)).toFixed(2)} ${(c + r * Math.sin(a)).toFixed(2)}`;
    return `M${p(11, a0)} A11 11 0 0 1 ${p(11, a1)} L${p(7.6, a1)} A7.6 7.6 0 0 0 ${p(7.6, a0)} Z`;
  });
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden className="island-mark">
      {segments.map((d) => (
        <path key={d} d={d} fill="currentColor" opacity={0.72} />
      ))}
      <circle cx={c} cy={c} r={5} fill="currentColor" />
    </svg>
  );
}

/** What a press on the logo does in each mode (the tooltip and the screen reader say it). */
const PRESS_LABEL: Record<RingMode, string> = {
  idle: "Zuhören starten",
  listening: "Aufnahme beenden und senden",
  thinking: "Abbrechen",
  speaking: "Sprachausgabe stoppen",
  error: "Meldung schließen",
  offline: "Nicht verbunden",
  muted: "Mikrofon ist stumm",
};

export function IslandRing({ mode, size = 38, onPress }: { mode: RingMode; size?: number; onPress?: () => void }) {
  const ring = useRef<SVGGElement>(null);
  const halo = useRef<SVGCircleElement>(null);
  const reduce = useReducedMotion();
  const live = mode === "listening" || mode === "speaking";

  useEffect(() => {
    const g = ring.current;
    const h = halo.current;
    if (!g || !h) return;
    if (!live || reduce) {
      g.style.transform = "";
      h.style.opacity = "0";
      h.style.transform = "";
      return;
    }
    let raf = 0;
    let v = 0;
    const tick = () => {
      raf = requestAnimationFrame(tick);
      const lv = useBrain.getState().level;
      const fresh = performance.now() - lv.ts < 600;
      const target = fresh ? Math.min(1, mode === "speaking" ? lv.output * 2.2 : lv.input * 3.2) : 0;
      v += (target - v) * 0.25; // ~12 Hz input smoothed to 60 fps
      g.style.transform = `scale(${(1 + v * 0.09).toFixed(4)})`;
      h.style.opacity = (v * 0.5).toFixed(3);
      h.style.transform = `scale(${(1 + v * 0.22).toFixed(4)})`;
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [live, mode, reduce]);

  const c = 20;
  const r = 17;
  const len = 2 * Math.PI * r;
  const dash = mode === "thinking" ? `${(len / 8) * 0.62} ${(len / 8) * 0.38}` : mode === "offline" || mode === "muted" ? "2.4 3.2" : undefined;
  const body = (
    <>
      <svg width={size} height={size} viewBox="0 0 40 40" aria-hidden>
        <circle ref={halo} className="island-ring__halo" cx={c} cy={c} r={r} />
        <g ref={ring} className="island-ring__main">
          <circle className="island-ring__track" cx={c} cy={c} r={r} />
          <circle key={mode} className="island-ring__stroke" cx={c} cy={c} r={r} strokeDasharray={dash} />
        </g>
      </svg>
      <span className="island-ring__mark">
        <JarvisMark size={Math.round(size * 0.58)} />
      </span>
    </>
  );
  if (!onPress) {
    return (
      <span className="island-ring" data-mode={mode} style={{ width: size, height: size }} role="img" aria-label={LABEL[mode]}>
        {body}
      </span>
    );
  }
  return (
    <button
      type="button"
      className="island-ring island-ring--press"
      data-mode={mode}
      style={{ width: size, height: size }}
      onClick={onPress}
      aria-label={`${LABEL[mode]}: ${PRESS_LABEL[mode]}`}
      title={PRESS_LABEL[mode]}
    >
      {body}
    </button>
  );
}
