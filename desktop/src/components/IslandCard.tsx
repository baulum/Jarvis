// Settings of the voice pill under the notch: Fn key, fallback key, auto-close and the Input Monitoring
// permission the Fn key needs. Stored by the Rust side in island.json (src-tauri/src/island.rs).
import { useEffect, useState, type ReactNode } from "react";
import { useAction } from "../hooks/useQuery";
import {
  islandStatus,
  openSystemSettings,
  requestInputMonitoring,
  saveIslandSettings,
  shortcutLabel,
  type IslandSettings,
  type IslandStatus,
} from "../island/native";
import { Button, Section, StatusText, Toggle } from "./ui";

const AUTO_CLOSE = [5, 8, 12, 20, 30, 60];

function Row({ title, detail, control }: { title: string; detail?: ReactNode; control: ReactNode }) {
  return (
    <div className="flex items-start gap-4 px-4 py-3">
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="text-sm text-ink">{title}</span>
        {detail && <span className="text-xs leading-relaxed text-ink-faint">{detail}</span>}
      </div>
      <div className="flex shrink-0 items-center gap-2 pt-0.5">{control}</div>
    </div>
  );
}

export function IslandCard() {
  const [status, setStatus] = useState<IslandStatus | null>(null);
  const act = useAction();

  useEffect(() => {
    void islandStatus().then(setStatus);
  }, []);

  if (!status?.supported) return null;
  const s = status.settings;
  const granted = status.input_monitoring === "granted";

  const save = (patch: Partial<IslandSettings>) =>
    void act.run("island", () => saveIslandSettings({ ...s, ...patch })).then((next) => next && setStatus(next));

  return (
    <Section title="Sprachpille" meta="Fn halten zum Sprechen, tippen für den Verlauf">
      <div className="flex flex-col divide-y divide-seam">
        <Row
          title="Fn-Taste"
          detail={
            <>
              Halten: Jarvis hört zu, bis du loslässt. Kurz tippen: die Pille zeigt das letzte Gespräch. Damit macOS die
              Taste nicht selbst belegt, unter Tastatur „Fn-Taste drücken für“ auf „Keine Aktion“ stellen.
            </>
          }
          control={
            <>
              <Button size="sm" variant="ghost" onClick={() => void openSystemSettings("keyboard")}>
                Tastatur
              </Button>
              <Toggle label="Fn-Taste verwenden" checked={s.fn_enabled} disabled={act.busy === "island"} onChange={(v) => save({ fn_enabled: v })} />
            </>
          }
        />
        {s.fn_enabled && (
          <Row
            title="Eingabenüberwachung"
            detail={
              granted ? (
                status.fn_watcher ? (
                  "Erteilt. Jarvis sieht nur, ob Fn gedrückt ist; Tastenanschläge werden weder gespeichert noch gesendet."
                ) : (
                  "Erteilt, die Fn-Taste startet in wenigen Sekunden. Falls nicht: Jarvis einmal neu starten."
                )
              ) : (
                "Ohne diese Berechtigung meldet macOS die Fn-Taste nicht an Jarvis. Datenschutz & Sicherheit › Eingabenüberwachung › J.A.R.V.I.S. einschalten. Bis dahin funktioniert der Ersatz-Kurzbefehl."
              )
            }
            control={
              granted ? (
                <StatusText tone="ok">Erteilt</StatusText>
              ) : (
                <>
                  <Button size="sm" variant="ghost" onClick={() => void openSystemSettings("input")}>
                    Einstellungen öffnen
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    onClick={() => void requestInputMonitoring().then(() => islandStatus()).then(setStatus)}
                  >
                    Anfordern
                  </Button>
                </>
              )
            }
          />
        )}
        <Row
          title="Ersatz-Kurzbefehl"
          detail={
            status.fallback_error && s.fallback_enabled
              ? `Nicht verfügbar: ${status.fallback_error}. Eine andere Taste wählen.`
              : "Funktioniert ohne Berechtigung und genauso: halten zum Sprechen, tippen für den Verlauf."
          }
          control={
            <>
              <select
                aria-label="Ersatz-Kurzbefehl"
                className="field h-8 w-auto py-0 text-[0.8125rem]"
                value={s.fallback_shortcut}
                disabled={!s.fallback_enabled || act.busy === "island"}
                onChange={(e) => save({ fallback_shortcut: e.target.value })}
              >
                {status.fallback_choices.map((k) => (
                  <option key={k} value={k}>
                    {shortcutLabel(k)}
                  </option>
                ))}
              </select>
              <Toggle label="Ersatz-Kurzbefehl verwenden" checked={s.fallback_enabled} disabled={act.busy === "island"} onChange={(v) => save({ fallback_enabled: v })} />
            </>
          }
        />
        <Row
          title="Automatisch schließen"
          detail="Nach dieser Zeit ohne Aktivität. Solange du sprichst, Jarvis antwortet oder der Zeiger auf der Pille liegt, bleibt sie offen."
          control={
            <select
              aria-label="Automatisch schließen nach"
              className="field h-8 w-auto py-0 text-[0.8125rem]"
              value={s.auto_close_s}
              disabled={act.busy === "island"}
              onChange={(e) => save({ auto_close_s: Number(e.target.value) })}
            >
              {(AUTO_CLOSE.includes(s.auto_close_s) ? AUTO_CLOSE : [...AUTO_CLOSE, s.auto_close_s].sort((a, b) => a - b)).map((n) => (
                <option key={n} value={n}>
                  {n} Sekunden
                </option>
              ))}
            </select>
          }
        />
      </div>
    </Section>
  );
}
