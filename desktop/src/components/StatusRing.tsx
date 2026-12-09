// Linear-style status symbol: one shape per state, so it reads without colour too.
// running: spinning arc (with progress when known) · queued: dashed ring · waiting: amber ring with a dot
// ok: green disc with a check that pops in · error: red disc with a cross · aborted: grey ring with a slash
import { ENTRY_STATUS, type EntryStatus } from "../lib/monitor";

export function StatusRing({
  status,
  progress,
  size = 18,
  label,
  decorative = false,
  still = false,
  className = "",
}: {
  status: EntryStatus;
  /** 0..1 when known; running without it shows an indeterminate arc */
  progress?: number | null;
  size?: number;
  label?: string;
  /** the state is already said in text next to it: hide the symbol from assistive tech */
  decorative?: boolean;
  /** no pop-in: for rows that mount already finished (long lists), the check appears without a bounce */
  still?: boolean;
  className?: string;
}) {
  const pop = still ? undefined : "pop-in";
  const c = size / 2;
  const r = c - 2;
  const len = 2 * Math.PI * r;
  const aria = label ?? ENTRY_STATUS[status].label;
  return (
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${size} ${size}`}
      role={decorative ? undefined : "img"}
      aria-label={decorative ? undefined : aria}
      aria-hidden={decorative || undefined}
      className={`shrink-0 ${className}`}
    >
      {status === "running" && (
        <>
          <circle cx={c} cy={c} r={r} fill="none" stroke="#444" strokeWidth={2} />
          {typeof progress === "number" ? (
            <>
              <circle
                cx={c}
                cy={c}
                r={r}
                fill="none"
                stroke="var(--color-run)"
                strokeWidth={2}
                strokeLinecap="round"
                strokeDasharray={`${Math.max(0.06, Math.min(1, progress)) * len} ${len}`}
                transform={`rotate(-90 ${c} ${c})`}
                style={{ transition: "stroke-dasharray 600ms var(--ease-out-expo)" }}
              />
              <circle cx={c} cy={c} r={r - 3.5} fill="none" stroke="var(--color-run)" strokeWidth={1.5} strokeDasharray={`${len * 0.18} ${len}`} strokeLinecap="round" className="ring-spin" opacity={0.6} />
            </>
          ) : (
            <circle cx={c} cy={c} r={r} fill="none" stroke="var(--color-run)" strokeWidth={2} strokeLinecap="round" strokeDasharray={`${len * 0.32} ${len}`} className="ring-spin" />
          )}
        </>
      )}
      {status === "queued" && <circle cx={c} cy={c} r={r} fill="none" stroke="#7a7a7a" strokeWidth={1.75} strokeDasharray="2.2 2.6" />}
      {(status === "waiting" || status === "paused") && (
        <>
          <circle cx={c} cy={c} r={r} fill="none" stroke="var(--color-ember)" strokeWidth={2} />
          {status === "waiting" ? <circle cx={c} cy={c} r={r * 0.38} fill="var(--color-ember)" /> : (
            <>
              <rect x={c - 3} y={c - 3.2} width={2} height={6.4} rx={0.6} fill="var(--color-ember)" />
              <rect x={c + 1} y={c - 3.2} width={2} height={6.4} rx={0.6} fill="var(--color-ember)" />
            </>
          )}
        </>
      )}
      {status === "ok" && (
        <g className={pop} style={{ transformOrigin: "center", transformBox: "fill-box" }}>
          <circle cx={c} cy={c} r={c - 1} fill="var(--color-ok)" />
          <path d={`M${c - r * 0.45} ${c + 0.2} l${r * 0.3} ${r * 0.3} l${r * 0.6} ${-r * 0.62}`} fill="none" stroke="#10130f" strokeWidth={1.9} strokeLinecap="round" strokeLinejoin="round" />
        </g>
      )}
      {status === "error" && (
        <g className={pop} style={{ transformOrigin: "center", transformBox: "fill-box" }}>
          <circle cx={c} cy={c} r={c - 1} fill="var(--color-alarm)" />
          <path d={`M${c - r * 0.36} ${c - r * 0.36} L${c + r * 0.36} ${c + r * 0.36} M${c + r * 0.36} ${c - r * 0.36} L${c - r * 0.36} ${c + r * 0.36}`} stroke="#1a0f0e" strokeWidth={1.9} strokeLinecap="round" />
        </g>
      )}
      {(status === "aborted" || status === "note") && (
        <>
          <circle cx={c} cy={c} r={r} fill="none" stroke="#7a7a7a" strokeWidth={1.75} />
          {status === "aborted" && <path d={`M${c - r * 0.5} ${c + r * 0.5} L${c + r * 0.5} ${c - r * 0.5}`} stroke="#7a7a7a" strokeWidth={1.75} strokeLinecap="round" />}
        </>
      )}
    </svg>
  );
}
