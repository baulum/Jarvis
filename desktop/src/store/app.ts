// Global app state (zustand). Bus events are folded in here; views read slices.
import { create } from "zustand";
import { setSnapshotLoader, useBrain } from "../holo/store";
import { ApiError, CORE_URL, createApi } from "../lib/api";
import { attachmentKey, type AttachmentInfo } from "../lib/attachments";
import { BUILD_COMMIT, staleBuildNotice } from "../lib/build";
import { nativeLog, nativeNotify } from "../lib/native";
import { RealtimeClient, type ConnectionState } from "../lib/realtime";
import { applyToolEvent, applyVoiceStatus, pushBounded, type LiveToolCall } from "../lib/reducers";
import {
  addOptimisticUser,
  applyChatEvent,
  applyDeltas,
  emptyThread,
  isMessage,
  mergeServer,
  setCheck,
  type ChatThread,
  type MessageData,
} from "../lib/timeline";
import { emitDictation } from "../lib/dictation";
import { notificationTarget } from "../lib/targets";
import type { Approval, BusEvent, CodingLogLine, LogEntry, SystemStatus, VoiceState } from "../lib/types";

export type ViewId =
  | "home"
  | "chat"
  | "graph"
  | "voice"
  | "tasks"
  | "approvals"
  | "agents"
  | "logs"
  | "memory"
  | "connectors"
  | "skills"
  | "scheduler"
  | "notifications"
  | "settings"
  | "permissions"
  | "devices"
  | "whatsapp"
  | "social"
  | "uptik"
  | "sales"
  | "system";

/** A view, optionally with the job/task to select in it. */
export interface ViewTarget {
  view: ViewId;
  job?: string;
  task?: string;
}

export interface Toast {
  id: string;
  tone: "info" | "ok" | "warn" | "bad";
  title: string;
  body?: string;
  action?: ViewTarget & { label: string };
  /** buttons that run code instead of switching view (e.g. "Öffnen", "Im Finder zeigen") */
  runs?: { label: string; onClick: () => void }[];
  /** stays until Sir closes it */
  sticky?: boolean;
}

/** Event families views can watch to refetch when something relevant changed. */
export type Topic =
  | "task"
  | "approval"
  | "coding"
  | "schedule"
  | "memory"
  | "connector"
  | "notification"
  | "session"
  | "whatsapp"
  | "social"
  | "uptik"
  | "system";

const LIVE_LOG_MAX = 3000;

interface AppState {
  token: string | null;
  tokenError: string | null;
  /** Core address: the local Core (CORE_URL) or a remote one (desktop app as client, browser client). */
  coreUrl: string;
  /** true when the Core runs on another computer (no local services; Finder/Explorer actions hidden). */
  remote: boolean;
  connection: ConnectionState;
  principal: { label: string; role: string } | null;
  status: SystemStatus | null;
  statusError: string | null;
  greeting: string | null;
  voice: VoiceState;
  view: ViewId;
  threads: Record<string, ChatThread>;
  activeSessionId: string | null;
  liveTools: LiveToolCall[];
  logs: LogEntry[];
  logsPaused: boolean;
  toasts: Toast[];
  pendingApprovals: Approval[];
  versions: Record<Topic, number>;
  taskInputFields: Record<string, string[]>;
  codingLive: Record<string, CodingLogLine[]>;
  /** approval id -> chat session id (the REST approval rows do not carry the session). */
  approvalSessions: Record<string, string>;
  unread: number;
  /** session id -> model chosen for the latest turn (from chat.model events). */
  turnModels: Record<string, { model: string; reason: string }>;
  /** Job/task a notification pointed at; the agents/tasks view selects it (seq: same target again → reselect). */
  focus: { job?: string; task?: string; seq: number };

  setView: (v: ViewId) => void;
  openTarget: (t: ViewTarget) => void;
  setToken: (t: string | null, err?: string | null) => void;
  setConnection: (c: { baseUrl: string; token: string; remote: boolean }) => void;
  setActiveSession: (sid: string | null) => void;
  setThread: (t: ChatThread) => void;
  pushToast: (t: Omit<Toast, "id">) => void;
  dismissToast: (id: string) => void;
  setLogsPaused: (p: boolean) => void;
  clearLiveLogs: () => void;
  refreshStatus: () => Promise<void>;
  refreshApprovals: () => Promise<void>;
  refreshUnread: () => Promise<void>;
  /** Loads the newest turns of a conversation (or, with `older`, the page before the oldest shown). */
  loadThread: (sid: string, older?: boolean) => Promise<void>;
  /** Sends a message (with already uploaded attachments); returns the session id it went to. */
  sendMessage: (text: string, sid: string | null, attachments?: AttachmentInfo[]) => Promise<string>;
  toggleCheck: (sid: string, eventId: string, index: number, checked: boolean) => Promise<void>;
}

