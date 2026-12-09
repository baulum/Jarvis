// ⌘K: one field to reach anything, Raycast style. Actions, places, conversations, and memory (semantic search).
// Arrow keys move, Enter runs, Esc closes.
import { AnimatePresence, motion } from "framer-motion";
import { BookOpenText, CornerDownLeft, MessagesSquare, Mic, Search, SquarePen } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useQuery } from "../hooks/useQuery";
import type { MemorySearchHit } from "../lib/types";
import { api, useApp } from "../store/app";
import { VIEWS } from "./views";

interface Item {
  key: string;
  group: string;
  label: string;
  hint?: string;
  icon: ReactNode;
  run: () => void;
}

const norm = (s: string) => s.toLowerCase().normalize("NFKD").replace(/\p{Diacritic}/gu, "");

export function CommandMenu({ open, onClose }: { open: boolean; onClose: () => void }) {
  return <AnimatePresence>{open && <Panel key="cmd" onClose={onClose} />}</AnimatePresence>;
}

function Panel({ onClose }: { onClose: () => void }) {
  const setView = useApp((s) => s.setView);
  const setActive = useApp((s) => s.setActiveSession);
  const pushToast = useApp((s) => s.pushToast);
  const sessions = useQuery(() => api.sessions(80), "cmd-sessions", {});
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<{ q: string; items: MemorySearchHit[] }>({ q: "", items: [] });
  const [active, setActiveIdx] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const t = setTimeout(() => input.current?.focus(), 20);
    return () => clearTimeout(t);
  }, []);

  useEffect(() => {
    const query = q.trim();
    if (query.length < 3) return;
    const t = setTimeout(() => {
      api
        .memorySearch(query, 6)
        .then((items) => setHits({ q: query, items }))
        .catch(() => setHits({ q: query, items: [] }));
    }, 220);
    return () => clearTimeout(t);
  }, [q]);

  const items = useMemo<Item[]>(() => {
    const needle = norm(q.trim());
    const match = (...parts: (string | undefined)[]) => !needle || parts.some((p) => p && norm(p).includes(needle));
    const out: Item[] = [];
    const go = (fn: () => void) => () => {
      fn();
      onClose();
    };
    const actions: Item[] = [
      { key: "a:new", group: "Aktionen", label: "Neues Gespräch", hint: "⇧⌘O", icon: <SquarePen className="size-4" />, run: go(() => (setActive(null), setView("chat"))) },
      {
        key: "a:listen",
        group: "Aktionen",
        label: "Zuhören",
        hint: "wie „Hey Jarvis“",
        icon: <Mic className="size-4" />,
        run: go(() => void api.voiceCommand("ptt_start").catch((e: Error) => pushToast({ tone: "bad", title: "Sprachsteuerung", body: e.message }))),
      },
    ];
    out.push(...actions.filter((a) => match(a.label)));
    for (const v of Object.values(VIEWS)) {
      if (v.id === "chat") continue;
      if (!match(v.label, v.hint, ...(v.keywords ?? []))) continue;
      const Icon = v.icon;
      out.push({ key: `v:${v.id}`, group: "Bereiche", label: v.label, hint: v.hint, icon: <Icon className="size-4" />, run: go(() => setView(v.id)) });
    }
    const convs = (sessions.data ?? []).filter((s) => needle && match(s.title)).slice(0, 6);
    for (const s of convs)
      out.push({
        key: `s:${s.id}`,
        group: "Gespräche",
        label: s.title || "Neues Gespräch",
        icon: <MessagesSquare className="size-4" />,
        run: go(() => (setActive(s.id), setView("chat"))),
      });
    if (hits.q && hits.q === q.trim())
      for (const h of hits.items)
        out.push({
          key: `m:${h.id}`,
          group: "Gedächtnis",
          label: h.title,
          hint: h.kind,
          icon: <BookOpenText className="size-4" />,
          run: go(() => setView("memory")),
        });
    return out;
  }, [q, sessions.data, hits, onClose, setActive, setView, pushToast]);

  useEffect(() => {
    list.current?.querySelector<HTMLElement>(`[data-idx="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active]);

  const groups: { name: string; items: (Item & { idx: number })[] }[] = [];
  items.forEach((it, idx) => {
    const g = groups[groups.length - 1];
    if (g?.name === it.group) g.items.push({ ...it, idx });
    else groups.push({ name: it.group, items: [{ ...it, idx }] });
  });

  return (
    <motion.div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/50 pt-[14vh]"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0, transition: { duration: 0.12 } }}
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
    >
      <motion.div
        role="dialog"
        aria-label="Suchen und Befehle"
        initial={{ opacity: 0, y: -10, scale: 0.97 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={{ opacity: 0, y: -6, scale: 0.98, transition: { duration: 0.12 } }}
        transition={{ type: "spring", stiffness: 520, damping: 38 }}
        className="flex max-h-[60vh] w-[min(40rem,calc(100vw-2rem))] flex-col overflow-hidden rounded-3xl border border-seam-hi bg-plate shadow-2xl shadow-black/70"
      >
        <div className="flex items-center gap-3 border-b border-seam px-5">
          <Search className="size-[18px] text-ink-faint" />
          <input
            ref={input}
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setActiveIdx(0);
            }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setActiveIdx((i) => Math.min(items.length - 1, i + 1));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setActiveIdx((i) => Math.max(0, i - 1));
              } else if (e.key === "Enter") {
                e.preventDefault();
                items[active]?.run();
              } else if (e.key === "Escape") onClose();
            }}
            placeholder="Bereich, Gespräch oder Erinnerung suchen"
            aria-label="Suchen"
            className="h-14 flex-1 bg-transparent text-base text-ink placeholder:text-ink-faint focus:outline-none"
          />
          <kbd className="text-2xs text-ink-faint">esc</kbd>
        </div>
        <div ref={list} className="min-h-0 flex-1 overflow-y-auto p-2" role="listbox" aria-label="Ergebnisse">
          {groups.length === 0 && <p className="px-3 py-6 text-center text-sm text-ink-faint">Nichts gefunden für „{q}“.</p>}
          {groups.map((g) => (
            <div key={g.name} className="pb-1">
              <p className="px-3 pt-2 pb-1 text-[0.8125rem] text-ink-faint">{g.name}</p>
              {g.items.map((it) => (
                <button
                  key={it.key}
                  type="button"
                  role="option"
                  aria-selected={it.idx === active}
                  data-idx={it.idx}
                  onMouseMove={() => setActiveIdx(it.idx)}
                  onClick={it.run}
                  className={`relative flex h-10 w-full items-center gap-3 rounded-xl px-3 text-left text-sm ${it.idx === active ? "text-ink" : "text-ink-dim"}`}
                >
                  {it.idx === active && <motion.span layoutId="cmd-active" className="absolute inset-0 rounded-xl bg-plate-hi" transition={{ type: "spring", stiffness: 700, damping: 45 }} />}
                  <span className="relative text-ink-dim">{it.icon}</span>
                  <span className="relative min-w-0 flex-1 truncate">{it.label}</span>
                  {it.hint && <span className="relative max-w-[45%] truncate text-2xs text-ink-faint">{it.hint}</span>}
                  {it.idx === active && <CornerDownLeft className="relative size-3.5 text-ink-faint" />}
                </button>
              ))}
            </div>
          ))}
        </div>
      </motion.div>
    </motion.div>
  );
}
