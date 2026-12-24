import { afterEach, describe, expect, it, vi } from "vitest";
import {
  AiSettingsApiError,
  aiSettingsApi,
  configureGemini,
  getSettings,
  testConnection,
  updateSettings,
} from "../ai-settings-api";
import type { AISettingsView } from "@/types/ai-settings";

/** عينة عرض صالحة مطابقة لعقد الخادم (ADR-008). */
const settingsView: AISettingsView = {
  llm_provider: "mock",
  llm_model: "qwen2.5:14b",
  embedding_model: "bayan-mock",
  embedding_model_is_default: true,
  embedding_dimensions: 1024,
  ollama_base_url: "http://localhost:11434",
  openai_base_url: "",
  rag_score_threshold: 0.35,
  supported_providers: ["gemini", "mock", "ollama", "openai"],
  provider_embedding_defaults: {
    mock: "bayan-mock",
    ollama: "bge-m3",
    openai: "text-embedding-3-small",
    gemini: "gemini-embedding-001",
  },
  can_persist: true,
  updated_at: "2026-02-09T10:30:00Z",
  updated_by: "مدير المنصة",
  reindex_required: false,
};

const testPayload = {
  provider: "mock",
  embedding_model: "bayan-mock",
  checks: [
    { name: "mock", ok: true, detail: "وضع حتمي بلا اتصال — جاهز دائماً" },
    { name: "embedding", ok: true, detail: "التضمين يعمل بأبعاد 1024" },
  ],
  all_ok: true,
};

function installSession(roles = ["platform_admin"]): void {
  const values = new Map([
    ["bayan.auth.token", "test-token"],
    ["bayan.auth.user", JSON.stringify({ roles })],
  ]);
  vi.stubGlobal("window", {
    localStorage: {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => values.set(key, value),
      removeItem: (key: string) => values.delete(key),
    },
  });
}

function response(status: number, body?: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("ai-settings-api — قراءة العرض العام", () => {
  it("يقرأ الإعدادات دون توكن (نقطة عامة) ولا يرسل Authorization", async () => {
    const fetchMock = vi.fn().mockResolvedValue(response(200, settingsView));
    vi.stubGlobal("fetch", fetchMock);
    await expect(getSettings()).resolves.toEqual(settingsView);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("http://localhost:8000/api/v1/ai/settings");
    expect(init.method).toBe("GET");
    expect(init.headers).not.toHaveProperty("Authorization");
  });

  it("يرفق Bearer عند وجود الجلسة في طلب القراءة", async () => {
    installSession();
    const fetchMock = vi.fn().mockResolvedValue(response(200, settingsView));
    vi.stubGlobal("fetch", fetchMock);
    await expect(aiSettingsApi.getSettings()).resolves.toEqual(settingsView);
    expect(fetchMock).toHaveBeenCalledWith(
      "http://localhost:8000/api/v1/ai/settings",
      expect.objectContaining({ method: "GET", headers: { Authorization: "Bearer test-token" } })
    );
  });

  it("يرفض حمولة لا تطابق AISettingsView", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response(200, { llm_provider: "mock" })));
    await expect(getSettings()).rejects.toThrow("بيانات غير صالحة");
  });

  it("يرفض استجابة 503 برسالة عربية", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response(503)));
    await expect(getSettings()).rejects.toMatchObject({
      status: 503,
      message: "خدمة الذكاء غير متاحة مؤقتًا.",
    });
  });
});

