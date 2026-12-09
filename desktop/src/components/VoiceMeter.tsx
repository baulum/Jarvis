// Jarvis' voice as a row of bars instead of an orb: every bar follows the real level from the voice daemon.
// idle breathes low, listening follows the mic, speaking follows the output, thinking sends a wave across,
// muted lies flat in amber, offline lies flat and faint. Drawn on canvas, no React re-render per frame.
import { useEffect, useRef } from "react";
import { useBrain } from "../holo/store";

export type VoiceMode = "offline" | "muted" | "idle" | "listening" | "recording" | "thinking" | "speaking";

export function voiceMode(state: string | undefined, connected: boolean, muted: boolean): VoiceMode {
  if (!connected) return "offline";
  if (muted) return "muted";
  switch (state) {
    case "listening":
    case "recording":
    case "thinking":
    case "speaking":
      return state;
    default:
      return "idle";
  }
}

export function VoiceMeter({ mode, bars = 48, className = "" }: { mode: VoiceMode; bars?: number; className?: string }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const modeRef = useRef(mode);
  useEffect(() => {
    modeRef.current = mode;
  }, [mode]);

  useEffect(() => {
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const values = new Float32Array(bars);
    let raf = 0;
    const t0 = performance.now();
    const draw = (now: number) => {
      raf = requestAnimationFrame(draw);
      const el = canvas.current;
      const ctx = el?.getContext("2d");
      if (!el || !ctx) return;
      const dpr = window.devicePixelRatio || 1;
      const w = el.clientWidth * dpr;
      const h = el.clientHeight * dpr;
      if (el.width !== w || el.height !== h) {
        el.width = w;
        el.height = h;
      }
      const m = modeRef.current;
      const lv = useBrain.getState().level;
      const fresh = now - lv.ts < 600;
      const t = (now - t0) / 1000;
      for (let i = 0; i < bars; i++) {
        const x = i / (bars - 1);
        const centre = 1 - Math.abs(x - 0.5) * 1.5; // louder in the middle
        let target: number;
        if (m === "offline" || m === "muted") target = 0.04;
        else if (m === "thinking") target = 0.12 + 0.3 * Math.max(0, Math.sin(x * 9 - t * 5)) * centre;
        else if (m === "listening" || m === "recording" || m === "speaking") {
          const src = m === "speaking" ? lv.output * 2.2 : lv.input * 3.2;
          const amp = fresh ? Math.min(1, src) : 0.05;
          target = 0.06 + amp * centre * (0.55 + 0.45 * Math.sin(i * 1.7 + t * 9));
        } else target = 0.06 + 0.04 * Math.sin(t * 1.6 + x * 3) * centre; // idle: breathing
        values[i] = reduce ? target : values[i]! + (target - values[i]!) * 0.22;
      }
      ctx.clearRect(0, 0, w, h);
      const gap = w / bars;
      const bw = Math.max(2, gap * 0.48);
      ctx.fillStyle = m === "muted" ? "#f2b440" : m === "offline" ? "#5a5a5a" : "#ececec";
      for (let i = 0; i < bars; i++) {
        const bh = Math.max(bw, values[i]! * h * 0.95);
        const x = i * gap + (gap - bw) / 2;
        ctx.globalAlpha = m === "offline" ? 0.6 : 0.35 + Math.min(1, values[i]! * 2.4) * 0.65;
        ctx.beginPath();
        ctx.roundRect(x, (h - bh) / 2, bw, bh, bw / 2);
        ctx.fill();
      }
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [bars]);

  return <canvas ref={canvas} className={className} aria-hidden />;
}
