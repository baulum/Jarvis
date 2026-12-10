// What a press on the animated voice logo (chat input, voice view) does. One rule for every place, so the logo
// never depends on a local flag: it follows what the voice daemon reports.
//   Jarvis thinks or speaks → stop at once (speech, queue, agent run), then listening
//   Sir is being recorded   → end the recording, the utterance is processed
//   ready                   → start listening
export type LogoAction = "interrupt" | "stop_listening" | "start_listening" | "none";

export function logoAction(a: { online: boolean; muted: boolean; state: string | undefined; localListening?: boolean; running?: boolean }): LogoAction {
  if (!a.online) return "none";
  if (a.state === "speaking" || a.state === "thinking" || a.state === "recording") return "interrupt";
  if (a.state === "listening" || a.localListening) return "stop_listening";
  if (a.running) return "interrupt"; // the answer is still being written (typed or spoken)
  if (a.muted) return "none";
  return "start_listening";
}
