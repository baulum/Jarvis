// Start: ChatGPT's empty page turned into a situation report. The question and the composer in the middle,
// right below what waits for Sir, what runs now and what got done today. Rows slide in and out as work moves.
import { AnimatePresence, motion } from "framer-motion";
import { ArrowRight, Check, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Composer, type ComposerHandle } from "../components/chat/Composer";
import { StatusRing } from "../components/StatusRing";
import { RiskBadge } from "../components/ui";
import { useBrain } from "../holo/store";
import { useNow } from "../hooks/useNow";
import { useWork, type WorkItem } from "../hooks/useWork";
import { statusLabel } from "../lib/format";
import type { Approval } from "../lib/types";
import { api, useApp } from "../store/app";

const ease = [0.16, 1, 0.3, 1] as const;

/** 18:27 for today, "gestern 18:27" otherwise. */
function hm(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  const t = d.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
  const today = new Date();
  if (d.toDateString() === today.toDateString()) return t;
  return `${d.toLocaleDateString("de-DE", { day: "numeric", month: "numeric" })} ${t}`;
}

function elapsed(fromIso: string, now: number): string {
  const s = Math.max(0, Math.round((now - Date.parse(fromIso)) / 1000));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  return `${h} h ${m % 60} min`;
}

/** Tiny live mic level next to the readiness line: Sir sees that Jarvis actually hears. */
function MicLevel({ active }: { active: boolean }) {
  const bars = useRef<(HTMLSpanElement | null)[]>([]);
  useEffect(() => {
    if (!active) return;
    let raf = 0;
    const tick = () => {
      raf = requestAnimationFrame(tick);
      const lv = useBrain.getState().level;
      const fresh = performance.now() - lv.ts < 600;
      const v = fresh ? Math.min(1, lv.input * 4) : 0;
      bars.current.forEach((b, i) => {
        if (b) b.style.transform = `scaleY(${0.25 + v * [0.7, 1, 0.55][i]! + (fresh ? 0 : 0.05)})`;
      });
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [active]);
  return (
    <span className="flex h-3 items-center gap-[2px]" aria-hidden>
      {[0, 1, 2].map((i) => (
        <span key={i} ref={(el) => void (bars.current[i] = el)} className={`h-3 w-[2px] origin-center rounded-full transition-transform duration-75 ${active ? "bg-ok" : "bg-ink-faint"}`} style={{ transform: "scaleY(0.3)" }} />
      ))}
    </span>
  );
}

function Readiness() {
  const voice = useApp((s) => s.voice);
  const connection = useApp((s) => s.connection);
  const ks = useApp((s) => s.status?.kill_switch?.engaged);
  let text: string;
  let live = false;
  if (connection !== "open") text = "Keine Verbindung zum Core";
  else if (ks) text = "Not-Aus aktiv, Jarvis führt nichts aus";
  else if (!voice.connected) text = "Bereit · Sprachdienst nicht verbunden";
  else if (voice.muted) text = "Bereit · Mikrofon stumm";
  else {
    live = true;
    text = voice.wake_word === false ? "Bereit · Mikrofon an" : "Bereit · hört auf „Hey Jarvis“";
  }
  return (
    <motion.p initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.25 }} className="mt-3 flex items-center justify-center gap-2 text-[0.8125rem] text-ink-faint">
      <MicLevel active={live} />
      {text}
    </motion.p>
  );
}

function Row({ children, onClick, tone }: { children: React.ReactNode; onClick?: () => void; tone?: "wait" }) {
  return (
    <motion.li
      layout
      initial={{ opacity: 0, y: -8 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, x: 24, transition: { duration: 0.18 } }}
      transition={{ type: "spring", stiffness: 420, damping: 36 }}
      className="border-t border-seam first:border-t-0"
    >
      <div
        role={onClick ? "button" : undefined}
        tabIndex={onClick ? 0 : undefined}
        onClick={onClick}
        onKeyDown={(e) => onClick && (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onClick())}
        className={`group flex min-h-[54px] items-center gap-3 px-4 py-2.5 transition-colors ${onClick ? "hover:bg-plate-hi/60" : ""} ${tone === "wait" ? "bg-ember-deep/20" : ""}`}
      >
        {children}
      </div>
    </motion.li>
  );
}

