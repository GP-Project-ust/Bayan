import { afterEach, describe, expect, it, vi } from "vitest";
import { streamChat } from "../chat/sse-client";

function installSession(): void {
  vi.stubGlobal("window", {
    localStorage: {
      getItem: (key: string) => (key === "bayan.auth.token" ? "test-token" : null),
    },
  });
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("streamChat", () => {
  it("يرسل معرّف المشهد المختار إلى نقطة SSE", async () => {
    installSession();
    const fetchMock = vi.fn().mockResolvedValue(
      new Response('event: final\ndata: {"conversation_id":"conversation-a","answer":"تم"}\n\n', {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      })
    );
    vi.stubGlobal("fetch", fetchMock);

    await streamChat(
      { question: "كم عدد الطلاب؟", scene_id: "v_students" },
      {},
      { baseUrl: "http://api.test" }
    );

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(JSON.parse(String(init.body))).toMatchObject({
      question: "كم عدد الطلاب؟",
      scene_id: "v_students",
    });
  });

  it("لا يرسل scene_id عند عدم اختيار مشهد", async () => {
    installSession();
    const fetchMock = vi.fn().mockResolvedValue(
      new Response('event: final\ndata: {"conversation_id":"conversation-a","answer":"تم"}\n\n', {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      })
    );
    vi.stubGlobal("fetch", fetchMock);

    await streamChat({ question: "كم عدد الطلاب؟" }, {}, { baseUrl: "http://api.test" });

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(JSON.parse(String(init.body))).not.toHaveProperty("scene_id");
  });
});