describe("ai-settings-api — التحديث (Bearer إلزامي)", () => {
  it("يفشل مغلقاً قبل الشبكة عند غياب التوكن مع رسالة عربية", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    await expect(updateSettings({ llm_model: "llama3.1:8b" })).rejects.toMatchObject({
      status: 401,
      code: "identity_required",
    });
    await expect(updateSettings({ llm_model: "llama3.1:8b" })).rejects.toThrow("يلزم تسجيل الدخول");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("يرسل PUT مع Bearer وجسم JSON ويحلل العرض المُحدَّث", async () => {
    installSession();
    const fetchMock = vi.fn().mockResolvedValue(response(200, settingsView));
    vi.stubGlobal("fetch", fetchMock);
    await expect(aiSettingsApi.updateSettings({ llm_model: "llama3.1:8b" })).resolves.toEqual(
      settingsView
    );
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("http://localhost:8000/api/v1/ai/settings");
    expect(init.method).toBe("PUT");
    expect(init.headers).toEqual({
      Authorization: "Bearer test-token",
      "Content-Type": "application/json",
    });
    expect(init.body).toBe(JSON.stringify({ llm_model: "llama3.1:8b" }));
  });

  it("يستخرج detail.message من رفض 422 ويحافظ على الرمز invalid_settings", async () => {
    installSession();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        response(422, {
          detail: { code: "invalid_settings", message: "أبعاد التضمين يجب أن تكون بين 64 و 4096" },
        })
      )
    );
    const failure = updateSettings({ embedding_dimensions: 12 });
    await expect(failure).rejects.toBeInstanceOf(AiSettingsApiError);
    await expect(failure).rejects.toMatchObject({
      status: 422,
      code: "invalid_settings",
      message: "أبعاد التضمين يجب أن تكون بين 64 و 4096",
    });
  });

  it("يعود للرسالة العربية الافتراضية عند 422 بلا detail.message", async () => {
    installSession();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response(422, { detail: {} })));
    await expect(updateSettings({ rag_score_threshold: 5 })).rejects.toMatchObject({
      status: 422,
      message: "قيم الإعدادات المرسلة غير صالحة.",
    });
  });

  it("يرفض 403 برسالة الصلاحية العربية", async () => {
    installSession(["viewer"]);
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        response(403, { detail: { code: "forbidden", message: "إدارة مزوّد الذكاء تتطلب دور مدير المنصة." } })
      )
    );
    await expect(updateSettings({ llm_provider: "ollama" })).rejects.toThrow("لا تملك صلاحية");
  });

  it("يحول انقطاع الشبكة إلى خطأ عربية قابل للعرض", async () => {
    installSession();
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("fetch failed")));
    await expect(updateSettings({ llm_model: "x" })).rejects.toThrow("تعذر الاتصال بخدمة إعدادات الذكاء");
  });
});

describe("ai-settings-api — فحص الاتصال", () => {
  it("يرسل POST إلى نقطة الاختبار مع Bearer ويحلل النتيجة", async () => {
    installSession();
    const fetchMock = vi.fn().mockResolvedValue(response(200, testPayload));
    vi.stubGlobal("fetch", fetchMock);
    await expect(testConnection()).resolves.toEqual(testPayload);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("http://localhost:8000/api/v1/ai/settings/test");
    expect(init.method).toBe("POST");
    expect(init.headers).toEqual({ Authorization: "Bearer test-token" });
  });

  it("يفشل مغلقاً دون توكن — الفحص محجوز لمدير المنصة", async () => {
    vi.stubGlobal("fetch", vi.fn());
    await expect(testConnection()).rejects.toMatchObject({ status: 401 });
  });

  it("يرفض نتيجة فحص لا تطابق AIConnectionTestResult", async () => {
    installSession();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response(200, { provider: "mock" })));
    await expect(testConnection()).rejects.toThrow("بيانات غير صالحة");
  });
});

describe("ai-settings-api — إعداد Gemini", () => {
  it("يرسل مفتاح Gemini إلى المسار المخصص مع Bearer دون تغيير المسار العام", async () => {
    installSession();
    const fetchMock = vi.fn().mockResolvedValue(response(200, settingsView));
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      configureGemini({
        api_key: "AIzaSy-test-key",
        llm_model: "gemini-2.5-flash",
        embedding_model: "gemini-embedding-001",
        embedding_dimensions: 1024,
      })
    ).resolves.toEqual(settingsView);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("http://localhost:8000/api/v1/ai/settings/gemini");
    expect(init.method).toBe("PUT");
    expect(init.headers).toEqual({
      Authorization: "Bearer test-token",
      "Content-Type": "application/json",
    });
    expect(init.body).toBe(
      JSON.stringify({
        api_key: "AIzaSy-test-key",
        llm_model: "gemini-2.5-flash",
        embedding_model: "gemini-embedding-001",
        embedding_dimensions: 1024,
      })
    );
  });

  it("يفشل مغلقاً قبل الشبكة عند غياب التوكن", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    await expect(configureGemini({ api_key: "AIzaSy-test-key" })).rejects.toMatchObject({
      status: 401,
      code: "identity_required",
    });
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
