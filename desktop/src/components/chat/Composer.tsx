// The one input for Jarvis, used on the overview (large, centred) and below a conversation.
// Text with slash commands and attachments; voice right inside: the white button starts and stops listening,
// the mic button mutes. While Jarvis listens or speaks, the field turns into a live waveform of the real level.
import { AnimatePresence, motion } from "framer-motion";
import { ArrowUp, Loader2, Mic, MicOff, Square, TextCursorInput } from "lucide-react";
import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
import { useBrain } from "../../holo/store";
import { useAttachmentDraft } from "../../hooks/useAttachmentDraft";
import { useSlash } from "../../hooks/useSlash";
import { insertDictation, onDictation } from "../../lib/dictation";
import { logoAction } from "../../lib/voiceLogo";
import { api, useApp } from "../../store/app";
import { AttachButton, AttachmentTray, DropOverlay } from "./Attachments";

export interface ComposerHandle {
  focus: () => void;
}

/** Live level from the voice daemon, drawn as bars that scroll from right to left. */
function LiveWave({ source }: { source: "input" | "output" }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    let raf = 0;
    const hist = new Array<number>(64).fill(0);
    let smooth = 0;
    const draw = () => {
      raf = requestAnimationFrame(draw);
      const el = canvas.current;
      const ctx = el?.getContext("2d");
      if (!el || !ctx) return;
      const lv = useBrain.getState().level;
      const fresh = performance.now() - lv.ts < 500;
      const target = fresh ? Math.min(1, source === "input" ? lv.input * 3 : lv.output * 2.2) : 0.04;
      smooth += (target - smooth) * 0.3;
      hist.push(smooth);
      hist.shift();
      const w = el.width;
      const h = el.height;
      ctx.clearRect(0, 0, w, h);
      const bw = w / hist.length;
      ctx.fillStyle = "#ececec";
      hist.forEach((v, i) => {
        const bh = Math.max(3, v * h * 0.95);
        ctx.globalAlpha = 0.3 + (i / hist.length) * 0.7;
        const x = i * bw + bw * 0.25;
        const y = (h - bh) / 2;
        ctx.beginPath();
        ctx.roundRect(x, y, bw * 0.5, bh, bw * 0.25);
        ctx.fill();
      });
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [source]);
  return <canvas ref={canvas} width={512} height={64} className="h-8 w-64" aria-hidden />;
}

export const Composer = forwardRef<
  ComposerHandle,
  {
    sessionId: string | null;
    /** called with the session the message went to (a new one when sessionId was null) */
    onSent?: (sessionId: string) => void;
    onNew?: () => void;
    size?: "hero" | "dock";
    autoFocus?: boolean;
  }
