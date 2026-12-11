// Export menu of the Kundensuche: one trigger, one or two sections (all / selection), three formats each.
// The panel is a portal at the end of <body>, so the scrolling lead list never clips it, and it flips upward near the
// bottom of the window. Same spring and panel surface as the model menu; keys: arrows move, Escape closes.
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Check, ChevronDown, Download, FileSpreadsheet, FileText, Loader2, Table2 } from "lucide-react";
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { EXPORT_FORMATS, type ExportFormat } from "../../lib/sales";

export interface ExportSection {
  id: string;
  title: ReactNode;
  /** shown under the title, e.g. why the section is unavailable */
  note?: string;
  disabled?: boolean;
}

const ICONS: Record<ExportFormat, ReactNode> = {
  xlsx: <FileSpreadsheet className="size-4" aria-hidden />,
  csv: <Table2 className="size-4" aria-hidden />,
  pdf: <FileText className="size-4" aria-hidden />,
};

const GAP = 6;
const MARGIN = 8;

export function ExportMenu({
  sections,
  onPick,
  label,
  ariaLabel,
  busy = false,
  done = false,
  disabled = false,
  className = "",
}: {
  sections: ExportSection[];
  onPick: (section: string, format: ExportFormat) => void;
  /** text of the trigger; none = icon only (row menus) */
  label?: string;
  ariaLabel: string;
  /** an export started from this menu is running */
  busy?: boolean;
  /** an export from this menu just finished: the icon turns into a check for a moment */
  done?: boolean;
  disabled?: boolean;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number; origin: string } | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const menuId = useId();
  const reduce = useReducedMotion();

  const close = useCallback((refocus = false) => {
    setOpen(false);
    setPos(null);
    if (refocus) trigger.current?.focus();
  }, []);

  // place the panel under (or above) the trigger, right edge aligned, and keep it inside the window
  useLayoutEffect(() => {
    if (!open || !trigger.current || !panel.current) return;
    const t = trigger.current.getBoundingClientRect();
    const p = panel.current.getBoundingClientRect();
    const below = window.innerHeight - t.bottom - GAP - MARGIN;
    const up = p.height > below && t.top - GAP - MARGIN > below;
    const top = up ? Math.max(MARGIN, t.top - GAP - p.height) : t.bottom + GAP;
    const left = Math.min(Math.max(MARGIN, t.right - p.width), window.innerWidth - p.width - MARGIN);
    setPos({ top, left, origin: `${up ? "bottom" : "top"} right` });
  }, [open, sections]);

  useEffect(() => {
    if (!open) return;
    const items = () => Array.from(panel.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not(:disabled)') ?? []);
    const onDown = (e: MouseEvent) => {
      const n = e.target as Node;
      if (!panel.current?.contains(n) && !trigger.current?.contains(n)) close();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        close(true);
      } else if (e.key === "Tab") {
        close();
      } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        const list = items();
        if (!list.length) return;
        const at = list.indexOf(document.activeElement as HTMLButtonElement);
        const next = e.key === "ArrowDown" ? (at + 1) % list.length : (at <= 0 ? list.length : at) - 1;
        list[next]?.focus();
      }
    };
    const onScroll = (e: Event) => !panel.current?.contains(e.target as Node) && close();
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    window.addEventListener("resize", onScroll);
    window.addEventListener("scroll", onScroll, true);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("resize", onScroll);
      window.removeEventListener("scroll", onScroll, true);
    };
  }, [open, close]);

  // the panel is hidden until it is placed; focus can only move into it afterwards
  const placed = pos !== null;
  useEffect(() => {
    if (open && placed) panel.current?.querySelector<HTMLButtonElement>('[role="menuitem"]:not(:disabled)')?.focus();
  }, [open, placed]);

  const icon = busy ? <Loader2 className="size-3.5 spin-slow" aria-hidden /> : done ? <Check className="size-3.5 text-ok" aria-hidden /> : <Download className="size-3.5" aria-hidden />;
  const shape = label
    ? `h-8 gap-1.5 rounded-full px-3 text-[0.8125rem] ${open ? "bg-plate-hi text-ink" : "text-ink-dim hover:bg-plate-hi hover:text-ink"}`
    : `size-8 justify-center rounded-lg ${open ? "bg-plate-hi text-ink" : "text-ink-dim hover:bg-plate-hi hover:text-ink"}`;

  return (
    <>
      <button
        ref={trigger}
        type="button"
        aria-label={ariaLabel}
        title={label ? undefined : ariaLabel}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-busy={busy || undefined}
        disabled={disabled || busy}
        onClick={(e) => {
          e.stopPropagation();
          if (open) close();
          else setOpen(true);
        }}
        className={`inline-flex shrink-0 items-center font-medium whitespace-nowrap transition-[background-color,color,transform] duration-150 active:scale-[0.97] disabled:opacity-60 ${shape} ${className}`}
      >
        {icon}
        {label}
        {label && (
          <motion.span animate={{ rotate: open ? 180 : 0 }} transition={{ type: "spring", stiffness: 500, damping: 32 }} className="text-ink-faint">
            <ChevronDown className="size-3.5" aria-hidden />
          </motion.span>
        )}
      </button>
      {createPortal(
        <AnimatePresence>
          {open && (
            <motion.div
              ref={panel}
              id={menuId}
              role="menu"
              aria-label={ariaLabel}
              initial={reduce ? false : { opacity: 0, scale: 0.96, y: -4 }}
              animate={{ opacity: pos ? 1 : 0, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.97, transition: { duration: 0.12 } }}
              transition={{ type: "spring", stiffness: 520, damping: 36 }}
              style={{ position: "fixed", top: pos?.top ?? 0, left: pos?.left ?? 0, transformOrigin: pos?.origin ?? "top right", visibility: pos ? "visible" : "hidden" }}
              className="holo-panel z-50 flex w-[min(21rem,calc(100vw-1rem))] flex-col gap-1 p-2"
              onClick={(e) => e.stopPropagation()}
            >
              {sections.map((s, i) => (
                <div key={s.id} role="group" aria-label={typeof s.title === "string" ? s.title : s.id} className={i > 0 ? "border-t border-seam pt-1.5" : ""}>
                  <div className="px-2.5 pt-1 pb-1 text-[0.8125rem] leading-snug text-ink-faint">{s.title}</div>
                  {s.note && <div className="px-2.5 pb-1 text-2xs text-ink-faint">{s.note}</div>}
                  {EXPORT_FORMATS.map((f) => (
                    <button
                      key={f.id}
                      type="button"
                      role="menuitem"
                      disabled={s.disabled}
                      onClick={() => {
                        close();
                        onPick(s.id, f.id);
                      }}
                      className="flex w-full items-center gap-3 rounded-xl px-2.5 py-2 text-left transition-colors hover:bg-plate-hi focus-visible:bg-plate-hi disabled:opacity-40 disabled:hover:bg-transparent"
                    >
                      <span className="text-ink-dim">{ICONS[f.id]}</span>
                      <span className="flex min-w-0 flex-1 flex-col">
                        <span className="text-sm text-ink">{f.label}</span>
                        <span className="text-2xs text-ink-faint">{f.hint}</span>
                      </span>
                    </button>
                  ))}
                </div>
              ))}
            </motion.div>
          )}
        </AnimatePresence>,
        document.body,
      )}
    </>
  );
}