const PAGE_TURNS = 40;

export const useApp = create<AppState>((set, get) => ({
  token: null,
  tokenError: null,
  coreUrl: CORE_URL,
  remote: false,
  connection: "idle",
  principal: null,
  status: null,
  statusError: null,
  greeting: null,
  voice: {},
  view: "home",
  threads: {},
  activeSessionId: null,
  liveTools: [],
  logs: [],
  logsPaused: false,
  toasts: [],
  pendingApprovals: [],
  versions: {
    task: 0,
    approval: 0,
    coding: 0,
    schedule: 0,
    memory: 0,
    connector: 0,
    notification: 0,
    session: 0,
    whatsapp: 0,
    social: 0,
    uptik: 0,
    system: 0,
  },
  taskInputFields: {},
  codingLive: {},
  approvalSessions: {},
  unread: 0,
  turnModels: {},
  focus: { seq: 0 },

  // Views fill the main area of the shell; toasts, slash commands and buttons all go through here.
  setView: (view) => set({ view }),
  openTarget: ({ view, job, task }) => {
    set((s) => ({ focus: { job, task, seq: s.focus.seq + 1 } }));
    get().setView(view);
  },
  setToken: (token, err = null) => set({ token, tokenError: err }),
  setConnection: (c) => set({ coreUrl: c.baseUrl, token: c.token, remote: c.remote, tokenError: null }),
  setActiveSession: (activeSessionId) => set({ activeSessionId }),
  setThread: (t) => set((s) => ({ threads: { ...s.threads, [t.sessionId]: t } })),
  pushToast: (t) => {
    const id = `t-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
    set((s) => ({ toasts: [...s.toasts.slice(-4), { ...t, id }] }));
    if (!t.sticky) setTimeout(() => get().dismissToast(id), t.tone === "bad" ? 9000 : 6000);
  },
  dismissToast: (id) => set((s) => ({ toasts: s.toasts.filter((x) => x.id !== id) })),
  setLogsPaused: (logsPaused) => set({ logsPaused }),
  clearLiveLogs: () => set({ logs: [] }),

  refreshStatus: async () => {
    try {
      const status = await api.systemStatus();
      set((s) => ({
        status,
        statusError: null,
        // the REST snapshot is authoritative for connectivity; keep live level from events
        voice: { ...s.voice, ...(status.voice ?? {}), level: s.voice.level ?? status.voice?.level ?? null },
      }));
    } catch (e) {
      set({ statusError: e instanceof ApiError ? e.message : String(e) });
    }
  },
  refreshApprovals: async () => {
    try {
      set({ pendingApprovals: await api.approvals("pending") });
    } catch {
      // surfaced in the approvals view itself
    }
  },
  loadThread: async (sid, older = false) => {
    const cur = get().threads[sid] ?? emptyThread(sid);
    const firstSeq = cur.events.find((e) => !e.local)?.seq;
    const res = await api.sessionEvents(sid, { turns: PAGE_TURNS, beforeSeq: older ? firstSeq : undefined });
    flushDeltas(); // buffered text first, then the snapshot: nothing is applied twice or lost
    const latest = get().threads[sid] ?? emptyThread(sid);
    get().setThread(mergeServer(latest, res.events, res.has_more, older));
  },
  sendMessage: async (text, sid, attachments = []) => {
    const res = await api.sendChat(text, sid, attachments);
    const t = get().threads[res.session_id] ?? emptyThread(res.session_id);
    // the server's copy may already be here (fast core): then no optimistic copy, it would never be replaced
    const lastUser = [...t.events].reverse().find((e) => isMessage(e) && !e.local && e.data.role === "user");
    const echoed =
      lastUser !== undefined &&
      (lastUser.data as MessageData).text === text &&
      attachmentKey((lastUser.data as MessageData).attachments) === attachmentKey(attachments) &&
      Date.now() - lastUser.ts < 15_000;
    get().setThread(echoed ? { ...t, running: true } : addOptimisticUser(t, text, attachments));
    return res.session_id;
  },
  toggleCheck: async (sid, eventId, index, checked) => {
    const before = get().threads[sid];
    if (before) get().setThread(setCheck(before, eventId, index, checked));
    try {
      await api.setCheck(sid, eventId, index, checked);
    } catch (e) {
      const now = get().threads[sid];
      if (now) get().setThread(setCheck(now, eventId, index, !checked));
      get().pushToast({ tone: "bad", title: "Haken nicht gespeichert", body: (e as Error).message });
    }
  },
  refreshUnread: async () => {
    try {
      const rows = await api.notifications(true);
      // recover approval -> session links from approval notifications
      const links: Record<string, string> = {};
      for (const n of rows) {
        const aid = n.data?.approval_id;
        const sid = n.data?.session_id;
        if (typeof aid === "string" && typeof sid === "string") links[aid] = sid;
      }
      set((s) => ({ unread: rows.length, approvalSessions: { ...links, ...s.approvalSessions } }));
    } catch {
      // non-critical badge
    }
  },
}));

export const api = createApi({ getBaseUrl: () => useApp.getState().coreUrl, getToken: () => useApp.getState().token });

function bump(topic: Topic) {
  useApp.setState((s) => ({ versions: { ...s.versions, [topic]: s.versions[topic] + 1 } }));
}

// Debounce helper so bursts of events trigger one refetch.
const timers = new Map<string, ReturnType<typeof setTimeout>>();
function debounce(key: string, ms: number, fn: () => void) {
  const t = timers.get(key);
  if (t) clearTimeout(t);
  timers.set(
    key,
    setTimeout(() => {
      timers.delete(key);
      fn();
    }, ms),
  );
}

// Streaming text arrives token by token. It is buffered and applied at most every 50 ms in one store update,
// which keeps long answers smooth (one Markdown parse per frame instead of per token).
const DELTA_FLUSH_MS = 50;
const deltaBuf = new Map<string, Map<string, string>>(); // session -> item id -> text
let deltaTimer: ReturnType<typeof setTimeout> | null = null;

function bufferDelta(sid: string, eventId: string, text: string) {
  const perSession = deltaBuf.get(sid) ?? new Map<string, string>();
  perSession.set(eventId, (perSession.get(eventId) ?? "") + text);
  deltaBuf.set(sid, perSession);
  deltaTimer ??= setTimeout(flushDeltas, DELTA_FLUSH_MS);
}

export function flushDeltas(): void {
  if (deltaTimer) clearTimeout(deltaTimer);
  deltaTimer = null;
  if (deltaBuf.size === 0) return;
  const threads = { ...useApp.getState().threads };
  for (const [sid, deltas] of deltaBuf) {
    const t = threads[sid];
    if (t) threads[sid] = { ...applyDeltas(t, deltas), running: true };
  }
  deltaBuf.clear();
  useApp.setState({ threads });
}

export function handleBusEvent(ev: BusEvent): void {
  useBrain.getState().onEvent(ev); // live layer of the brain (tool calls, recalls, jobs …)
  if (ev.type === "voice.level") return;
  const st = useApp.getState();
  const d = ev.data as Record<string, unknown>;
  const type = ev.type;

  if (type === "chat.model") {
    const sid = typeof d.session_id === "string" ? d.session_id : null;
    if (sid) useApp.setState((s) => ({ turnModels: { ...s.turnModels, [sid]: { model: String(d.model), reason: String(d.reason ?? "") } } }));
    return;
  }
  if (
    type === "agent.model" ||
    type === "agent.usage" ||
    type === "backup.finished" ||
    type === "app_update.status" ||
    type === "persona.changed"
  ) {
    bump("system");
    return;
  }
  if (type === "device.connected" || type === "device.disconnected") {
    bump("system");
    const name = typeof d.name === "string" ? d.name : "Gerät";
    st.pushToast({ tone: type === "device.connected" ? "ok" : "warn", title: type === "device.connected" ? `${name} verbunden` : `${name} getrennt` });
    return;
  }
  if (type.startsWith("chat.")) {
    const sid = typeof d.session_id === "string" ? d.session_id : null;
    if (sid && (type === "chat.delta" || type === "chat.thinking")) {
      if (typeof d.event_id === "string" && typeof d.text === "string") bufferDelta(sid, d.event_id, d.text);
    } else if (sid) {
      flushDeltas(); // keep the event order: buffered text belongs before this event
      const threads = useApp.getState().threads;
      const thread = threads[sid] ?? emptyThread(sid);
      const next = applyChatEvent(thread, ev);
      if (next !== thread || !threads[sid]) st.setThread(next);
    }
    if (type === "chat.done" || type === "chat.user") debounce("sessions", 400, () => bump("session"));
    return;
  }
  if (type === "session.created") {
    bump("session");
    return;
  }
  if (type === "tool.started" || type === "tool.finished") {
    useApp.setState((s) => ({ liveTools: applyToolEvent(s.liveTools, ev) }));
    return;
  }
  if (type === "voice.status") {
    useApp.setState((s) => ({ voice: applyVoiceStatus(s.voice, ev) }));
    return;
  }
  if (type === "voice.dictation") {
    if (typeof d.text === "string") emitDictation(d.text);
    return;
  }
  if (type === "voice.wakeup") {
    // the wake-up routine ran (voice or test): never let a missing MP3 or program fail silently
    bump("system");
    const failed = Array.isArray(d.failed) ? (d.failed as { app?: unknown; reason?: unknown }[]) : [];
    const lines = [
      ...(typeof d.sound_error === "string" && d.sound_error ? [d.sound_error] : []),
      ...failed.map((f) => `${String(f.app ?? "?")}: ${String(f.reason ?? "nicht geöffnet")}`),
    ];
    if (lines.length) st.pushToast({ tone: "warn", title: "Weckroutine unvollständig", body: lines.join(" · ") });
    return;
  }
  if (type.startsWith("task.")) {
    if (type === "task.input_required" && typeof d.task_id === "string" && Array.isArray(d.fields)) {
      const fields = (d.fields as unknown[]).map(String);
      useApp.setState((s) => ({ taskInputFields: { ...s.taskInputFields, [d.task_id as string]: fields } }));
    }
    bump("task");
    debounce("status", 600, () => void st.refreshStatus());
    return;
  }
  if (type.startsWith("approval.")) {
    bump("approval");
    void st.refreshApprovals();
    debounce("status", 300, () => void st.refreshStatus());
    if (type === "approval.requested") {
      if (typeof d.approval_id === "string" && typeof d.session_id === "string") {
        useApp.setState((s) => ({ approvalSessions: { ...s.approvalSessions, [d.approval_id as string]: d.session_id as string } }));
      }
      st.pushToast({
        tone: "warn",
        title: "Freigabe erforderlich",
        body: String(d.summary ?? d.tool ?? ""),
        action: { label: "Ansehen", view: "approvals" },
      });
    }
    return;
  }
  if (type === "coding.progress" && typeof d.job_id === "string") {
    const line: CodingLogLine = {
      type: String(d.type ?? "event"),
      ts: typeof d.ts === "string" ? d.ts : ev.ts,
      text: typeof d.text === "string" ? d.text : undefined,
      tool: typeof d.tool === "string" ? d.tool : undefined,
      detail: typeof d.detail === "string" ? d.detail : undefined,
    };
    useApp.setState((s) => ({
      codingLive: { ...s.codingLive, [d.job_id as string]: pushBounded(s.codingLive[d.job_id as string] ?? [], line, 500) },
    }));
    debounce(`coding-progress:${d.job_id as string}`, 400, () => bump("coding")); // monitor refetches its snapshot
    return;
  }
  if (type.startsWith("coding.")) {
    bump("coding");
    return;
  }
  if (type.startsWith("schedule.")) {
    bump("schedule");
    return;
  }
  if (type.startsWith("memory.")) {
    debounce("memory", 500, () => bump("memory"));
    return;
  }
  if (type === "connector.health") {
    debounce("connector", 500, () => bump("connector"));
    debounce("status", 800, () => void st.refreshStatus());
    return;
  }
  if (type === "notification") {
    bump("notification");
    useApp.setState((s) => ({ unread: s.unread + 1 }));
    const title = String(d.title ?? "Benachrichtigung");
    const body = String(d.body ?? "");
    const level = String(d.level ?? "info");
    const target = notificationTarget(String(d.event ?? ""), d.data as Record<string, unknown> | undefined);
    // approval toasts are raised by approval.requested already
    if (d.event !== "approval.requested") {
      st.pushToast({
        tone: level === "error" || level === "critical" ? "bad" : level === "warning" ? "warn" : "info",
        title,
        body,
        action: target ? { label: "Öffnen", ...target } : undefined,
      });
    }
    // a click on the system notification brings the app up on the job, task or approval it is about
    void nativeNotify(title, body, target ? () => useApp.getState().openTarget(target) : undefined).catch(() => undefined);
    return;
  }
  if (type === "system.killswitch") {
    bump("system");
    void st.refreshStatus();
    st.pushToast({
      tone: d.engaged ? "bad" : "ok",
      title: d.engaged ? "Not-Aus aktiviert" : "Not-Aus aufgehoben",
      body: d.engaged ? String(d.reason ?? "") : undefined,
    });
    return;
  }
  if (type.startsWith("whatsapp.")) {
    // chats are private: the bus carries ids and states only, the view refetches what it shows
    debounce("whatsapp", type === "whatsapp.send_progress" ? 50 : 300, () => bump("whatsapp"));
    if (type === "whatsapp.status") {
      debounce("connector", 500, () => bump("connector"));
      const state = String(d.state ?? "");
      if (state === "logged_out" || state === "replaced" || (state === "error" && d.error)) {
        st.pushToast({ tone: "warn", title: "WhatsApp getrennt", body: String(d.error ?? ""), action: { label: "Öffnen", view: "whatsapp" } });
      }
    }
    return;
  }
  if (type.startsWith("social.")) {
    debounce("social", 300, () => bump("social"));
    return;
  }
  if (type.startsWith("uptik.")) {
    // ids and states only; the view refetches. A stopped account also arrives as a notification.
    debounce("uptik", 300, () => bump("uptik"));
    if (type === "uptik.circuit") debounce("connector", 500, () => bump("connector"));
    return;
  }
  if (type.startsWith("telephony.")) {
    debounce("status", 500, () => void st.refreshStatus());
  }
}

export function handleLog(entry: LogEntry): void {
  if (useApp.getState().logsPaused) return;
  useApp.setState((s) => ({ logs: pushBounded(s.logs, entry, LIVE_LOG_MAX) }));
}

let buildChecked = false;

/** Once per app start: says so when this app is older than the UI code the core runs from. */
export async function checkDesktopBuild(commit: string = BUILD_COMMIT): Promise<void> {
  if (buildChecked || !commit) return;
  buildChecked = true;
  try {
    const notice = staleBuildNotice(await api.desktopBuild(commit));
    if (notice) useApp.getState().pushToast({ tone: "warn", ...notice, sticky: true });
  } catch {
    buildChecked = false; // core not reachable yet (or older): asked again on the next connect
  }
}

let client: RealtimeClient | null = null;

export interface RealtimeStartOptions {
  /** live log lines (the main window's log view); the voice pill does without */
  logs?: boolean;
  /** compare the app build with the Core's UI code once (main window only) */
  checkBuild?: boolean;
  /** extra listener after the store has folded the event in (the voice pill: transcripts, failed turns) */
  onEvent?: (ev: BusEvent) => void;
}

export function startRealtime(opts: RealtimeStartOptions = {}): RealtimeClient {
  if (client) return client;
  const { logs = true, checkBuild = true, onEvent } = opts;
  setSnapshotLoader((since, boot) => api.activity(since, boot));
  client = new RealtimeClient({
    baseUrl: useApp.getState().coreUrl,
    logs,
    getToken: () => useApp.getState().token,
    onEvent: onEvent
      ? (ev) => {
          handleBusEvent(ev);
          onEvent(ev);
        }
      : handleBusEvent,
    onLog: handleLog,
    onState: (connection) => {
      useApp.setState({ connection });
      useBrain.getState().setConnection(connection); // pauses the live brain; "open" resynchronises it
    },
    onOpen: (hello) => {
      useApp.setState({ principal: { label: hello.principal, role: hello.role } });
      nativeLog(`ws connected as role=${hello.role}`);
      // resync anything we may have missed while disconnected
      const st = useApp.getState();
      void st.refreshStatus();
      void st.refreshApprovals();
      void st.refreshUnread();
      if (checkBuild && !import.meta.env.DEV) void checkDesktopBuild(); // the dev server reloads changed code by itself
      // events sent while the socket was down are in the stored timeline: merge them back in, by seq
      if (st.activeSessionId && st.threads[st.activeSessionId]?.loaded) void st.loadThread(st.activeSessionId).catch(() => undefined);
      (Object.keys(st.versions) as Topic[]).forEach(bump);
    },
  });
  client.start();
  return client;
}
