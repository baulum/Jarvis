// Every place in the app, once: label, icon and the component that fills the main area.
// The sidebar, the command menu (⌘K) and slash commands all read from here.
import {
  AudioLines,
  Bell,
  BookOpenText,
  CalendarClock,
  Clapperboard,
  Cpu,
  House,
  KeyRound,
  ListChecks,
  MessageCircle,
  MessagesSquare,
  MonitorSmartphone,
  Plug,
  ScrollText,
  Send,
  Settings2,
  ShieldCheck,
  Sparkles,
  Target,
  Waypoints,
  Workflow,
  type LucideIcon,
} from "lucide-react";
import type { ComponentType } from "react";
import type { ViewId } from "../store/app";
import { AgentsView } from "../views/AgentsView";
import { LazyGraphView as GraphView } from "./LazyGraphView";
import { ApprovalsView } from "../views/ApprovalsView";
import { ConnectorsView } from "../views/ConnectorsView";
import { ConversationView } from "../views/ConversationView";
import { DevicesView } from "../views/DevicesView";
import { LogsView } from "../views/LogsView";
import { MemoryView } from "../views/MemoryView";
import { NotificationsView } from "../views/NotificationsView";
import { OverviewView } from "../views/OverviewView";
import { PermissionsView } from "../views/PermissionsView";
import { SalesView } from "../views/SalesView";
import { SchedulerView } from "../views/SchedulerView";
import { SettingsView } from "../views/SettingsView";
import { SkillsView } from "../views/SkillsView";
import { SocialView } from "../views/SocialView";
import { SystemView } from "../views/SystemView";
import { TasksView } from "../views/TasksView";
import { UptikView } from "../views/UptikView";
import { VoiceView } from "../views/VoiceView";
import { WhatsAppView } from "../views/WhatsAppView";


export interface ViewDef {
  id: ViewId;
  label: string;
  hint: string;
  icon: LucideIcon;
  component: ComponentType;
  keywords?: string[];
}

const def = (id: ViewId, label: string, icon: LucideIcon, component: ComponentType, hint: string, keywords: string[] = []): ViewDef => ({
  id,
  label,
  icon,
  component,
  hint,
  keywords,
});

export const VIEWS: Record<ViewId, ViewDef> = {
  home: def("home", "Überblick", House, OverviewView, "Was auf dich wartet und was gerade läuft", ["start", "dashboard", "übersicht"]),
  chat: def("chat", "Gespräch", MessagesSquare, ConversationView, "Gespräch mit Jarvis", ["chat", "verlauf"]),
  agents: def("agents", "Aufträge", ListChecks, AgentsView, "Coding-Jobs und Werkzeugaufrufe live", ["coding", "jobs", "agent-monitor", "claude"]),
  approvals: def("approvals", "Freigaben", ShieldCheck, ApprovalsView, "Aktionen, die deine Zustimmung brauchen", ["approval", "freigeben"]),
  scheduler: def("scheduler", "Zeitplaner", CalendarClock, SchedulerView, "Wiederkehrende Aufträge", ["cron", "termin", "wiederkehrend"]),
  memory: def("memory", "Gedächtnis", BookOpenText, MemoryView, "Notizen, Wissen und Regeln aus dem Vault", ["vault", "obsidian", "notizen", "regeln"]),
  graph: def("graph", "Wissensgraph", Waypoints, GraphView, "Gedächtnis und Aktivität als 3D-Netz", ["3d", "gehirn", "netzwerk", "graph"]),
  sales: def("sales", "Kundensuche", Target, SalesView, "Leads, Kampagnen und Entwürfe", ["leads", "kampagnen", "akquise", "lead-tool"]),
  social: def("social", "Social Media", Clapperboard, SocialView, "Videos produzieren und veröffentlichen", ["video", "reels", "tiktok", "instagram", "youtube"]),
  uptik: def("uptik", "UpTik", Send, UptikView, "Autopost für TikTok, Instagram und YouTube", ["autopost", "warteschlange"]),
  whatsapp: def("whatsapp", "WhatsApp", MessageCircle, WhatsAppView, "Chats, Nachrichten und Dateien", ["messenger", "qr"]),
  tasks: def("tasks", "Abläufe", Workflow, TasksView, "Mehrstufige Abläufe und ihre Schritte", ["tasks", "playbook", "aufgaben"]),
  skills: def("skills", "Skills", Sparkles, SkillsView, "Skills, Playbooks und Werkzeuge", ["claude skills", "werkzeuge"]),
  voice: def("voice", "Stimme", AudioLines, VoiceView, "Sprach-Pipeline, Weckwort und Weckroutine", ["mikrofon", "push-to-talk", "voice"]),
  connectors: def("connectors", "Connectoren", Plug, ConnectorsView, "Dienste verbinden und prüfen", ["lexware", "google", "telegram", "mcp"]),
  notifications: def("notifications", "Benachrichtigungen", Bell, NotificationsView, "Meldungen des Systems", ["meldungen"]),
  logs: def("logs", "Live-Logs", ScrollText, LogsView, "Protokoll des Cores in Echtzeit", ["protokoll", "log"]),
  system: def("system", "Systemstatus", Cpu, SystemView, "Komponenten, Ressourcen, Verbrauch", ["ressourcen", "status", "cpu"]),
  permissions: def("permissions", "Berechtigungen", KeyRound, PermissionsView, "Rollen, Risikostufen, macOS-Rechte", ["rollen", "risiko", "macos"]),
  devices: def("devices", "Geräte", MonitorSmartphone, DevicesView, "Device Agents und Verbindung", ["windows", "linux", "tailscale"]),
  settings: def("settings", "Einstellungen", Settings2, SettingsView, "Konfiguration, Personas und Updates", ["config", "persona"]),
};

/** Sidebar order. Main work first; areas and system folded into groups. */
export const NAV_MAIN: ViewId[] = ["home", "agents", "approvals", "scheduler", "memory"];
export const NAV_AREAS: ViewId[] = ["sales", "social", "uptik", "whatsapp", "tasks", "skills", "graph"];
export const NAV_SYSTEM: ViewId[] = ["voice", "connectors", "notifications", "logs", "system", "permissions", "devices", "settings"];