function ApprovalRow({ a }: { a: Approval }) {
  const pushToast = useApp((s) => s.pushToast);
  const refresh = useApp((s) => s.refreshApprovals);
  const setView = useApp((s) => s.setView);
  const [busy, setBusy] = useState<"yes" | "no" | null>(null);
  async function decide(approve: boolean) {
    setBusy(approve ? "yes" : "no");
    try {
      const r = await api.decideApproval(a.id, approve);
      pushToast({ tone: r.status === "failed" ? "bad" : "ok", title: approve ? (r.status === "executed" ? "Freigegeben und ausgeführt" : `Freigabe: ${statusLabel(r.status)}`) : "Abgelehnt", body: a.summary });
      await refresh();
    } catch (e) {
      pushToast({ tone: "bad", title: "Entscheidung fehlgeschlagen", body: (e as Error).message });
    } finally {
      setBusy(null);
    }
  }
  return (
    <Row tone="wait">
      <span className="wait-dot mx-[5px]" aria-label="Wartet auf dich" />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium text-ink">{a.summary}</p>
        <p className="mt-0.5 flex items-center gap-2 truncate text-[0.8125rem] text-ink-dim">
          <RiskBadge risk={a.risk} />
          <span className="truncate">{a.tool} · {hm(a.created_at)}</span>
        </p>
      </div>
      <button type="button" onClick={() => setView("approvals")} className="h-8 rounded-full px-3 text-[0.8125rem] text-ink-dim hover:bg-plate-hi hover:text-ink">
        Details
      </button>
      <button type="button" disabled={busy !== null} onClick={() => void decide(false)} className="flex h-8 items-center gap-1.5 rounded-full px-3 text-[0.8125rem] text-ink shadow-[inset_0_0_0_1px_rgba(255,255,255,0.2)] transition-transform hover:bg-plate-hi active:scale-95 disabled:opacity-40">
        <X className="size-3.5" /> Ablehnen
      </button>
      <button type="button" disabled={busy !== null} onClick={() => void decide(true)} className="flex h-8 items-center gap-1.5 rounded-full bg-arc px-3 text-[0.8125rem] font-medium text-void transition-transform hover:bg-white active:scale-95 disabled:opacity-40">
        <Check className="size-3.5" /> Freigeben
      </button>
    </Row>
  );
}

function WorkRow({ w, now }: { w: WorkItem; now: number }) {
  const openTarget = useApp((s) => s.openTarget);
  const running = w.status === "running";
  return (
    <Row onClick={() => openTarget(w.target)}>
      <StatusRing status={w.status} progress={w.progress} size={18} />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium text-ink">{w.title}</p>
        <p className={`mt-0.5 truncate text-[0.8125rem] ${w.status === "error" ? "text-alarm" : "text-ink-dim"}`}>
          {running ? <span className="shimmer">{w.detail}</span> : w.detail}
        </p>
      </div>
      {running && (
        <span className="progress w-24 shrink-0" data-indeterminate={w.progress == null ? "" : undefined} aria-hidden>
          <i style={{ width: `${Math.round((w.progress ?? 0.35) * 100)}%` }} />
        </span>
      )}
      <span className="type-data w-16 shrink-0 text-right text-ink-faint">
        {w.status === "ok" || w.status === "error" ? hm(w.finishedAt ?? w.startedAt) : w.status === "queued" ? "wartet" : elapsed(w.startedAt, now)}
      </span>
      <ArrowRight className="size-4 shrink-0 text-ink-faint opacity-0 transition-opacity group-hover:opacity-100" />
    </Row>
  );
}

function Block({ title, count, action, children, delay }: { title: string; count: number; action?: React.ReactNode; children: React.ReactNode; delay: number }) {
  return (
    <motion.section initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6, ease, delay }} className="mt-8">
      <div className="flex items-baseline gap-2 px-4 pb-2">
        <h2 className="text-sm font-semibold text-ink">{title}</h2>
        <motion.span key={count} initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} className="type-data text-ink-faint">
          {count}
        </motion.span>
        {action && <span className="ml-auto">{action}</span>}
      </div>
      <div className="overflow-hidden rounded-2xl bg-hull/70 shadow-[0_0_0_1px_var(--color-seam)]">{children}</div>
    </motion.section>
  );
}

