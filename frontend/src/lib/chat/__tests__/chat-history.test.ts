import { afterEach, describe, expect, it, vi } from "vitest";
import type { ChatMessage } from "@/types";
import {
  SIDEBAR_PREVIEW_COUNT,
  conversationTitle,
  deleteConversation,
  formatRelativeTime,
  listConversations,
  loadConversation,
  newConversationId,
  recentConversations,
  saveConversation,
} from "../chat-history";

/** تخزين محلي زائف معزول لكل اختبار. */
function installStorage(): Map<string, string> {
  const values = new Map<string, string>();
  vi.stubGlobal("window", {
    localStorage: {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => values.set(key, value),
      removeItem: (key: string) => values.delete(key),
    },
  });
  return values;
}

function userMessage(content: string): ChatMessage {
  return { id: `u-${content}`, role: "user", content, timestamp: 1700000000000 };
}

function assistantMessage(content: string): ChatMessage {
  return { id: `a-${content}`, role: "assistant", content, timestamp: 1700000000001 };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("chat-history — سجل المحادثات المحلي الحقيقي", () => {
  it("يبني عنوان المحادثة من أول سؤال للمستخدم", () => {
    const messages = [
      userMessage("كم عدد طلاب كلية الهندسة؟"),
      assistantMessage("120 طالباً."),
    ];
    expect(conversationTitle(messages)).toBe("كم عدد طلاب كلية الهندسة؟");
    // بلا أسئلة: عنوان افتراضي صريح لا قيمة وهمية
    expect(conversationTitle([assistantMessage("رد بلا سؤال")])).toBe("محادثة بلا عنوان");
  });

  it("يقص العناوين الطويلة بحدود العرض", () => {
    const long = "س".repeat(80);
    const title = conversationTitle([userMessage(long)]);
    expect(title.length).toBeLessThanOrEqual(50);
    expect(title.endsWith("…")).toBe(true);
  });

  it("يحفظ ويقرأ محادثة كاملة بالمعرّف نفسه", () => {
    installStorage();
    const id = newConversationId();
    const messages = [userMessage("سؤال تجريبي"), assistantMessage("إجابة تجريبية")];
    saveConversation(id, { conversationId: "server-conv-1", meta: null, messages });

    const loaded = loadConversation(id);
    expect(loaded?.id).toBe(id);
    expect(loaded?.conversationId).toBe("server-conv-1");
    expect(loaded?.messages).toHaveLength(2);
    expect(loaded?.messages[0].content).toBe("سؤال تجريبي");
  });

  it("يرتب المحادثات من الأحدث إلى الأقدم ويحدّث العنوان عند الحفظ المتكرر", () => {
    installStorage();
    const first = newConversationId();
    const second = newConversationId();

    saveConversation(first, { conversationId: null, meta: null, messages: [userMessage("الأول")] });
    saveConversation(second, { conversationId: null, meta: null, messages: [userMessage("الثاني")] });
    let list = listConversations();
    expect(list.map((item) => item.title)).toEqual(["الثاني", "الأول"]);

    // إضافة رسالة للمحادثة الأولى تجعلها الأحدث مجدداً
    saveConversation(first, {
      conversationId: null,
      meta: null,
      messages: [userMessage("الأول"), userMessage("متابعة")],
    });
    list = listConversations();
    expect(list[0].id).toBe(first);
    expect(list[0].title).toBe("الأول");
    expect(list[0].messageCount).toBe(2);
  });

  it("يعرض معاينة الشريط الجانبي بحد ثابت", () => {
    installStorage();
    for (let index = 0; index < SIDEBAR_PREVIEW_COUNT + 3; index += 1) {
      saveConversation(newConversationId(), {
        conversationId: null,
        meta: null,
        messages: [userMessage(`محادثة رقم ${index}`)],
      });
    }
    expect(recentConversations()).toHaveLength(SIDEBAR_PREVIEW_COUNT);
  });

  it("حذف المحادثة يزيلها من الفهرس والمحتوى معاً", () => {
    installStorage();
    const id = newConversationId();
    saveConversation(id, {
      conversationId: null,
      meta: null,
      messages: [userMessage("ستُحذف")],
    });
    expect(loadConversation(id)).not.toBeNull();

    deleteConversation(id);
    expect(loadConversation(id)).toBeNull();
    expect(listConversations().map((item) => item.id)).not.toContain(id);
  });

  it("قراءة محادثة غير موجودة أو تالفة تعيد null بأمان", () => {
    installStorage();
    expect(loadConversation("missing-id")).toBeNull();

    window.localStorage.setItem("bayan_chat_session_v1_corrupt", "ليس json");
    expect(loadConversation("corrupt")).toBeNull();
  });

  it("يعزل المحادثات المحلية بين حسابين على المتصفح نفسه", () => {
    installStorage();
    const id = newConversationId();
    window.localStorage.setItem(
      "bayan.auth.user",
      JSON.stringify({ tenant_id: "tenant-a", user_id: "user-a" })
    );
    saveConversation(id, {
      conversationId: "server-conv-a",
      meta: null,
      messages: [userMessage("سري للمستخدم أ")],
    });

    window.localStorage.setItem(
      "bayan.auth.user",
      JSON.stringify({ tenant_id: "tenant-a", user_id: "user-b" })
    );
    expect(loadConversation(id)).toBeNull();
    expect(listConversations()).toEqual([]);
  });

  it("ينشئ معرفات فريدة لكل محادثة", () => {
    const ids = new Set(Array.from({ length: 50 }, () => newConversationId()));
    expect(ids.size).toBe(50);
  });

  it("صيغة الوقت النسبي موجزة وصحيحة", () => {
    const now = Date.now();
    expect(formatRelativeTime(now - 10_000)).toBe("الآن");
    expect(formatRelativeTime(now - 5 * 60_000)).toContain("5");
    expect(formatRelativeTime(now - 3 * 3_600_000)).toContain("3");
    expect(formatRelativeTime(Number.NaN)).toBe("—");
  });

  it("يعمل بلا window (عرض الخادم) بإرجاع قوائم فارغة", () => {
    vi.stubGlobal("window", undefined);
    expect(listConversations()).toEqual([]);
    expect(() =>
      saveConversation("x", { conversationId: null, meta: null, messages: [] })
    ).not.toThrow();
  });
});
