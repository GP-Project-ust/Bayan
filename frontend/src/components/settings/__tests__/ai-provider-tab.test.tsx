import React from "react";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  AiProviderView,
  AiSettingsOperationLock,
  collectChangedFields,
  createDraftFromView,
  formatAiSettingsTimestamp,
  persistChangedSettings,
  validateAiSettingsDraft,
} from "../AiProviderTab";
import { aiSettingsApi } from "@/lib/ai-settings-api";
import type { AISettingsView, AIConnectionTestResult } from "@/types/ai-settings";

/**
 * اختبارات تبويب مزوّد النموذج — تُستخدم `renderToString` (SSR) بدل DOM
 * لأن بيئة الاختبار في هذا المشروع هي "node" بلا jsdom أو Testing Library،
 * على نفس نمط documents-settings-tab.test.tsx. منطق الحفظ (الحقول المتغيّرة
 * فقط) يُختبر عبر الدوال المُصدَّرة نفسها التي ينفّذها زر الحفظ.
 */

vi.mock("@/lib/ai-settings-api", () => ({
  aiSettingsApi: {
    getSettings: vi.fn(),
    updateSettings: vi.fn(),
    testConnection: vi.fn(),
  },
}));

const updateSettingsMock = vi.mocked(aiSettingsApi.updateSettings);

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

const testResult: AIConnectionTestResult = {
  provider: "mock",
  embedding_model: "bayan-mock",
  checks: [
    { name: "mock", ok: true, detail: "وضع حتمي بلا اتصال — جاهز دائماً" },
    { name: "embedding", ok: true, detail: "التضمين يعمل بأبعاد 1024" },
  ],
  all_ok: true,
};

function renderAdminView(overrides: Partial<Parameters<typeof AiProviderView>[0]> = {}): string {
  return renderToString(
    <AiProviderView
      view={settingsView}
      loadState="success"
      canManage={true}
      draft={createDraftFromView(settingsView)}
      testResult={null}
      {...overrides}
    />
  );
}

afterEach(() => {
  vi.clearAllMocks();
});

describe("AiProviderView — بطاقات الحالة من بيانات الخدمة", () => {
  it("يعرض المزوّد والنموذجين والأبعاد وآخر تحديث كما أعادها الخادم", () => {
    const html = renderAdminView();
    expect(html).toContain("تجريبي حتمي");
    expect(html).toContain("qwen2.5:14b");
    expect(html).toContain("bayan-mock");
    expect(html).toContain("1024");
    expect(html).toContain("مدير المنصة");
    expect(html).toMatch(/\d{4}\/\d{2}\/\d{2} \d{2}:\d{2}/);
    expect(html).not.toContain("2026-02-09T10:30:00Z");
  });

  it("يظهر لاحقة (افتراضي المزوّد) عند استخدام الافتراض الرسمي للتضمين", () => {
    expect(renderAdminView()).toContain("(افتراضي المزوّد)");
    const explicit: AISettingsView = {
      ...settingsView,
      embedding_model: "bge-m3",
      embedding_model_is_default: false,
    };
    const html = renderToString(
      <AiProviderView view={explicit} loadState="success" canManage={false} />
    );
    expect(html).toContain("bge-m3");
    expect(html).not.toContain("(افتراضي المزوّد)");
  });

  it("يحمل اتجاه RTL وتسميات الوصول و aria-live للحالة", () => {
    const html = renderAdminView();
    expect(html).toContain('dir="rtl"');
    expect(html).toContain('aria-label="بطاقات حالة مزوّد الذكاء"');
    expect(html).toContain('aria-live="polite"');
    expect(html).toContain('aria-labelledby="ai-status-title"');
  });

  it("يميّز حالة التحميل والخطأ دون بيانات مختلقة", () => {
    const loading = renderToString(
      <AiProviderView view={null} loadState="loading" canManage={false} />
    );
    expect(loading).toContain("جارٍ تحميل إعدادات المزوّد…");
    expect(loading).not.toContain("الحالة الحالية");

    const error = renderToString(
      <AiProviderView view={null} loadState="error" loadError="تعذر الوصول" canManage={false} />
    );
    expect(error).toContain("تعذر تحميل إعدادات المزوّد");
    expect(error).toContain("تعذر الوصول");
    expect(error).toContain("إعادة المحاولة");
  });
});

describe("AiProviderView — تحذير إعادة الفهرسة وقابلية الحفظ", () => {
  it("يعرض تحذير إعادة الفهرسة عند reindex_required فقط", () => {
    const html = renderAdminView({
      view: { ...settingsView, reindex_required: true },
    });
    expect(html).toContain(
      "تغيّر إعداد التضمين — يلزم إعادة فهرسة المستندات (make index-docs)"
    );
    expect(html).toContain('role="alert"');
    expect(renderAdminView()).not.toContain("make index-docs");
  });

  it("يخفي النموذج ويعرض تنبيه غياب قاعدة المنصة عند can_persist=false", () => {
    const html = renderAdminView({
      view: { ...settingsView, can_persist: false },
    });
    expect(html).toContain("قاعدة المنصة غير متاحة — التعديل غير محفوظ");
    expect(html).not.toContain("حفظ الإعدادات");
    expect(html).not.toContain("اختبار الاتصال");
  });
});