function Quiet({ children }: { children: React.ReactNode }) {
  return <p className="px-4 py-4 text-[0.8125rem] text-ink-faint">{children}</p>;
}

export function OverviewView() {
  const setActive = useApp((s) => s.setActiveSession);
  const setView = useApp((s) => s.setView);
  const pending = useApp((s) => s.pendingApprovals);
  const threads = useApp((s) => s.threads);
  const work = useWork();
  const composer = useRef<ComposerHandle>(null);
  const anyRunning = work.running.some((w) => w.status === "running");
  const now = useNow(anyRunning, 1000);
  const answering = Object.values(threads).filter((t) => t.running);
  const waitingCount = pending.length + work.waiting.length;
  const [showAllDone, setShowAllDone] = useState(false);
  const done = showAllDone ? work.finished : work.finished.slice(0, 4);

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto w-full max-w-[52rem] px-6 pt-[9vh] pb-16">
        <motion.h1 initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.7, ease }} className="type-display text-center text-[2rem] text-ink">
          Was soll ich tun, Sir?
        </motion.h1>
        <motion.div initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.7, ease, delay: 0.06 }} className="mt-7">
          <Composer
            ref={composer}
            size="hero"
            sessionId={null}
            autoFocus
            onSent={(sid) => {
              setActive(sid);
              setView("chat");
            }}
          />
        </motion.div>
        <Readiness />

        <Block title="Wartet auf dich" count={waitingCount} delay={0.14}>
          <ul>
            <AnimatePresence initial={false}>
              {pending.map((a) => (
                <ApprovalRow key={a.id} a={a} />
              ))}
              {work.waiting.map((w) => (
                <WorkRow key={`${w.kind}:${w.id}`} w={w} now={now} />
              ))}
            </AnimatePresence>
          </ul>
          {waitingCount === 0 && <Quiet>Nichts wartet auf dich.</Quiet>}
        </Block>

        <Block
          title="Läuft gerade"
          count={work.running.length + answering.length}
          delay={0.2}
          action={
            <button type="button" onClick={() => setView("agents")} className="text-[0.8125rem] text-ink-dim hover:text-ink">
              Alle Aufträge
            </button>
          }
        >
          <ul>
            <AnimatePresence initial={false}>
              {answering.map((t) => (
                <Row
                  key={`turn:${t.sessionId}`}
                  onClick={() => {
                    setActive(t.sessionId);
                    setView("chat");
                  }}
                >
                  <StatusRing status="running" size={18} />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium text-ink">Jarvis antwortet</p>
                    <p className="mt-0.5 truncate text-[0.8125rem]">
                      <span className="shimmer">Denkt nach und arbeitet im Gespräch</span>
                    </p>
                  </div>
                </Row>
              ))}
              {work.running.map((w) => (
                <WorkRow key={`${w.kind}:${w.id}`} w={w} now={now} />
              ))}
            </AnimatePresence>
          </ul>
          {work.loading && work.running.length === 0 && (
            <div className="flex flex-col gap-3 px-4 py-4" aria-busy="true" aria-label="Lädt">
              <div className="h-3.5 w-2/3 animate-pulse rounded-full bg-plate-hi" />
              <div className="h-3.5 w-1/2 animate-pulse rounded-full bg-plate-hi" />
            </div>
          )}
          {!work.loading && work.running.length + answering.length === 0 && <Quiet>Gerade läuft nichts. Gib Jarvis oben einen Auftrag.</Quiet>}
          {work.error && <Quiet>Aufträge nicht geladen: {work.error}</Quiet>}
        </Block>

        {work.finished.length > 0 && (
          <Block
            title="Heute erledigt"
            count={work.finished.length}
            delay={0.26}
            action={
              work.finished.length > 4 ? (
                <button type="button" onClick={() => setShowAllDone((v) => !v)} className="text-[0.8125rem] text-ink-dim hover:text-ink">
                  {showAllDone ? "Weniger" : `Alle ${work.finished.length}`}
                </button>
              ) : undefined
            }
          >
            <ul>
              <AnimatePresence initial={false}>
                {done.map((w) => (
                  <WorkRow key={`${w.kind}:${w.id}`} w={w} now={now} />
                ))}
              </AnimatePresence>
            </ul>
          </Block>
        )}
      </div>
    </div>
  );
}