>(function Composer({ sessionId, onSent, onNew, size = "dock", autoFocus = false }, ref) {
  const sendMessage = useApp((s) => s.sendMessage);
  const pushToast = useApp((s) => s.pushToast);
  const voice = useApp((s) => s.voice);
  const running = useApp((s) => Boolean(sessionId && s.threads[sessionId]?.running));
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [ptt, setPtt] = useState(false);
  const [dictating, setDictating] = useState<"off" | "recording" | "transcribing">("off");
  const dictatingRef = useRef(false);
  const input = useRef<HTMLTextAreaElement>(null);
  useImperativeHandle(ref, () => ({ focus: () => input.current?.focus() }), []);
  const onAttachErrors = useCallback(
    (errors: string[]) => pushToast({ tone: "bad", title: errors.length > 1 ? "Dateien nicht angehängt" : "Datei nicht angehängt", body: errors.join(" ") }),
    [pushToast],
  );
  const attach = useAttachmentDraft({ onErrors: onAttachErrors, scope: "window" });

  useEffect(() => {
    if (autoFocus) input.current?.focus();
  }, [autoFocus]);

  // grow with the text, up to a limit
  useEffect(() => {
    const el = input.current;
    if (!el) return;
    el.style.height = "0px";
    el.style.height = `${Math.min(el.scrollHeight, size === "hero" ? 240 : 200)}px`;
  }, [draft, size]);

  const slash = useSlash({ draft, setDraft, sessionId, sendText, onNew: () => onNew?.() });

  async function send() {
    const text = draft.trim();
    const withFiles = attach.items.length > 0;
    if ((!text && !withFiles) || sending) return;
    if (!withFiles && (await slash.tryRun(text))) return;
    setDraft("");
    await sendText(text, withFiles);
  }

  async function sendText(text: string, withFiles = false) {
    setSending(true);
    try {
      const files = withFiles ? await attach.upload() : [];
      const sid = await sendMessage(text, sessionId, files);
      if (withFiles) attach.clear();
      onSent?.(sid);
    } catch (e) {
      setDraft(text);
      pushToast({ tone: "bad", title: "Nachricht nicht gesendet", body: (e as Error).message });
    } finally {
      setSending(false);
    }
  }

  // What the logo does follows the daemon's state, not a local flag (a recording started by the wake word
  // must end with the next press, too).
  const action = logoAction({ online: Boolean(voice.connected), muted: Boolean(voice.muted), state: voice.state, localListening: ptt, running });

  async function toggleListening() {
    const on = action !== "stop_listening";
    setPtt(on);
    try {
      await api.voiceCommand(on ? "ptt_start" : "ptt_stop");
    } catch (e) {
      setPtt(false);
      pushToast({ tone: "bad", title: "Sprachsteuerung nicht erreichbar", body: (e as Error).message });
    }
  }

  async function stopAll() {
    setPtt(false);
    endDictation();
    try {
      await api.interruptChat(sessionId); // this chat's running answer and the speech, in one call
    } catch {
      await api.voiceCommand("interrupt").catch(() => undefined);
    }
  }

  function endDictation() {
    dictatingRef.current = false;
    setDictating("off");
  }

  async function toggleDictation() {
    if (dictatingRef.current) {
      setDictating("transcribing");
      try {
        await api.voiceCommand("dictate_stop");
      } catch (e) {
        endDictation();
        pushToast({ tone: "bad", title: "Diktat", body: (e as Error).message });
      }
      return;
    }
    dictatingRef.current = true;
    setDictating("recording");
    input.current?.focus();
    try {
      await api.voiceCommand("dictate_start");
    } catch (e) {
      endDictation();
      pushToast({ tone: "bad", title: "Diktat nicht gestartet", body: (e as Error).message });
    }
  }

  // the transcript arrives from the Core and lands in the field, editable and unsent
  useEffect(
    () =>
      onDictation((text) => {
        if (!dictatingRef.current) return;
        endDictation();
        const el = input.current;
        const start = el?.selectionStart ?? draft.length;
        const end = el?.selectionEnd ?? start;
        const res = insertDictation(draft, text, start, end);
        setDraft(res.value);
        requestAnimationFrame(() => {
          el?.focus();
          el?.setSelectionRange(res.caret, res.caret);
        });
      }),
    [draft],
  );

  // nothing may stay "dictating": when the daemon is idle again and no text came (silence, error), the button resets
  useEffect(() => {
    if (dictating !== "off" && voice.state && !["listening", "recording", "thinking"].includes(voice.state)) {
      const t = setTimeout(endDictation, 2500);
      return () => clearTimeout(t);
    }
  }, [dictating, voice.state]);

  // keyboard: Ctrl/Cmd + Shift + D starts and ends dictation
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.shiftKey && e.key.toLowerCase() === "d") {
        e.preventDefault();
        void toggleDictation();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  async function toggleMute() {
    try {
      await api.voiceCommand(voice.muted ? "unmute" : "mute");
    } catch (e) {
      pushToast({ tone: "bad", title: "Mikrofon", body: (e as Error).message });
    }
  }

  // the daemon ends a turn on its own: drop the local listening flag once it is idle again
  useEffect(() => {
    if (ptt && voice.state && !["listening", "recording"].includes(voice.state)) {
      const t = setTimeout(() => setPtt(false), 1200);
      return () => clearTimeout(t);
    }
  }, [ptt, voice.state]);

  const listening = voice.state === "listening" || voice.state === "recording" || ptt || dictating === "recording";
  const speaking = voice.state === "speaking";
  const voiceOk = Boolean(voice.connected) && !voice.muted;
  const hasContent = draft.trim().length > 0 || attach.items.length > 0;
  const thinkingVoice = voice.state === "thinking";
  const live = (listening || speaking || thinkingVoice) && !hasContent;
  const showStop = running || action === "interrupt";
  const hero = size === "hero";

  return (
    <motion.form
      layout
      transition={{ type: "spring", stiffness: 420, damping: 38 }}
      className={`relative w-full rounded-[28px] bg-field shadow-[0_0_0_1px_var(--color-seam)] transition-shadow focus-within:shadow-[0_0_0_1px_#565656] ${
        hero ? "px-3 pt-3 pb-2.5 shadow-[0_0_0_1px_var(--color-seam),0_24px_48px_-28px_rgba(0,0,0,0.9)]" : "px-2.5 pt-2.5 pb-2"
      }`}
      onSubmit={(e) => {
        e.preventDefault();
        void send();
      }}
      aria-label="Nachricht an Jarvis"
    >
      <DropOverlay active={attach.dragging} />
      {slash.menu}
      {attach.items.length > 0 && (
        <div className="px-2 pb-1">
          <AttachmentTray items={attach.items} onRemove={attach.remove} disabled={sending} />
        </div>
      )}
      <div className="relative">
        <textarea
          ref={input}
          rows={1}
          value={draft}
          onPaste={attach.onPaste}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (slash.onKeyDown(e)) return;
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              void send();
            }
            if (e.key === "Escape") (e.target as HTMLTextAreaElement).blur();
          }}
          placeholder={live ? "" : "Frag Jarvis, „/“ für Befehle, oder sag „Hey Jarvis“"}
          aria-label="Nachricht an Jarvis"
          className={`block w-full resize-none bg-transparent px-3 text-ink placeholder:text-ink-faint focus:outline-none ${hero ? "min-h-14 py-2 text-[1.0625rem]" : "min-h-10 py-1.5 text-base"}`}
        />
        <AnimatePresence>
          {live && (
            <motion.div
              key="live"
              initial={{ opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -4 }}
              transition={{ duration: 0.2 }}
              className="pointer-events-none absolute inset-0 flex items-center gap-3 px-3"
              aria-live="polite"
            >
              <LiveWave source={speaking ? "output" : "input"} />
              <span className="text-[0.9375rem] text-ink-dim">
                {speaking ? "Jarvis spricht …" : dictating === "recording" ? "Diktat läuft …" : voice.state === "thinking" ? "Denkt nach …" : "Ich höre zu …"}
              </span>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
      <div className="mt-1 flex items-center gap-1">
        <AttachButton onFiles={attach.add} disabled={sending} className="size-9 rounded-full" />
        <div className="ml-auto flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => void toggleMute()}
            disabled={!voice.connected}
            aria-label={voice.muted ? "Mikrofon einschalten" : "Mikrofon stummschalten"}
            title={!voice.connected ? "Sprachdienst nicht verbunden" : voice.muted ? "Mikrofon ist stumm" : "Mikrofon stummschalten"}
            className={`flex size-9 items-center justify-center rounded-full transition-[background-color,color,transform] hover:bg-plate-hi active:scale-95 disabled:opacity-35 ${voice.muted ? "text-ember" : "text-ink-dim hover:text-ink"}`}
          >
            {voice.muted ? <MicOff className="size-[18px]" strokeWidth={1.8} /> : <Mic className="size-[18px]" strokeWidth={1.8} />}
          </button>
          <button
            type="button"
            onClick={() => void toggleDictation()}
            disabled={!voiceOk || speaking}
            aria-label={dictating === "recording" ? "Diktat beenden" : "Diktieren"}
            aria-pressed={dictating === "recording"}
            title={!voiceOk ? "Sprachdienst nicht verbunden oder Mikrofon stumm" : dictating === "recording" ? "Diktat beenden (Strg/Cmd+Umschalt+D)" : "Diktieren: Text landet im Feld (Strg/Cmd+Umschalt+D)"}
            className={`flex size-9 items-center justify-center rounded-full transition-[background-color,color,transform] hover:bg-plate-hi active:scale-95 disabled:opacity-35 ${dictating === "recording" ? "bg-plate-hi text-ink" : "text-ink-dim hover:text-ink"}`}
          >
            {dictating === "transcribing" ? <Loader2 className="spin-slow size-[18px]" /> : <TextCursorInput className="size-[18px]" strokeWidth={1.8} />}
          </button>
          <AnimatePresence mode="popLayout" initial={false}>
            {hasContent ? (
              <motion.button
                key="send"
                type="submit"
                disabled={sending}
                initial={{ scale: 0.6, opacity: 0 }}
                animate={{ scale: 1, opacity: 1 }}
                exit={{ scale: 0.6, opacity: 0 }}
                transition={{ type: "spring", stiffness: 600, damping: 30 }}
                aria-label="Senden"
                className="flex size-9 items-center justify-center rounded-full bg-arc text-void hover:bg-white active:scale-95 disabled:opacity-40"
              >
                {sending ? <Loader2 className="spin-slow size-4" /> : <ArrowUp className="size-[18px]" strokeWidth={2.2} />}
              </motion.button>
            ) : showStop ? (
              <motion.button
                key="stop"
                type="button"
                initial={{ scale: 0.6, opacity: 0 }}
                animate={{ scale: 1, opacity: 1 }}
                exit={{ scale: 0.6, opacity: 0 }}
                transition={{ type: "spring", stiffness: 600, damping: 30 }}
                onClick={() => void stopAll()}
                aria-label={running ? "Antwort abbrechen" : speaking ? "Sprachausgabe stoppen" : "Abbrechen"}
                title={running ? "Antwort abbrechen (stoppt auch die Sprachausgabe)" : speaking ? "Sprachausgabe stoppen" : "Abbrechen"}
                className="flex size-9 items-center justify-center rounded-full bg-arc text-void hover:bg-white active:scale-95"
              >
                <Square className="size-3.5 fill-current" />
              </motion.button>
            ) : (
              <motion.button
                key="voice"
                type="button"
                initial={{ scale: 0.6, opacity: 0 }}
                animate={{ scale: 1, opacity: 1 }}
                exit={{ scale: 0.6, opacity: 0 }}
                transition={{ type: "spring", stiffness: 600, damping: 30 }}
                disabled={!voiceOk && !listening}
                onClick={() => void toggleListening()}
                aria-label={listening ? "Zuhören beenden" : "Sprechen"}
                aria-pressed={listening}
                title={voiceOk ? (listening ? "Zuhören beenden" : "Klicken und sprechen, oder einfach „Hey Jarvis“") : voice.muted ? "Mikrofon ist stumm" : "Sprachdienst nicht verbunden"}
                className={`flex h-9 items-center justify-center gap-[3px] rounded-full bg-arc text-void transition-[width,transform] hover:bg-white active:scale-95 disabled:opacity-35 ${listening ? "w-14" : "w-9"}`}
              >
                {[0.45, 0.8, 0.6, 0.35].map((h, i) => (
                  <span
                    key={i}
                    className={listening ? "level-bar" : "w-[3px] rounded-[2px] bg-current"}
                    style={{ height: `${h * 18}px`, animationDelay: `${i * 0.12}s` }}
                  />
                ))}
              </motion.button>
            )}
          </AnimatePresence>
        </div>
      </div>
      {slash.dialog}
    </motion.form>
  );
});
