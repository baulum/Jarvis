// Chats run side by side: the Stopp of one chat names its conversation, so the core stops only that answer.
import { describe, expect, it, vi } from "vitest";
import { createApi } from "./api";

function client() {
  const fetchImpl = vi.fn(async () => new Response(JSON.stringify({ interrupted: true }), { status: 200 }));
  const api = createApi({ baseUrl: "http://core", getToken: () => "tok", fetchImpl: fetchImpl as unknown as typeof fetch });
  const url = (i = 0) => (fetchImpl.mock.calls[i] as unknown as [string, RequestInit])[0];
  const init = (i = 0) => (fetchImpl.mock.calls[i] as unknown as [string, RequestInit])[1];
  return { api, url, init };
}

describe("interruptChat", () => {
  it("stops only the answer of the chat it was pressed in", async () => {
    const { api, url, init } = client();
    await expect(api.interruptChat("6f1c2b4e-0000-4000-8000-000000000001")).resolves.toEqual({ interrupted: true });
    expect(url()).toBe("http://core/api/chat/interrupt?session_id=6f1c2b4e-0000-4000-8000-000000000001");
    expect(init().method).toBe("POST");
  });

  it("without a conversation (new, still empty chat) it asks the core to stop whatever runs", async () => {
    const { api, url } = client();
    await api.interruptChat(null);
    await api.interruptChat();
    expect(url(0)).toBe("http://core/api/chat/interrupt");
    expect(url(1)).toBe("http://core/api/chat/interrupt");
  });
});