describe("AiProviderView — صلاحية مدير المنصة", () => {
  it("يخفي نموذج التعديل عن غير مدير المنصة مع بيان السبب", () => {
    const html = renderToString(
      <AiProviderView view={settingsView} loadState="success" canManage={false} />
    );
    expect(html).not.toContain('id="ai-provider-select"');
    expect(html).not.toContain("حفظ الإعدادات");
    expect(html).toContain("يتطلبان دور مدير المنصة");
    expect(html).toContain("تجريبي حتمي");
  });

  it("يعرض لمدير المنصة كامل النموذج مع التسميات العربية والعناصر المطلوبة", () => {
    const html = renderAdminView();
    expect(html).toContain('id="ai-provider-select"');
    expect(html).toContain('for="ai-provider-select"');
    for (const label of [
      "تجريبي حتمي",
      "محلي (Ollama)",
      "سحابي متوافق (OpenAI/OpenRouter)",
      "سحابي (Gemini)",
    ]) {
      expect(html).toContain(label);
    }
    expect(html).toContain('id="ai-llm-model-input"');
    expect(html).toContain('id="ai-embedding-model-input"');
    expect(html).toContain('id="ai-embedding-dimensions-input"');
    expect(html).toContain('id="ai-rag-threshold-input"');
    expect(html).toContain('value="qwen2.5:14b"');
    expect(html).toContain('placeholder="افتراضي المزوّد: bayan-mock"');
    expect(html).toContain('min="64"');
    expect(html).toContain('max="4096"');
    expect(html).toContain('step="0.05"');
    expect(html).toContain("حفظ الإعدادات");
    expect(html).toContain("اختبار الاتصال");
    expect(html).toContain(
      "المفاتيح السحابية تُدار من بيئة التشغيل حصراً (.env) ولا تُدخل من هنا"
    );
  });

  it("لا يعرض حقلي العناوين إلا لمزوّديهما", () => {
    const ollama = renderAdminView({
      draft: {
        ...createDraftFromView(settingsView),
        llm_provider: "ollama",
      },
    });
    expect(ollama).toContain('id="ai-ollama-url-input"');
    expect(ollama).toContain('placeholder="http://localhost:11434"');
    expect(ollama).not.toContain('id="ai-openai-url-input"');

    const openai = renderAdminView({
      draft: { ...createDraftFromView(settingsView), llm_provider: "openai" },
    });
    expect(openai).toContain('id="ai-openai-url-input"');
    expect(openai).toContain('placeholder="https://api.openai.com/v1"');
    expect(openai).not.toContain('id="ai-ollama-url-input"');

    expect(renderAdminView()).not.toContain('id="ai-ollama-url-input"');
    expect(renderAdminView()).not.toContain('id="ai-openai-url-input"');
  });

  it("يعطّل الأزرار أثناء الحفظ أو الفحص مع نص الانشغال", () => {
    const saving = renderAdminView({ saving: true });
    expect(saving).toContain("جارٍ حفظ الإعدادات…");
    expect(saving).not.toContain("جارٍ فحص الاتصال…");

    const testing = renderAdminView({ testing: true });
    expect(testing).toContain("جارٍ فحص الاتصال…");
    expect(testing).toContain("يجري فحص المزوّد والتضمين الآن…");
  });
});

describe("AiProviderView — نتائج فحص الاتصال", () => {
  it("يعرض الفحوص بعلامات النجاح والفشل وشارة الملخص", () => {
    const mixed: AIConnectionTestResult = {
      ...testResult,
      all_ok: false,
      checks: [
        { name: "ollama", ok: false, detail: "تعذر الوصول إلى Ollama (ConnectError)" },
        { name: "embedding", ok: true, detail: "التضمين يعمل بأبعاد 1024" },
      ],
    };
    const html = renderAdminView({ testResult: mixed });
    expect(html).toContain("نتائج فحص الاتصال");
    expect(html).toContain("تعذر الوصول إلى Ollama (ConnectError)");
    expect(html).toContain("التضمين يعمل بأبعاد 1024");
    expect(html).toContain("فشل فحص أو أكثر");
    expect(html).toContain("فاشل");
    expect(html).toContain("ناجح");
    expect(html).toContain('aria-label="قائمة فحوص الاتصال"');
  });

  it("يعرض شارة النجاح الكامل عند all_ok", () => {
    const html = renderAdminView({ testResult });
    expect(html).toContain("جميع الفحوص ناجحة");
    expect(html).not.toContain("فشل فحص أو أكثر");
  });
});

