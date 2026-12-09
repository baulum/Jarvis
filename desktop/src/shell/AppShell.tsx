// The window: ChatGPT's frame. Sidebar left (folds away), a slim top bar with the model menu and the kill switch,
// and the current view in the main area. Views change with a short rise; the command menu sits on top.
import { AnimatePresence, motion } from "framer-motion";
import { PanelLeft, SquarePen } from "lucide-react";
import { Suspense, useCallback, useEffect, useState } from "react";
import { KillSwitch, KillSwitchBanner } from "../components/KillSwitch";
import { ModelPicker } from "../components/ModelPicker";
import { Toasts } from "../components/Shell";
import { Skeleton } from "../components/ui";
import { useApp } from "../store/app";
import { CommandMenu } from "./CommandMenu";
import { Sidebar } from "./Sidebar";
import { VIEWS } from "./views";

const SIDEBAR_KEY = "jarvis.sidebar";

function readCollapsed(): boolean {
  try {
    return localStorage.getItem(SIDEBAR_KEY) === "closed";
  } catch {
    return false;
  }
}

export function AppShell() {
  const view = useApp((s) => s.view);
  const setView = useApp((s) => s.setView);
  const setActive = useApp((s) => s.setActiveSession);
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const [cmd, setCmd] = useState(false);
  const current = VIEWS[view] ?? VIEWS.home;
  const View = current.component;

  const toggleSidebar = useCallback(() => {
    setCollapsed((c) => {
      try {
        localStorage.setItem(SIDEBAR_KEY, c ? "open" : "closed");
      } catch {
        /* private mode: just not remembered */
      }
      return !c;
    });
  }, []);
  const newChat = useCallback(() => {
    setActive(null);
    setView("chat");
  }, [setActive, setView]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmd((o) => !o);
      } else if (mod && e.key === "\\") {
        e.preventDefault();
        toggleSidebar();
      } else if (mod && e.shiftKey && e.key.toLowerCase() === "o") {
        e.preventDefault();
        newChat();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggleSidebar, newChat]);

  return (
    <div className="flex h-full bg-void">
      <AnimatePresence initial={false}>
        {!collapsed && (
          <motion.div
            key="sidebar"
            initial={{ width: 0, opacity: 0 }}
            animate={{ width: 260, opacity: 1 }}
            exit={{ width: 0, opacity: 0 }}
            transition={{ type: "spring", stiffness: 420, damping: 42 }}
            className="h-full shrink-0 overflow-hidden"
          >
            <Sidebar onCollapse={toggleSidebar} onSearch={() => setCmd(true)} />
          </motion.div>
        )}
      </AnimatePresence>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="drag relative z-20 flex h-[52px] shrink-0 items-center gap-1 pr-3" data-tauri-drag-region style={{ paddingLeft: collapsed ? 78 : 12 }}>
          {collapsed && (
            <>
              <button type="button" onClick={toggleSidebar} aria-label="Seitenleiste öffnen" title="Seitenleiste öffnen (⌘\\)" className="flex size-9 items-center justify-center rounded-lg text-ink-dim hover:bg-plate hover:text-ink">
                <PanelLeft className="size-[18px]" strokeWidth={1.8} />
              </button>
              <button type="button" onClick={newChat} aria-label="Neues Gespräch" title="Neues Gespräch (⇧⌘O)" className="flex size-9 items-center justify-center rounded-lg text-ink-dim hover:bg-plate hover:text-ink">
                <SquarePen className="size-[18px]" strokeWidth={1.8} />
              </button>
            </>
          )}
          <ModelPicker variant="title" placement="down" showQuota />
          {view !== "home" && view !== "chat" && (
            <motion.span key={view} initial={{ opacity: 0, x: -6 }} animate={{ opacity: 1, x: 0 }} className="ml-1 flex items-center gap-2 text-sm text-ink-dim" data-tauri-drag-region>
              <span className="text-ink-faint">/</span>
              {current.label}
            </motion.span>
          )}
          <div className="ml-auto flex items-center gap-2">
            <KillSwitch />
          </div>
        </header>
        <KillSwitchBanner />
        <main className="relative min-h-0 flex-1">
          <AnimatePresence mode="wait" initial={false}>
            <motion.div
              key={view}
              className="absolute inset-0 overflow-hidden"
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -4, transition: { duration: 0.1 } }}
              transition={{ duration: 0.28, ease: [0.16, 1, 0.3, 1] }}
            >
              <Suspense fallback={<div className="mx-auto max-w-xl p-10"><Skeleton rows={5} /></div>}>
                <View />
              </Suspense>
            </motion.div>
          </AnimatePresence>
        </main>
      </div>
      <Toasts />
      <CommandMenu open={cmd} onClose={() => setCmd(false)} />
    </div>
  );
}
