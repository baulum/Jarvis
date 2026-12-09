// Model menu in ChatGPT's place (top left): who answers (persona), with which model and how much thinking,
// plus the real Claude subscription windows. The trigger reads like ChatGPT's title: "Jarvis  Sonnet ⌄".
import { AnimatePresence, motion } from "framer-motion";
import { Check, ChevronDown, RefreshCw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useAction, useQuery } from "../hooks/useQuery";
import { currentChoice, resetLabel } from "../lib/model";
import type { QuotaWindow } from "../lib/types";
import { api } from "../store/app";

const MODELS = [
  { id: "auto", label: "Auto", hint: "Haiku für Kleinigkeiten, sonst Sonnet" },
  { id: "haiku", label: "Haiku", hint: "Schnell und sparsam" },
  { id: "sonnet", label: "Sonnet", hint: "Ausgewogen, der Standard" },
  { id: "opus", label: "Opus", hint: "Stärkste Denkleistung" },
] as const;

const EFFORTS = [
  { id: "auto", short: "Auto", label: "Automatisch" },
  { id: "low", short: "Niedrig", label: "Niedrig" },
  { id: "medium", short: "Mittel", label: "Mittel" },
  { id: "high", short: "Hoch", label: "Hoch" },
  { id: "xhigh", short: "Sehr hoch", label: "Sehr hoch" },
  { id: "max", short: "Max", label: "Maximal" },
] as const;

function Bar({ label, w }: { label: string; w: QuotaWindow | null }) {
  const u = Math.max(0, Math.min(1, w?.utilization ?? 0));
  const tone = u >= 0.95 ? "bg-alarm" : u >= 0.8 ? "bg-ember" : "bg-run";
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-baseline justify-between text-[0.8125rem]">
        <span className="text-ink-dim">{label}</span>
        <span className="type-data text-ink">{w ? `${Math.round(u * 100)} %` : "noch offen"}</span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-seam-hi" role="progressbar" aria-label={label} aria-valuenow={Math.round(u * 100)} aria-valuemin={0} aria-valuemax={100}>
        <motion.div className={`h-full rounded-full ${tone}`} initial={{ width: 0 }} animate={{ width: `${u * 100}%` }} transition={{ duration: 0.8, ease: [0.16, 1, 0.3, 1] }} />
      </div>
      {w && <div className="text-2xs text-ink-faint">{resetLabel(w.resets_in_s)}</div>}
    </div>
  );
}

const SECTION = "px-2.5 pb-1 text-[0.8125rem] text-ink-faint";

