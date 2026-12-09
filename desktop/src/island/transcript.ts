// Which message in the conversation is Sir's transcript of the current voice turn.
import { isMessage, type ChatThread, type MessageData, type TimelineEvent } from "../lib/timeline";

/** Sir's message of the current turn, once it is in the conversation (it then fades in there). */
export function transcriptEvent(thread: ChatThread | null, transcript: string | null): TimelineEvent<MessageData> | null {
  if (!thread || !transcript) return null;
  const want = transcript.trim();
  for (let i = thread.events.length - 1; i >= 0; i -= 1) {
    const e = thread.events[i] as TimelineEvent;
    if (isMessage(e) && e.data.role === "user") return e.data.text.trim() === want ? e : null;
  }
  return null;
}
