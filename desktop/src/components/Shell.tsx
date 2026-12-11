// Toasts: short messages bottom right that slide in, stack and leave on their own (errors stay a bit longer).
import { AnimatePresence, motion } from "framer-motion";
import { X } from "lucide-react";
import { StatusRing } from "./StatusRing";
import { useApp } from "../store/app";

const RING = { ok: "ok", info: "note", warn: "waiting", bad: "error" } as const;

export function Toasts() {
  const toasts = useApp((s) => s.toasts);
  const dismiss = useApp((s) => s.dismissToast);
  const openTarget = useApp((s) => s.openTarget);
  return (
    <div aria-live="polite" className="pointer-events-none fixed right-5 bottom-5 z-40 flex w-[23rem] flex-col gap-2">
      <AnimatePresence initial={false}>
        {toasts.map((t) => (
          <motion.div
            key={t.id}
            layout
            initial={{ opacity: 0, y: 16, scale: 0.96 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, x: 40, transition: { duration: 0.16 } }}
            transition={{ type: "spring", stiffness: 480, damping: 34 }}
            className="pointer-events-auto flex items-start gap-3 rounded-2xl border border-seam-hi bg-plate px-4 py-3 shadow-xl shadow-black/50"
          >
            <span className="mt-0.5">
              <StatusRing status={RING[t.tone]} size={18} />
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-sm text-ink">{t.title}</p>
              {t.body && <p className="mt-0.5 line-clamp-3 text-[0.8125rem] text-ink-dim">{t.body}</p>}
              {t.action && (
                <button
                  type="button"
                  className="mt-2 h-7 rounded-full bg-arc px-3 text-[0.8125rem] font-medium text-void hover:bg-white"
                  onClick={() => {
                    openTarget(t.action!);
                    dismiss(t.id);
                  }}
                >
                  {t.action.label}
                </button>
              )}
              {t.runs && t.runs.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {t.runs.map((r, i) => (
                    <button
                      key={r.label}
                      type="button"
                      className={`h-7 rounded-full px-3 text-[0.8125rem] font-medium transition-[background-color,transform] active:scale-[0.97] ${
                        i === 0 ? "bg-arc text-void hover:bg-white" : "bg-plate-hi text-ink hover:bg-seam-hi"
                      }`}
                      onClick={() => {
                        r.onClick();
                        dismiss(t.id);
                      }}
                    >
                      {r.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
            <button type="button" aria-label="Meldung schließen" onClick={() => dismiss(t.id)} className="-mt-1 -mr-1 rounded-lg p-1.5 text-ink-faint hover:bg-plate-hi hover:text-ink">
              <X className="size-3.5" />
            </button>
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}