describe("منطق الحفظ — الحقول المتغيّرة فقط", () => {
  it("يبني المسودة من العرض الحالي كما هي", () => {
    expect(createDraftFromView(settingsView)).toEqual({
      llm_provider: "mock",
      llm_model: "qwen2.5:14b",
      embedding_model: "bayan-mock",
      embedding_dimensions: "1024",
      ollama_base_url: "http://localhost:11434",
      openai_base_url: "",
      rag_score_threshold: "0.35",
    });
  });

  it("لا يرسل شيئًا عندما لم يتغير أي حقل", () => {
    expect(collectChangedFields(settingsView, createDraftFromView(settingsView))).toEqual({});
  });

  it("يرسل الحقل المتغيّر حصراً ويهمل الباقي", () => {
    const draft = {
      ...createDraftFromView(settingsView),
      llm_model: "llama3.1:8b",
      rag_score_threshold: "0.35",
    };
    expect(collectChangedFields(settingsView, draft)).toEqual({ llm_model: "llama3.1:8b" });
  });

  it("يرسل الحقول الرقمية المتغيّرة كأعداد لا كنصوص", () => {
    const draft = {
      ...createDraftFromView(settingsView),
      embedding_dimensions: "768",
      rag_score_threshold: "0.5",
    };
    expect(collectChangedFields(settingsView, draft)).toEqual({
      embedding_dimensions: 768,
      rag_score_threshold: 0.5,
    });
  });

  it("يدعم تصفير نموذج التضمين للعودة إلى افتراض المزوّد", () => {
    const draft = { ...createDraftFromView(settingsView), embedding_model: "" };
    expect(collectChangedFields(settingsView, draft)).toEqual({ embedding_model: "" });
  });

  it("زر الحفظ ينفّذ updateSettings بالحقول المتغيّرة فقط", async () => {
    const updatedView: AISettingsView = { ...settingsView, llm_model: "llama3.1:8b" };
    updateSettingsMock.mockResolvedValue(updatedView);
    const draft = { ...createDraftFromView(settingsView), llm_model: "llama3.1:8b" };

    await expect(persistChangedSettings(settingsView, draft)).resolves.toEqual(updatedView);
    expect(updateSettingsMock).toHaveBeenCalledTimes(1);
    expect(updateSettingsMock).toHaveBeenCalledWith({ llm_model: "llama3.1:8b" });
  });

  it("يفشل الحفظ مغلقاً قبل الشبكة عند مسودة غير صالحة", async () => {
    const draft = { ...createDraftFromView(settingsView), embedding_dimensions: "12" };
    await expect(persistChangedSettings(settingsView, draft)).rejects.toThrow("بين 64 و4096");
    expect(updateSettingsMock).not.toHaveBeenCalled();
  });

  it("يمنع تكرار العمليات المتزامنة بقفل واحد", () => {
    const lock = new AiSettingsOperationLock();
    expect(lock.tryStart()).toBe(true);
    expect(lock.tryStart()).toBe(false);
    lock.finish();
    expect(lock.tryStart()).toBe(true);
  });
});

describe("التحقق قبل الشبكة — validateAiSettingsDraft", () => {
  it("يقبل المسودة السليمة", () => {
    expect(validateAiSettingsDraft(createDraftFromView(settingsView))).toBeNull();
  });

  it("يرفض الأبعاد خارج 64..4096 برسالة عربية", () => {
    const draft = { ...createDraftFromView(settingsView), embedding_dimensions: "12" };
    expect(validateAiSettingsDraft(draft)).toContain("بين 64 و4096");
  });

  it("يرفض عتبة RAG خارج 0..1 وروابط لا تبدأ بـ http", () => {
    expect(validateAiSettingsDraft({ ...createDraftFromView(settingsView), rag_score_threshold: "2" })).toContain(
      "بين 0 و1"
    );
    expect(
      validateAiSettingsDraft({ ...createDraftFromView(settingsView), ollama_base_url: "ftp://x" })
    ).toContain("http://");
    expect(validateAiSettingsDraft({ ...createDraftFromView(settingsView), llm_model: "  " })).toContain(
      "نموذج المحادثة"
    );
  });
});

describe("تنسيق طابع آخر تحديث — formatAiSettingsTimestamp", () => {
  it("يعيد الشرطة للقيم الغائبة أو غير الصالحة", () => {
    expect(formatAiSettingsTimestamp(null)).toBe("—");
    expect(formatAiSettingsTimestamp(undefined)).toBe("—");
    expect(formatAiSettingsTimestamp("ليس وقتًا")).toBe("—");
  });

  it("ينسخ الطابع الصالح صيغة ثابتة قابلة للعرض", () => {
    expect(formatAiSettingsTimestamp("2026-02-09T10:30:00Z")).toMatch(
      /^\d{4}\/\d{2}\/\d{2} \d{2}:\d{2}$/
    );
  });
});
