// One conversation, ChatGPT style: a centred column, Sir's messages as bubbles on the right, Jarvis' answers as
// open text with live tool steps, approvals inline. A new conversation starts empty with the composer in the middle.
// Above the composer a slim strip shows what runs and what waits, so the work never leaves sight.
import { AnimatePresence, motion } from "framer-motion";
import { ArrowDown } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { ApprovalCard } from "../components/ApprovalCard";
import { ChatTimeline } from "../components/chat/ChatTimeline";
import { Composer } from "../components/chat/Composer";
import { StatusRing } from "../components/StatusRing";
import { EmptyState, ErrorState, Skeleton } from "../components/ui";
import { useStickToBottom } from "../hooks/useStickToBottom";
import { useWork } from "../hooks/useWork";
import { emptyThread } from "../lib/timeline";
import { useApp } from "../store/app";

const ease = [0.16, 1, 0.3, 1] as const;

function WorkStrip() {
  const work = useWork();
  const pending = useApp((s) => s.pendingApprovals.length);
  const setView = useApp((s) => s.setView);
  const running = work.running.filter((w) => w.status === "running");
  if (!running.length && !pending) return null;
  return (
    <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="mb-2 flex flex-wrap items-center gap-2">
      {running.length > 0 && (
        <button
          type="button"
          onClick={() => setView("agents")}
          className="flex h-8 max-w-full items-center gap-2 rounded-full bg-plate px-3 text-[0.8125rem] text-ink-dim shadow-[0_0_0_1px_var(--color-seam)] transition-colors hover:text-ink"
        >
          <StatusRing status="running" size={15} />
          <span className="font-medium text-ink">{running.length === 1 ? "1 läuft" : `${running.length} laufen`}</span>
          <span className="truncate">{running.map((w) => w.title).join(" · ")}</span>
        </button>
      )}
      {pending > 0 && (
        <button
          type="button"
          onClick={() => setView("approvals")}
          className="flex h-8 items-center gap-2 rounded-full bg-plate px-3 text-[0.8125rem] text-ember shadow-[0_0_0_1px_var(--color-seam)] transition-colors hover:bg-ember-deep"
        >
          <span className="wait-dot" />
          {pending === 1 ? "1 Freigabe" : `${pending} Freigaben`}
        </button>
      )}
    </motion.div>
  );
}

export function ConversationView() {
  const sessionId = useApp((s) => s.activeSessionId);
  return <Conversation key={sessionId ?? "new"} sessionId={sessionId} />;
}

function Conversation({ sessionId }: { sessionId: string | null }) {
  const thread = useApp((s) => (sessionId ? s.threads[sessionId] : undefined));
  const loadThread = useApp((s) => s.loadThread);
  const setActive = useApp((s) => s.setActiveSession);
  const pending = useApp((s) => s.pendingApprovals);
  const approvalSessions = useApp((s) => s.approvalSessions);
  const pushToast = useApp((s) => s.pushToast);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const events = thread?.events;
  const { ref: scrollRef, onScroll, atBottom, toBottom, keepPosition } = useStickToBottom<HTMLDivElement>(events);
  const loading = Boolean(sessionId) && !thread?.loaded && !loadError;
  const empty = !events || events.length === 0;
  const sessionApprovals = useMemo(() => pending.filter((a) => sessionId && approvalSessions[a.id] === sessionId), [pending, approvalSessions, sessionId]);

  useEffect(() => {
    if (!sessionId || useApp.getState().threads[sessionId]?.loaded) return;
    let cancelled = false;
    loadThread(sessionId).catch((e: Error) => !cancelled && setLoadError(e.message));
    return () => {
      cancelled = true;
    };
  }, [sessionId, loadThread]);

  async function loadOlder() {
    if (!sessionId) return;
    setLoadingOlder(true);
    keepPosition();
    try {
      await loadThread(sessionId, true);
    } catch (e) {
      pushToast({ tone: "bad", title: "Ältere Nachrichten nicht geladen", body: (e as Error).message });
    } finally {
      setLoadingOlder(false);
    }
  }

  const fresh = !sessionId && empty;

  return (
    <div className="relative flex h-full min-w-0 flex-col">
      <AnimatePresence mode="wait" initial={false}>
        {fresh ? (
          <motion.div
            key="fresh"
            exit={{ opacity: 0, transition: { duration: 0.12 } }}
            className="flex min-h-0 flex-1 flex-col items-center justify-center px-6 pb-[12vh]"
          >
            <motion.h1 initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6, ease }} className="type-display text-[1.75rem] text-ink">
              Neues Gespräch
            </motion.h1>
            <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6, ease, delay: 0.05 }} className="mt-7 w-full max-w-[48rem]">
              <Composer size="hero" sessionId={null} autoFocus onSent={(sid) => setActive(sid)} onNew={() => setActive(null)} />
            </motion.div>
            <p className="mt-3 text-[0.8125rem] text-ink-faint">Aktionen mit Außenwirkung kommen als Freigabe in diesen Verlauf.</p>
          </motion.div>
        ) : (
          <motion.div key="thread" initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex min-h-0 flex-1 flex-col">
            <div ref={scrollRef} onScroll={onScroll} className="min-h-0 flex-1 overflow-y-auto [overflow-anchor:none]">
              <div className="mx-auto flex w-full max-w-[48rem] flex-col gap-7 px-6 pt-6 pb-10">
                {loading && <Skeleton rows={6} />}
                {loadError && (
                  <ErrorState
                    message={loadError}
                    onRetry={() => {
                      if (!sessionId) return;
                      setLoadError(null);
                      loadThread(sessionId).catch((e: Error) => setLoadError(e.message));
                    }}
                  />
                )}
                {sessionId && !loading && !loadError && empty && <EmptyState title="Dieses Gespräch ist leer." />}
                <ChatTimeline thread={thread ?? emptyThread(sessionId ?? "new")} onLoadOlder={() => void loadOlder()} loadingOlder={loadingOlder} />
                <AnimatePresence>
                  {sessionApprovals.map((a) => (
                    <motion.div key={a.id} layout initial={{ opacity: 0, y: 14, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, scale: 0.98 }} transition={{ type: "spring", stiffness: 420, damping: 34 }}>
                      <ApprovalCard approval={a} compact />
                    </motion.div>
                  ))}
                </AnimatePresence>
              </div>
            </div>
            <AnimatePresence>
              {!atBottom && (
                <motion.button
                  type="button"
                  initial={{ opacity: 0, y: 8, scale: 0.9 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0, y: 8, scale: 0.9 }}
                  onClick={() => toBottom()}
                  aria-label="Zum Ende"
                  className="absolute bottom-36 left-1/2 flex size-9 -translate-x-1/2 items-center justify-center rounded-full border border-seam-hi bg-void text-ink shadow-lg shadow-black/50 hover:bg-plate"
                >
                  <ArrowDown className="size-4" />
                </motion.button>
              )}
            </AnimatePresence>
            <div className="mx-auto w-full max-w-[48rem] px-6 pb-4">
              <WorkStrip />
              <Composer
                sessionId={sessionId}
                onSent={(sid) => {
                  toBottom(false);
                  if (sid !== sessionId) setActive(sid);
                }}
                onNew={() => setActive(null)}
              />
              <p className="mt-2 text-center text-2xs text-ink-faint">Jarvis kann Fehler machen. Aktionen mit Risiko laufen nur nach deiner Freigabe.</p>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
