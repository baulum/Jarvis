// Left column in ChatGPT's shape: new conversation and search on top, the main places, two folded groups,
// then the conversations by day, and Sir with the connection state at the bottom.
import { AnimatePresence, motion } from "framer-motion";
import { ChevronRight, PanelLeft, Search, SquarePen } from "lucide-react";
import { useMemo, useState } from "react";
import { Dot } from "../components/ui";
import { StatusRing } from "../components/StatusRing";
import { useQuery } from "../hooks/useQuery";
import { useWork } from "../hooks/useWork";
import type { ChatSessionInfo } from "../lib/types";
import { api, useApp, type ViewId } from "../store/app";
import { NAV_AREAS, NAV_MAIN, NAV_SYSTEM, VIEWS } from "./views";

const CHANNEL_LABEL: Record<string, string> = { voice: "Stimme", telegram: "Telegram", phone: "Telefon", mobile: "Handy", scheduler: "Zeitplan", webhook: "Webhook" };

function dayGroup(iso: string, now: Date): string {
  const d = new Date(iso);
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const t = d.getTime();
  if (t >= start) return "Heute";
  if (t >= start - 86_400_000) return "Gestern";
  if (t >= start - 6 * 86_400_000) return "Letzte 7 Tage";
  if (t >= start - 29 * 86_400_000) return "Letzte 30 Tage";
  return "Älter";
}

function NavItem({ id, badge }: { id: ViewId; badge?: React.ReactNode }) {
  const view = useApp((s) => s.view);
  const setView = useApp((s) => s.setView);
  const v = VIEWS[id];
  const Icon = v.icon;
  const active = view === id;
  return (
    <button
      type="button"
      onClick={() => setView(id)}
      aria-current={active ? "page" : undefined}
      title={v.hint}
      className={`group relative flex h-9 w-full items-center gap-2.5 rounded-[10px] px-2.5 text-left text-sm transition-colors ${active ? "text-ink" : "text-ink hover:bg-plate"}`}
    >
      {active && (
        <motion.span layoutId="nav-active" className="absolute inset-0 rounded-[10px] bg-plate-hi" transition={{ type: "spring", stiffness: 520, damping: 42 }} />
      )}
      <Icon className="relative size-[18px] shrink-0 text-ink-dim group-hover:text-ink" strokeWidth={1.8} />
      <span className="relative flex-1 truncate">{v.label}</span>
      {badge && <span className="relative flex items-center">{badge}</span>}
    </button>
  );
}

