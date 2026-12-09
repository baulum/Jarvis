// First start (and every start until it is granted): the Fn key needs Input Monitoring. Sir gets a plain
// explanation first; the system prompt follows only once (macOS shows it once per app anyway).
import type { Toast } from "../store/app";
import { islandStatus, requestInputMonitoring, shortcutLabel, type IslandStatus } from "./native";

/** The hint to show, or null when nothing is missing. */
export function permissionNotice(s: IslandStatus | null): Omit<Toast, "id"> | null {
  if (!s?.supported || !s.settings.fn_enabled || s.input_monitoring === "granted") return null;
  const fallback = s.settings.fallback_enabled ? ` Bis dahin geht es mit ${shortcutLabel(s.settings.fallback_shortcut)}.` : "";
  return {
    tone: "warn",
    sticky: true,
    title: "Fn-Taste braucht die Eingabenüberwachung",
    body: `Damit Jarvis auf die Fn-Taste hört, in den Systemeinstellungen unter Datenschutz & Sicherheit › Eingabenüberwachung J.A.R.V.I.S. einschalten. Jarvis sieht dabei nur, ob Fn gedrückt ist.${fallback}`,
    action: { label: "Einstellungen", view: "settings" },
  };
}

let checked = false;

export async function checkIslandPermission(
  pushToast: (t: Omit<Toast, "id">) => void,
  status: () => Promise<IslandStatus | null> = islandStatus,
  request: () => Promise<boolean> = requestInputMonitoring,
): Promise<void> {
  if (checked) return;
  checked = true;
  const s = await status();
  const notice = permissionNotice(s);
  if (!notice || !s) return;
  pushToast(notice);
  if (!s.settings.permission_prompted) await request().catch(() => false);
}