export function ModelPicker({ placement = "up", showQuota = false, variant = "chip" }: { placement?: "up" | "down"; showQuota?: boolean; variant?: "chip" | "title" }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const model = useQuery(() => api.agentModel(null), "agent-model-picker", { topics: ["system"] });
  const usage = useQuery(() => api.agentUsage(), "agent-usage-picker", { topics: ["system"], enabled: showQuota });
  const persona = useQuery(() => api.persona(), "persona-picker", { topics: ["system"], enabled: variant === "title" });
  const act = useAction();
  const st = model.data;
  const current = currentChoice(st);
  const effort = st?.effort ?? "auto";
  const modelLabel = MODELS.find((c) => c.id === current)?.label ?? current;
  const effortShort = EFFORTS.find((e) => e.id === effort)?.short ?? effort;
  const u = usage.data;
  const pressure = u?.pressure ?? 0;
  const activePersona = persona.data?.personas.find((p) => p.id === persona.data?.active);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const chooseModel = (id: string) =>
    void act.run("model", () => api.setAgentModel({ model: id === "auto" ? null : id, scope: "default" }), undefined).then(() => model.refetch());
  const chooseEffort = (id: string) =>
    void act.run("effort", () => api.setAgentModel({ model: null, scope: "default", effort: id }), undefined).then(() => model.refetch());
  const choosePersona = (id: string) => void act.run("persona", () => api.setPersona(id), undefined).then(() => persona.refetch());

  const title = variant === "title";
  return (
    <div ref={ref} className="pointer-events-auto relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="dialog"
        aria-expanded={open}
        title="Persona, Modell und Denkaufwand"
        className={
          title
            ? "flex h-10 items-center gap-1.5 rounded-xl px-2.5 text-[1.0625rem] transition-colors hover:bg-plate"
            : "flex h-8 items-center gap-1.5 rounded-full px-3 text-[0.8125rem] text-ink-dim transition-colors hover:bg-plate-hi hover:text-ink"
        }
      >
        {title && <span className="font-semibold text-ink">{activePersona?.label ?? "Jarvis"}</span>}
        <span className={title ? "text-ink-dim" : "text-ink"}>{modelLabel}</span>
        {!title && <span>{effortShort}</span>}
        {showQuota && u?.known && pressure >= 0.8 && (
          <span className={`type-data text-[0.8125rem] ${pressure >= 0.95 ? "text-alarm" : "text-ember"}`}>{Math.round(pressure * 100)} %</span>
        )}
        <motion.span animate={{ rotate: open ? 180 : 0 }} transition={{ type: "spring", stiffness: 500, damping: 32 }} className="text-ink-faint">
          <ChevronDown className="size-4" aria-hidden />
        </motion.span>
      </button>
      <AnimatePresence>
        {open && (
          <motion.div
            role="dialog"
            aria-label="Persona, Modell und Denkaufwand"
            initial={{ opacity: 0, scale: 0.96, y: placement === "up" ? 6 : -6 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.97, y: placement === "up" ? 4 : -4, transition: { duration: 0.12 } }}
            transition={{ type: "spring", stiffness: 520, damping: 36 }}
            style={{ transformOrigin: placement === "up" ? "bottom left" : "top left" }}
            className={`holo-panel absolute z-40 flex max-h-[calc(100vh-6rem)] w-[min(21rem,calc(100vw-2rem))] flex-col gap-3 overflow-y-auto p-2 ${placement === "up" ? "bottom-11 left-0" : "top-11 left-0"}`}
          >
            {title && persona.data && persona.data.personas.length > 1 && (
              <div className="flex flex-col border-b border-seam pb-2">
                <div className={SECTION}>Persona</div>
                {persona.data.personas.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    role="radio"
                    aria-checked={p.id === persona.data?.active}
                    disabled={act.busy !== null}
                    onClick={() => choosePersona(p.id)}
                    className="flex items-center gap-3 rounded-xl px-2.5 py-2 text-left transition-colors hover:bg-plate-hi"
                  >
                    <span className="flex min-w-0 flex-1 flex-col">
                      <span className="text-sm text-ink">{p.label}</span>
                      <span className="truncate text-2xs text-ink-faint">{p.description}</span>
                    </span>
                    {p.id === persona.data?.active && <Check className="size-4 text-ink" />}
                  </button>
                ))}
              </div>
            )}
            <div className="flex flex-col">
              <div className={SECTION}>Modell</div>
              <div role="radiogroup" aria-label="Sprachmodell" className="flex flex-col">
                {MODELS.map((c) => (
                  <button
                    key={c.id}
                    type="button"
                    role="radio"
                    aria-checked={current === c.id}
                    disabled={act.busy !== null || !st}
                    onClick={() => chooseModel(c.id)}
                    className="flex items-center gap-3 rounded-xl px-2.5 py-2 text-left transition-colors hover:bg-plate-hi"
                  >
                    <span className="flex flex-1 flex-col">
                      <span className="text-sm text-ink">{c.label}</span>
                      <span className="text-2xs text-ink-faint">{c.hint}</span>
                    </span>
                    {current === c.id && (
                      <motion.span layoutId="model-check" transition={{ type: "spring", stiffness: 600, damping: 36 }}>
                        <Check className="size-4 text-ink" />
                      </motion.span>
                    )}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex flex-col gap-2 border-t border-seam px-2.5 pt-3 pb-1">
              <div className="text-[0.8125rem] text-ink-faint">Denkaufwand</div>
              <div role="radiogroup" aria-label="Denkaufwand" className="grid grid-cols-3 gap-1">
                {EFFORTS.map((e) => (
                  <button
                    key={e.id}
                    type="button"
                    role="radio"
                    aria-checked={effort === e.id}
                    title={e.label}
                    disabled={act.busy !== null || !st}
                    onClick={() => chooseEffort(e.id)}
                    className={`h-8 rounded-full text-[0.8125rem] transition-[background-color,color,transform] active:scale-95 ${
                      effort === e.id ? "bg-arc font-medium text-void" : "bg-plate-hi text-ink-dim hover:text-ink"
                    }`}
                  >
                    {e.short}
                  </button>
                ))}
              </div>
              <p className="text-2xs text-ink-faint">Höher heißt gründlicher, aber langsamer. Gilt ab der nächsten Antwort.</p>
            </div>
            {showQuota && (
              <div className="flex flex-col gap-3 border-t border-seam px-2.5 pt-3 pb-2">
                <div className="flex items-center justify-between text-[0.8125rem] text-ink-faint">
                  Kontingent
                  <button
                    type="button"
                    aria-label="Kontingent aktualisieren"
                    title="Jetzt abfragen (ein kurzer Haiku-Aufruf)"
                    disabled={act.busy !== null}
                    onClick={() => void act.run("usage", () => api.refreshAgentUsage(), undefined).then(() => usage.refetch())}
                    className="rounded-lg p-1.5 hover:bg-plate-hi hover:text-ink"
                  >
                    <RefreshCw className={`size-3.5 ${act.busy === "usage" ? "animate-spin" : ""}`} />
                  </button>
                </div>
                {u?.known ? (
                  <>
                    <Bar label="5 Stunden" w={u.windows.five_hour} />
                    <Bar label="7 Tage" w={u.windows.seven_day} />
                  </>
                ) : (
                  <p className="text-[0.8125rem] text-ink-faint">Noch keine Daten. Sie erscheinen nach der nächsten Antwort.</p>
                )}
              </div>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