function Group({ label, ids, defaultOpen = false, badges }: { label: string; ids: ViewId[]; defaultOpen?: boolean; badges: Partial<Record<ViewId, React.ReactNode>> }) {
  const view = useApp((s) => s.view);
  const [open, setOpen] = useState(defaultOpen || ids.includes(view));
  const shown = open || ids.includes(view);
  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen(!shown)}
        aria-expanded={shown}
        className="flex h-8 w-full items-center gap-1.5 rounded-[10px] px-2.5 text-[0.8125rem] text-ink-faint hover:text-ink-dim"
      >
        {label}
        <motion.span animate={{ rotate: shown ? 90 : 0 }} transition={{ type: "spring", stiffness: 500, damping: 34 }}>
          <ChevronRight className="size-3.5" />
        </motion.span>
      </button>
      <AnimatePresence initial={false}>
        {shown && (
          <motion.div
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.24, ease: [0.16, 1, 0.3, 1] }}
            className="overflow-hidden"
          >
            {ids.map((id) => (
              <NavItem key={id} id={id} badge={badges[id]} />
            ))}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function Conversations() {
  const view = useApp((s) => s.view);
  const activeSessionId = useApp((s) => s.activeSessionId);
  const setActive = useApp((s) => s.setActiveSession);
  const setView = useApp((s) => s.setView);
  const threads = useApp((s) => s.threads);
  const sessions = useQuery(() => api.sessions(60), "sidebar-sessions", { topics: ["session"] });
  const groups = useMemo(() => {
    const now = new Date();
    const out: { label: string; items: ChatSessionInfo[] }[] = [];
    for (const s of sessions.data ?? []) {
      const label = dayGroup(s.last_activity_at, now);
      const g = out[out.length - 1];
      if (g?.label === label) g.items.push(s);
      else out.push({ label, items: [s] });
    }
    return out;
  }, [sessions.data]);

  if (sessions.error) return <p className="px-2.5 py-2 text-[0.8125rem] text-ink-faint">Gespräche nicht geladen.</p>;
  if (sessions.loading && !sessions.data)
    return (
      <div className="flex flex-col gap-2 px-2.5 pt-3" aria-busy="true" aria-label="Gespräche laden">
        {[70, 52, 64, 46].map((w, i) => (
          <div key={i} className="h-3.5 animate-pulse rounded-full bg-plate" style={{ width: `${w}%` }} />
        ))}
      </div>
    );
  if (!groups.length) return <p className="px-2.5 py-2 text-[0.8125rem] text-ink-faint">Noch keine Gespräche.</p>;
  return (
    <div className="flex flex-col gap-4">
      {groups.map((g) => (
        <div key={g.label}>
          <p className="px-2.5 pb-1 text-[0.8125rem] text-ink-faint">{g.label}</p>
          <ul>
            {g.items.map((s) => {
              const active = view === "chat" && s.id === activeSessionId;
              const busy = threads[s.id]?.running;
              const channel = CHANNEL_LABEL[s.channel];
              return (
                <li key={s.id}>
                  <button
                    type="button"
                    onClick={() => {
                      setActive(s.id);
                      setView("chat");
                    }}
                    aria-current={active ? "page" : undefined}
                    className={`flex h-9 w-full items-center gap-2 rounded-[10px] px-2.5 text-left text-sm transition-colors ${active ? "bg-plate-hi text-ink" : "text-ink hover:bg-plate"}`}
                  >
                    <span className={`min-w-0 flex-1 truncate ${busy ? "shimmer" : ""}`}>{s.title || "Neues Gespräch"}</span>
                    {busy ? <StatusRing status="running" size={14} label="Jarvis antwortet" /> : channel ? <span className="shrink-0 text-2xs text-ink-faint">{channel}</span> : null}
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </div>
  );
}

function Account() {
  const connection = useApp((s) => s.connection);
  const version = useApp((s) => s.status?.version);
  const remote = useApp((s) => s.remote);
  const setView = useApp((s) => s.setView);
  const map: Record<string, { tone: "ok" | "warn" | "bad" | "idle"; text: string }> = {
    open: { tone: "ok", text: remote ? "Verbunden über Tailscale" : "Mac verbunden" },
    connecting: { tone: "warn", text: "Verbinde …" },
    reconnecting: { tone: "warn", text: "Verbindung wird wiederhergestellt" },
    unauthorized: { tone: "bad", text: "Token abgelehnt" },
    closed: { tone: "idle", text: "Getrennt" },
    idle: { tone: "idle", text: "Nicht verbunden" },
  };
  const c = map[connection] ?? { tone: "idle" as const, text: connection };
  return (
    <button
      type="button"
      onClick={() => setView("settings")}
      title="Einstellungen"
      className="flex w-full items-center gap-3 rounded-xl p-2 text-left transition-colors hover:bg-plate"
    >
      <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-[#5b5bd6] text-[0.8125rem] font-semibold text-white">S</span>
      <span className="min-w-0 flex-1 leading-tight">
        <span className="block text-sm text-ink">Sir</span>
        <span className="flex items-center gap-1.5 text-2xs text-ink-faint">
          <Dot tone={c.tone} pulse={connection === "reconnecting"} />
          <span className="truncate">{c.text}</span>
          {version && <span className="type-data ml-auto shrink-0">v{version}</span>}
        </span>
      </span>
    </button>
  );
}

export function Sidebar({ onCollapse, onSearch }: { onCollapse: () => void; onSearch: () => void }) {
  const setActive = useApp((s) => s.setActiveSession);
  const setView = useApp((s) => s.setView);
  const pending = useApp((s) => s.pendingApprovals.length);
  const unread = useApp((s) => s.unread);
  const work = useWork();
  const running = work.running.filter((w) => w.status === "running").length;
  const badges: Partial<Record<ViewId, React.ReactNode>> = {
    agents: running > 0 ? (
      <span className="flex items-center gap-1.5 text-2xs text-ink-dim">
        <StatusRing status="running" size={14} />
        <span className="type-data">{running}</span>
      </span>
    ) : undefined,
    approvals: pending > 0 ? <span className="type-data flex h-5 min-w-5 items-center justify-center rounded-full bg-ember px-1.5 text-2xs font-semibold text-void">{pending}</span> : undefined,
    notifications: unread > 0 ? <span className="type-data text-2xs text-ink-dim">{unread}</span> : undefined,
  };

  return (
    <nav aria-label="Hauptnavigation" className="flex h-full w-[260px] shrink-0 flex-col bg-hull">
      <div className="drag flex h-[52px] shrink-0 items-center justify-end gap-1 pr-2 pl-[78px]" data-tauri-drag-region>
        <button type="button" onClick={onCollapse} aria-label="Seitenleiste schließen" title="Seitenleiste schließen (⌘\\)" className="flex size-9 items-center justify-center rounded-lg text-ink-dim hover:bg-plate hover:text-ink">
          <PanelLeft className="size-[18px]" strokeWidth={1.8} />
        </button>
      </div>
      <div className="flex flex-col gap-px px-2">
        <button
          type="button"
          onClick={() => {
            setActive(null);
            setView("chat");
          }}
          className="flex h-9 items-center gap-2.5 rounded-[10px] px-2.5 text-sm text-ink transition-colors hover:bg-plate"
        >
          <SquarePen className="size-[18px] text-ink-dim" strokeWidth={1.8} />
          Neues Gespräch
          <kbd className="ml-auto text-2xs text-ink-faint">⇧⌘O</kbd>
        </button>
        <button type="button" onClick={onSearch} className="flex h-9 items-center gap-2.5 rounded-[10px] px-2.5 text-sm text-ink transition-colors hover:bg-plate">
          <Search className="size-[18px] text-ink-dim" strokeWidth={1.8} />
          Suchen
          <kbd className="ml-auto text-2xs text-ink-faint">⌘K</kbd>
        </button>
      </div>
      <div className="mt-3 min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        <div className="flex flex-col gap-px">
          {NAV_MAIN.map((id) => (
            <NavItem key={id} id={id} badge={badges[id]} />
          ))}
        </div>
        <div className="mt-3 flex flex-col gap-px">
          <Group label="Bereiche" ids={NAV_AREAS} badges={badges} />
          <Group label="System" ids={NAV_SYSTEM} badges={badges} />
        </div>
        <div className="mt-5">
          <Conversations />
        </div>
      </div>
      <div className="shrink-0 px-2 pb-2">
        <Account />
      </div>
    </nav>
  );
}
