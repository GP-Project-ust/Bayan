"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Info,
  KeyRound,
  Loader2,
  PlugZap,
  RefreshCw,
  Save,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { getStoredUser } from "@/lib/auth";
import { aiSettingsApi } from "@/lib/ai-settings-api";
import type {
  AIConnectionTestResult,
  AISettingsUpdate,
  AISettingsView,
} from "@/types/ai-settings";

export type AiSettingsLoadState = "loading" | "success" | "error";
export type AiSettingsNotice = { tone: "success" | "error" | "info"; message: string } | null;

export class AiSettingsOperationLock {
  private active = false;
  tryStart(): boolean { if (this.active) return false; this.active = true; return true; }
  finish(): void { this.active = false; }
}

/** تسميات المزوّدين المعتمدين — العربية حصراً للعرض. */
const PROVIDER_LABELS: Record<string, string> = {
  mock: "تجريبي حتمي",
  ollama: "محلي (Ollama)",
  openai: "سحابي متوافق (OpenAI/OpenRouter)",
  gemini: "سحابي (Gemini)",
};

const TENANT_PROVIDER_LABELS: Record<string, string> = {
  mock: "مزوّد تجريبي معزول (mock)",
  ollama: "محلي (Ollama)",
  openai: "سحابي متوافق (OpenAI/OpenRouter)",
  gemini: "سحابي (Gemini)",
};

const RESULT_OUTCOME_LABELS: Record<string, string> = {
  ok: "اتصال النموذج يعمل.",
  isolated_mock: "مزوّد تجريبي معزول — لم يُنفذ اتصال خارجي حقيقي.",
  credentials_rejected: "رفض المزوّد بيانات الاعتماد — تحقق من مفتاح API.",
  unreachable: "تعذّر الوصول إلى الخدمة — تحقق من العنوان والشبكة.",
  missing_key: "مفتاح API غير مضبوط.",
  failed: "فشل اختبار اتصال النموذج.",
};

const MIN_DIMENSIONS = 64;
const MAX_DIMENSIONS = 4096;

function providerLabel(provider: string): string {
  return PROVIDER_LABELS[provider] ?? provider;
}

/** تنسيق طابع زمني ISO بشكل ثابت (غريغوري) دون الاعتماد على بيئة اللغة. */
export function formatAiSettingsTimestamp(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}/${pad(date.getMonth() + 1)}/${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/** حالة نموذج التعديل — كلها نصوص كما تُدخل في الحقول. */
export interface AiSettingsDraft {
  llm_provider: string;
  llm_model: string;
  embedding_model: string;
  embedding_dimensions: string;
  ollama_base_url: string;
  openai_base_url: string;
  rag_score_threshold: string;
}

export function createDraftFromView(view: AISettingsView): AiSettingsDraft {
  return {
    llm_provider: view.llm_provider,
    llm_model: view.llm_model,
    embedding_model: view.embedding_model,
    embedding_dimensions: String(view.embedding_dimensions),
    ollama_base_url: view.ollama_base_url,
    openai_base_url: view.openai_base_url,
    rag_score_threshold: String(view.rag_score_threshold),
  };
}

/** التحقق قبل الشبكة — رسائل عربية، ولا يُرسل أي طلب بقيم مكسورة. */
export function validateAiSettingsDraft(draft: AiSettingsDraft): string | null {
  if (!draft.llm_provider.trim()) return "اختر مزوّدًا للدردشة.";
  if (!draft.llm_model.trim()) return "اسم نموذج المحادثة مطلوب.";
  const dimensions = Number.parseInt(draft.embedding_dimensions.trim(), 10);
  if (!Number.isFinite(dimensions) || dimensions < MIN_DIMENSIONS || dimensions > MAX_DIMENSIONS) {
    return `أبعاد التضمين يجب أن تكون عددًا صحيحًا بين ${MIN_DIMENSIONS} و${MAX_DIMENSIONS}.`;
  }
  const threshold = Number.parseFloat(draft.rag_score_threshold.trim());
  if (!Number.isFinite(threshold) || threshold < 0 || threshold > 1) {
    return "عتبة درجة التطابق يجب أن تكون رقمًا بين 0 و1.";
  }
  for (const urlField of ["ollama_base_url", "openai_base_url"] as const) {
    const url = draft[urlField].trim().toLowerCase();
    if (url && !url.startsWith("http://") && !url.startsWith("https://")) {
      return "روابط المزوّد يجب أن تبدأ بـ http:// أو https://.";
    }
  }
  return null;
}

/** تحديث جزئي: تُرسل الحقول المتغيّرة فقط — لا إرسال لما لم يتغير. */
export function collectChangedFields(view: AISettingsView, draft: AiSettingsDraft): AISettingsUpdate {
  const payload: AISettingsUpdate = {};
  if (draft.llm_provider.trim() !== view.llm_provider) payload.llm_provider = draft.llm_provider.trim();
  if (draft.llm_model.trim() !== view.llm_model) payload.llm_model = draft.llm_model.trim();
  if (draft.embedding_model.trim() !== view.embedding_model) payload.embedding_model = draft.embedding_model.trim();
  const dimensions = Number.parseInt(draft.embedding_dimensions.trim(), 10);
  if (Number.isFinite(dimensions) && dimensions !== view.embedding_dimensions) {
    payload.embedding_dimensions = dimensions;
  }
  if (draft.ollama_base_url.trim() !== view.ollama_base_url) payload.ollama_base_url = draft.ollama_base_url.trim();
  if (draft.openai_base_url.trim() !== view.openai_base_url) payload.openai_base_url = draft.openai_base_url.trim();
  const threshold = Number.parseFloat(draft.rag_score_threshold.trim());
  if (Number.isFinite(threshold) && threshold !== view.rag_score_threshold) {
    payload.rag_score_threshold = threshold;
  }
  return payload;
}

/** ما ينفّذه زر «حفظ الإعدادات»: تحقق فشلًا مغلقًا ثم PUT بالحقول المتغيّرة فقط. */
export async function persistChangedSettings(
  view: AISettingsView,
  draft: AiSettingsDraft
): Promise<AISettingsView> {
  const invalid = validateAiSettingsDraft(draft);
  if (invalid) throw new Error(invalid);
  return aiSettingsApi.updateSettings(collectChangedFields(view, draft));
}

export interface AiProviderViewProps {
  view: AISettingsView | null;
  loadState: AiSettingsLoadState;
  loadError?: string | null;
  canManage: boolean;
  draft?: AiSettingsDraft | null;
  onDraftChange?: (patch: Partial<AiSettingsDraft>) => void;
  onRefresh?: () => void;
  onTestConnection?: () => void;
  onSave?: () => void;
  saving?: boolean;
  testing?: boolean;
  testResult?: AIConnectionTestResult | null;
  notice?: AiSettingsNotice;
  /** لوحة Gemini المبسطة دون عرض إعدادات Ollama أو OpenAI. */
  geminiOnly?: boolean;
  geminiApiKey?: string;
  onGeminiApiKeyChange?: (value: string) => void;
  /** إعدادات النموذج الخاصة بمؤسسة المسؤول: مزوّد واحد بحدود عزل المؤسسة. */
  tenantMode?: boolean;
  apiKey?: string;
  onApiKeyChange?: (value: string) => void;
  showKeyInput?: boolean;
  onToggleKeyInput?: () => void;
  className?: string;
}

const inputClass =
  "mt-2 block w-full rounded-lg border border-slate-300 bg-white p-2 text-sm text-[#0A2342] shadow-sm disabled:cursor-not-allowed disabled:opacity-60";

export function AiProviderView({
  view, loadState, loadError, canManage, draft = null, onDraftChange, onRefresh,
  onTestConnection, onSave, saving = false, testing = false, testResult = null, notice = null,
  geminiOnly = false, geminiApiKey = "", onGeminiApiKeyChange,
  tenantMode = false, apiKey = "", onApiKeyChange, showKeyInput = false, onToggleKeyInput,
  className = "",
}: AiProviderViewProps) {
  const isLoading = loadState === "loading";
  const operationBusy = saving || testing;
  const showForm = Boolean(view && canManage && view.can_persist);
  const effectiveGeminiOnly = geminiOnly && !tenantMode;
  const labels = tenantMode ? TENANT_PROVIDER_LABELS : PROVIDER_LABELS;
  const needsApiKey = draft?.llm_provider === "gemini" || draft?.llm_provider === "openai";
  const providerChanged = Boolean(view && draft && draft.llm_provider !== view.llm_provider);
  const keyInputVisible = Boolean(
    needsApiKey && (
      showKeyInput || !view?.api_key_configured || providerChanged
    )
  );
  const embeddingDefault =
    view && draft ? view.provider_embedding_defaults[draft.llm_provider] ?? "" : "";
  const providerOptions = view
    ? effectiveGeminiOnly
      ? ["gemini"]
      : Array.from(
          new Set([
            ...view.supported_providers,
            draft?.llm_provider ?? view.llm_provider,
          ])
        )
    : [];

  return (
    <div className={`space-y-6 ${className}`.trim()} dir="rtl">
      <section className="rounded-2xl border border-[#E2E8F0] bg-white p-5 shadow-sm">
        <div className="flex items-start gap-3">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-[#EFFBFC] text-[#007681]">
            <Cpu className="h-5 w-5" aria-hidden="true" />
          </div>
          <div className="min-w-0">
            <h2 className="text-base font-bold text-[#0A2342]">
              {tenantMode
                ? "إعدادات النموذج"
                : effectiveGeminiOnly
                  ? "إعداد Gemini API"
                  : "مزوّد النموذج"}
            </h2>
            <p className="mt-0.5 text-xs font-medium text-[#00636D]">
              {tenantMode
                ? "مزوّد الدردشة والتضمين الخاص بهذه المؤسسة: الحالة، عنوان الخدمة، المفتاح، وفحص الاتصال"
                : effectiveGeminiOnly
                  ? "إعداد Gemini للدردشة والتضمين مع اختبار الاتصال"
                  : "المزوّد الموحّد للدردشة والتضمين: الحالة الحية، التعديل المُطبَّق فوراً، وفحص الاتصال"}
            </p>
          </div>
        </div>
        <p className="mt-3 text-sm leading-6 text-slate-700">
          تُعرض الإعدادات الفعلية من الخادم دون أي أسرار. التعديل وفحص الاتصال متاحان لمدير المنصة
          فقط، ويظل الخادم المرجع النهائي للصلاحيات والقيم.
        </p>
      </section>

      <div
        role="status"
        aria-live="polite"
        aria-atomic="true"
        className={`flex items-start gap-2.5 rounded-xl border px-4 py-3 text-sm font-medium ${
          loadState === "error"
            ? "border-rose-300 bg-rose-50 text-rose-900"
            : "border-[#007681]/25 bg-[#EFFBFC] text-[#004D54]"
        }`}
      >
        {isLoading ? (
          <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin" aria-hidden="true" />
        ) : loadState === "error" ? (
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        ) : (
          <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        )}
        <div>
          <p className="font-semibold">
            {isLoading
              ? "جارٍ تحميل إعدادات المزوّد…"
              : loadState === "error"
                ? "تعذر تحميل إعدادات المزوّد"
                : "تم تحميل إعدادات المزوّد من الخادم"}
          </p>
          <p className="mt-1 text-xs font-normal leading-6">
            {loadState === "error"
              ? loadError || "تعذر الوصول إلى خدمة إعدادات الذكاء."
              : isLoading
                ? "يتم الآن قراءة المزوّد والنماذج والأبعاد الفعلية من الخادم."
                : "القيم أدناه واردة من خدمة إعدادات الذكاء الرسمية."}
          </p>
          {loadState === "error" && (
            <button
              type="button"
              onClick={onRefresh}
              className="mt-2 text-xs font-semibold text-[#00636D] underline"
            >
              إعادة المحاولة
            </button>
          )}
        </div>
      </div>

      {notice && (
        <div
          role={notice.tone === "error" ? "alert" : "status"}
          aria-live="polite"
          className={`rounded-xl border px-4 py-3 text-sm font-medium ${
            notice.tone === "error"
              ? "border-rose-300 bg-rose-50 text-rose-900"
              : notice.tone === "info"
                ? "border-sky-300 bg-sky-50 text-sky-900"
                : "border-emerald-300 bg-emerald-50 text-emerald-900"
          }`}
        >
          {notice.message}
        </div>
      )}

      {view && (
        <section aria-labelledby="ai-status-title">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h3 id="ai-status-title" className="text-sm font-bold text-[#0A2342]">
              الحالة الحالية
            </h3>
            <button
              type="button"
              onClick={onRefresh}
              disabled={isLoading || operationBusy}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-[#0A2342] shadow-sm disabled:cursor-not-allowed disabled:opacity-60"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`} aria-hidden="true" />
              <span>تحديث الحالة</span>
            </button>
          </div>
          <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5" aria-label="بطاقات حالة مزوّد الذكاء">
            <div className="rounded-xl border border-[#E2E8F0] bg-white p-3.5 shadow-sm">
              <div className="text-xs font-medium text-slate-600">المزوّد</div>
              <div className="mt-1 text-sm font-semibold text-[#00636D]">{labels[view.llm_provider] ?? view.llm_provider}</div>
            </div>
            <div className="rounded-xl border border-[#E2E8F0] bg-white p-3.5 shadow-sm">
              <div className="text-xs font-medium text-slate-600">نموذج المحادثة</div>
              <div className="mt-1 break-all text-sm font-semibold text-[#0A2342]" dir="ltr">{view.llm_model}</div>
            </div>
            <div className="rounded-xl border border-[#E2E8F0] bg-white p-3.5 shadow-sm">
              <div className="text-xs font-medium text-slate-600">نموذج التضمين</div>
              <div className="mt-1 break-all text-sm font-semibold text-emerald-700" dir="ltr">
                {view.embedding_model}
                {view.embedding_model_is_default && (
                  <span className="ms-1 text-[10px] font-normal text-slate-500">(افتراضي المزوّد)</span>
                )}
              </div>
            </div>
            <div className="rounded-xl border border-[#E2E8F0] bg-white p-3.5 shadow-sm">
              <div className="text-xs font-medium text-slate-600">أبعاد التضمين</div>
              <div className="mt-1 text-sm font-semibold text-amber-700" dir="ltr">{view.embedding_dimensions}</div>
            </div>
            <div className="rounded-xl border border-[#E2E8F0] bg-white p-3.5 shadow-sm">
              <div className="text-xs font-medium text-slate-600">آخر تحديث</div>
              <div className="mt-1 text-sm font-semibold text-[#0A2342]">{view.updated_by ?? "—"}</div>
              <div className="mt-0.5 text-[11px] text-slate-500" dir="ltr">
                {formatAiSettingsTimestamp(view.updated_at)}
              </div>
            </div>
          </div>

          {view.reindex_required && (
            <div
              role="alert"
              className="mt-3 flex items-start gap-2.5 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm font-medium text-amber-900"
            >
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <p>تغيّر إعداد التضمين — يلزم إعادة فهرسة المستندات (make index-docs)</p>
            </div>
          )}

          {!view.can_persist && (
            <div
              role="status"
              className="mt-3 flex items-start gap-2.5 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm font-medium text-amber-900"
            >
              <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <p>قاعدة المنصة غير متاحة — التعديل غير محفوظ</p>
            </div>
          )}
        </section>
      )}

      {showForm && view && draft && (
        <section
          aria-labelledby="ai-provider-form-title"
          className="rounded-2xl border border-[#E2E8F0] bg-white p-5 shadow-sm"
        >
          <div className="flex items-start justify-between gap-3">
            <div>
              <h3 id="ai-provider-form-title" className="text-sm font-bold text-[#0A2342]">
                تعديل المزوّد
              </h3>
              <p className="mt-1 text-xs text-slate-600">
                تُطبَّق القيم فوراً بعد الحفظ، وتُرسل الحقول المتغيّرة فقط.
              </p>
            </div>
          </div>

          <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
            <div>
              <label htmlFor="ai-provider-select" className="block text-xs font-semibold text-[#0A2342]">
                المزوّد
              </label>
              {effectiveGeminiOnly ? (
                <div
                  id="ai-provider-select"
                  className={`${inputClass} font-semibold text-[#00636D]`}
                  aria-describedby="ai-provider-hint"
                >
                  سحابي (Gemini)
                </div>
              ) : (
                <select
                  id="ai-provider-select"
                  value={draft.llm_provider}
                  onChange={(event) => onDraftChange?.({ llm_provider: event.currentTarget.value })}
                  disabled={operationBusy}
                  aria-describedby="ai-provider-hint"
                  className={inputClass}
                >
                  {providerOptions.map((provider) => (
                    <option key={provider} value={provider}>
                      {labels[provider] ?? provider}
                    </option>
                  ))}
                </select>
              )}
              <p id="ai-provider-hint" className="mt-1.5 text-[11px] leading-5 text-slate-600">
                {tenantMode
                  ? "اختر المزوّد الذي يدعمه المشروع؛ الإعدادات محفوظة لهذه المؤسسة وحدها وتُستخدم في المساعد."
                  : effectiveGeminiOnly
                    ? "يُستخدم Gemini للدردشة والتضمين معًا في هذه الواجهة."
                    : "مزوّد واحد يخدم الدردشة والتضمين معاً — التبديل يطبّق فوراً بعد الحفظ."}
              </p>
            </div>

            <div>
              <label htmlFor="ai-llm-model-input" className="block text-xs font-semibold text-[#0A2342]">
                نموذج المحادثة
              </label>
              <input
                id="ai-llm-model-input"
                type="text"
                dir="ltr"
                value={draft.llm_model}
                onChange={(event) => onDraftChange?.({ llm_model: event.currentTarget.value })}
                disabled={operationBusy}
                aria-describedby="ai-llm-model-hint"
                className={inputClass}
                placeholder="qwen2.5:14b"
              />
              <p id="ai-llm-model-hint" className="mt-1.5 text-[11px] leading-5 text-slate-600">
                اسم النموذج كما يعرّفه المزوّد.
              </p>
            </div>

            <div>
              <label htmlFor="ai-embedding-model-input" className="block text-xs font-semibold text-[#0A2342]">
                نموذج التضمين
              </label>
              <input
                id="ai-embedding-model-input"
                type="text"
                dir="ltr"
                value={draft.embedding_model}
                onChange={(event) => onDraftChange?.({ embedding_model: event.currentTarget.value })}
                disabled={operationBusy}
                aria-describedby="ai-embedding-model-hint"
                className={inputClass}
                placeholder={embeddingDefault ? `افتراضي المزوّد: ${embeddingDefault}` : "افتراضي المزوّد"}
              />
              <p id="ai-embedding-model-hint" className="mt-1.5 text-[11px] leading-5 text-slate-600">
                اتركه فارغًا لاستخدام الافتراض الرسمي للمزوّد.
              </p>
            </div>

            {effectiveGeminiOnly && (
              <div className="md:col-span-2">
                <label htmlFor="gemini-api-key-input" className="block text-xs font-semibold text-[#0A2342]">
                  مفتاح Gemini API
                </label>
                <input
                  id="gemini-api-key-input"
                  type="password"
                  dir="ltr"
                  autoComplete="new-password"
                  value={geminiApiKey}
                  onChange={(event) => onGeminiApiKeyChange?.(event.currentTarget.value)}
                  disabled={operationBusy}
                  placeholder={
                    view.gemini_configured
                      ? "مفتاح مضبوط — اتركه فارغًا للإبقاء عليه"
                      : "AIza..."
                  }
                  aria-describedby="gemini-api-key-hint"
                  className={inputClass}
                />
                <p id="gemini-api-key-hint" className="mt-1.5 text-[11px] leading-5 text-slate-600">
                  {view.gemini_configured
                    ? "المفتاح الحالي مضبوط ولا يُعرض. إدخال قيمة جديدة يستبدله في الذاكرة فقط."
                    : "يُستخدم داخل عملية API فقط ولا يُحفظ في قاعدة البيانات أو يُعاد إلى المتصفح."}
                </p>
              </div>
            )}

            {needsApiKey && (
              <div
                className="rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] p-3.5 md:col-span-2"
                aria-label="حالة مفتاح API"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="text-xs font-semibold text-[#0A2342]">
                      {tenantMode ? "مفتاح API الخاص بالمؤسسة" : "مفتاح API للمنصة"}
                    </div>
                    <div className="mt-1 text-xs text-slate-600">
                      {view.api_key_configured && !providerChanged
                        ? "المفتاح المضبوط محفوظ في ذاكرة خدمة API ولا تُعرض قيمته."
                        : "أدخل مفتاح المزوّد المختار؛ لن يُعاد إلى المتصفح أو يُكتب في السجلات."}
                    </div>
                  </div>
                  <span
                    className={`inline-flex items-center rounded-full border px-2.5 py-1 text-[11px] font-bold ${
                      !needsApiKey || (view.api_key_configured && !providerChanged)
                        ? "border-emerald-300 bg-emerald-50 text-emerald-800"
                        : "border-amber-300 bg-amber-50 text-amber-800"
                    }`}
                  >
                    {!needsApiKey
                      ? "لا يتطلب مفتاحًا"
                      : view.api_key_configured && !providerChanged
                        ? "المفتاح مضبوط"
                        : "المفتاح غير مضبوط"}
                  </span>
                </div>
                {needsApiKey && !keyInputVisible && (
                  <button
                    type="button"
                    onClick={onToggleKeyInput}
                    disabled={operationBusy}
                    className="mt-2 rounded-lg border border-[#007681]/35 bg-white px-3 py-1.5 text-xs font-semibold text-[#004D54] hover:bg-[#EFFBFC] disabled:opacity-60"
                  >
                    استبدال المفتاح
                  </button>
                )}
                {keyInputVisible && (
                  <div className="mt-3">
                    <label htmlFor="ai-api-key-input" className="block text-xs font-semibold text-[#0A2342]">
                      مفتاح {draft.llm_provider === "gemini" ? "Gemini" : "OpenAI"} API
                    </label>
                    <input
                      id="ai-api-key-input"
                      type="password"
                      dir="ltr"
                      autoComplete="new-password"
                      value={apiKey}
                      onChange={(event) => onApiKeyChange?.(event.currentTarget.value)}
                      disabled={operationBusy}
                      placeholder={view.api_key_configured ? "أدخل المفتاح الجديد للاستبدال" : "أدخل المفتاح"}
                      className={inputClass}
                    />
                  </div>
                )}
              </div>
            )}

            <div>
              <label htmlFor="ai-embedding-dimensions-input" className="block text-xs font-semibold text-[#0A2342]">
                أبعاد التضمين
              </label>
              <input
                id="ai-embedding-dimensions-input"
                type="number"
                dir="ltr"
                min={MIN_DIMENSIONS}
                max={MAX_DIMENSIONS}
                step={1}
                value={draft.embedding_dimensions}
                onChange={(event) => onDraftChange?.({ embedding_dimensions: event.currentTarget.value })}
                disabled={operationBusy}
                aria-describedby="ai-embedding-dimensions-hint"
                className={inputClass}
              />
              <p id="ai-embedding-dimensions-hint" className="mt-1.5 text-[11px] leading-5 text-slate-600">
                عدد صحيح بين {MIN_DIMENSIONS} و{MAX_DIMENSIONS} — تغييره يستوجب إعادة الفهرسة.
              </p>
            </div>

            {!effectiveGeminiOnly && draft.llm_provider === "ollama" && (
              <div>
                <label htmlFor="ai-ollama-url-input" className="block text-xs font-semibold text-[#0A2342]">
                  عنوان خدمة Ollama
                </label>
                <input
                  id="ai-ollama-url-input"
                  type="url"
                  dir="ltr"
                  value={draft.ollama_base_url}
                  onChange={(event) => onDraftChange?.({ ollama_base_url: event.currentTarget.value })}
                  disabled={operationBusy}
                  className={inputClass}
                  placeholder="http://localhost:11434"
                />
              </div>
            )}

            {!effectiveGeminiOnly && draft.llm_provider === "openai" && (
              <div>
                <label htmlFor="ai-openai-url-input" className="block text-xs font-semibold text-[#0A2342]">
                  عنوان OpenAI/OpenRouter
                </label>
                <input
                  id="ai-openai-url-input"
                  type="url"
                  dir="ltr"
                  value={draft.openai_base_url}
                  onChange={(event) => onDraftChange?.({ openai_base_url: event.currentTarget.value })}
                  disabled={operationBusy}
                  className={inputClass}
                  placeholder="https://api.openai.com/v1"
                />
              </div>
            )}

            <div>
              <label htmlFor="ai-rag-threshold-input" className="block text-xs font-semibold text-[#0A2342]">
                عتبة درجة التطابق (RAG)
              </label>
              <input
                id="ai-rag-threshold-input"
                type="number"
                dir="ltr"
                step="0.05"
                min="0"
                max="1"
                value={draft.rag_score_threshold}
                onChange={(event) => onDraftChange?.({ rag_score_threshold: event.currentTarget.value })}
                disabled={operationBusy}
                aria-describedby="ai-rag-threshold-hint"
                className={inputClass}
              />
              <p id="ai-rag-threshold-hint" className="mt-1.5 text-[11px] leading-5 text-slate-600">
                رقم بين 0 و1 — لا تُعرض في المحادثة مصادر دون هذه الدرجة.
              </p>
            </div>
          </div>

          <div className="mt-5 flex flex-col gap-2.5 sm:flex-row">
            <button
              type="button"
              onClick={onTestConnection}
              disabled={operationBusy}
              className="inline-flex w-full items-center justify-center gap-2 rounded-xl border border-[#007681]/35 bg-[#EFFBFC] px-4 py-2.5 text-sm font-bold text-[#004D54] shadow-sm hover:bg-[#CBF4F7] disabled:cursor-not-allowed disabled:opacity-60 sm:w-auto"
            >
              {testing ? (
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : (
                <PlugZap className="h-4 w-4" aria-hidden="true" />
              )}
              <span>{testing ? "جارٍ فحص الاتصال…" : "اختبار الاتصال"}</span>
            </button>
            <button
              type="button"
              onClick={onSave}
              disabled={operationBusy}
              className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-[#007681] px-4 py-2.5 text-sm font-bold text-white shadow-sm hover:bg-[#00636D] disabled:cursor-not-allowed disabled:opacity-60 sm:w-auto"
            >
              {saving ? (
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : (
                <Save className="h-4 w-4" aria-hidden="true" />
              )}
              <span>
                {saving
                  ? "جارٍ حفظ الإعدادات…"
                  : effectiveGeminiOnly
                    ? "تفعيل Gemini وحفظ الإعدادات"
                    : "حفظ الإعدادات"}
              </span>
            </button>
          </div>

          <p className="mt-3 flex items-center gap-1.5 text-[11px] font-medium text-slate-500">
            <KeyRound className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>
              {tenantMode
                ? "مفتاح API لا يُحفظ في قاعدة البيانات ولا يُعاد إلى الواجهة؛ يبقى في ذاكرة خدمة API."
                : needsApiKey
                  ? "مفتاح API لا يُحفظ في قاعدة البيانات ولا يُعاد إلى الواجهة؛ يبقى في ذاكرة خدمة API."
                  : effectiveGeminiOnly
                    ? "مفتاح Gemini لا يُحفظ في قاعدة البيانات؛ يبقى في ذاكرة خدمة API حتى إعادة تشغيلها."
                    : "المفاتيح السحابية تُدار من بيئة التشغيل حصراً (.env) ولا تُدخل من هنا"}
            </span>
          </p>

          {testing && (
            <div role="status" aria-live="polite" className="mt-4 flex items-center gap-2 text-sm font-medium text-slate-600">
              <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
              <span>يجري فحص المزوّد والتضمين الآن…</span>
            </div>
          )}

          {testResult && !testing && (
            <div
              className="mt-4 rounded-xl border border-slate-200 bg-slate-50/60 p-4"
              aria-label="نتائج فحص الاتصال"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-sm font-bold text-[#0A2342]">نتائج فحص الاتصال</h4>
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-bold ${
                    testResult.all_ok
                      ? "bg-emerald-100 text-emerald-800"
                      : "bg-rose-100 text-rose-800"
                  }`}
                >
                  {testResult.all_ok ? (
                    <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                  ) : (
                    <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                  )}
                  <span>{testResult.all_ok ? "جميع الفحوص ناجحة" : "فشل فحص أو أكثر"}</span>
                </span>
              </div>
              {testResult.outcome && (
                <p
                  role="status"
                  className={`mt-3 rounded-lg border px-3 py-2 text-xs font-medium ${
                    testResult.all_ok
                      ? testResult.outcome === "isolated_mock"
                        ? "border-sky-300 bg-sky-50 text-sky-900"
                        : "border-emerald-300 bg-emerald-50 text-emerald-900"
                      : "border-rose-300 bg-rose-50 text-rose-900"
                  }`}
                >
                  {RESULT_OUTCOME_LABELS[testResult.outcome] ?? testResult.outcome}
                </p>
              )}
              <ul className="mt-3 space-y-2" aria-label="قائمة فحوص الاتصال">
                {testResult.checks.map((check) => (
                  <li key={check.name} className="flex items-start gap-2">
                    {check.ok ? (
                      <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" aria-hidden="true" />
                    ) : (
                      <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" aria-hidden="true" />
                    )}
                    <span className="text-sm leading-6 text-slate-700">{check.detail}</span>
                    <span className="sr-only">{check.ok ? "ناجح" : "فاشل"}</span>
                  </li>
                ))}
              </ul>
              <p className="mt-2 text-[11px] text-slate-500" dir="ltr">
                provider: {testResult.provider} · embedding: {testResult.embedding_model}
              </p>
            </div>
          )}
        </section>
      )}

      {view && canManage && !view.can_persist && (
        <p className="text-xs leading-6 text-amber-800">
          نمط بلا قاعدة منصة: أي تعديل يبقى في الذاكرة ولن يُحفظ — راجع توصيل PostgreSQL.
        </p>
      )}

      {!canManage && (
        <p className="text-[11px] leading-5 text-amber-800">
          {tenantMode
            ? "إدارة إعدادات النموذج وفحص الاتصال تتطلبان دور مالك المؤسسة أو مسؤولها المخوّل."
            : "تعديل مزوّد الذكاء وفحص الاتصال يتطلبان دور مدير المنصة. يتحقق الخادم من الصلاحية عند كل طلب."}
        </p>
      )}
    </div>
  );
}

export function AiProviderTab({
  className = "",
  tenantMode = false,
}: {
  className?: string;
  tenantMode?: boolean;
}) {
  const [view, setView] = useState<AISettingsView | null>(null);
  const [draft, setDraft] = useState<AiSettingsDraft | null>(null);
  const [apiKey, setApiKey] = useState("");
  const [showKeyInput, setShowKeyInput] = useState(false);
  const [loadState, setLoadState] = useState<AiSettingsLoadState>("loading");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<AIConnectionTestResult | null>(null);
  const [notice, setNotice] = useState<AiSettingsNotice>(null);
  const requestVersion = useRef(0);
  const mounted = useRef(true);
  const activeLoad = useRef<AbortController | null>(null);
  const operationLock = useRef(new AiSettingsOperationLock());
  const roles = getStoredUser()?.roles ?? [];
  const canManage = roles.some((role) =>
    ["owner", "admin", "platform_admin"].includes(role)
  );

  const load = useCallback(async (): Promise<boolean> => {
    const version = ++requestVersion.current;
    activeLoad.current?.abort();
    const controller = new AbortController();
    activeLoad.current = controller;
    setLoadState("loading"); setLoadError(null);
    try {
      const result = tenantMode
        ? await aiSettingsApi.getOrganizationSettings(controller.signal)
        : await aiSettingsApi.getSettings(controller.signal);
      if (!mounted.current || version !== requestVersion.current) return false;
      setView(result);
      setDraft(createDraftFromView(result));
      setApiKey("");
      setShowKeyInput(false);
      setTestResult(null);
      setLoadState("success"); return true;
    } catch (error) {
      if (!mounted.current || version !== requestVersion.current || (error instanceof DOMException && error.name === "AbortError")) return false;
      const message = error instanceof Error ? error.message : "تعذر تحميل إعدادات المزوّد.";
      setView(null); setDraft(null); setLoadState("error"); setLoadError(message); return false;
    }
  }, [tenantMode]);

  useEffect(() => {
    mounted.current = true;
    void load();
    return () => {
      mounted.current = false;
      requestVersion.current += 1;
      activeLoad.current?.abort();
      setView(null);
    };
  }, [load]);

  const handleDraftChange = useCallback((patch: Partial<AiSettingsDraft>) => {
    setDraft((current) => (current ? { ...current, ...patch } : current));
    setTestResult(null);
  }, []);

  const handleSave = async () => {
    if (!view || !draft || !canManage) return;
    const invalid = validateAiSettingsDraft(draft);
    if (invalid) { setNotice({ tone: "error", message: invalid }); return; }
    if (!operationLock.current.tryStart()) return;
    setSaving(true); setNotice(null);
    try {
      let updated: AISettingsView;
      const changes = collectChangedFields(view, draft);
      const trimmedKey = apiKey.trim();
      if (tenantMode) {
        if (!Object.keys(changes).length && !trimmedKey) {
          setNotice({ tone: "info", message: "لا توجد تغييرات للحفظ." });
          return;
        }
        updated = await aiSettingsApi.updateOrganizationSettings({
          ...changes,
          ...(trimmedKey ? { api_key: trimmedKey } : {}),
        });
      } else if (draft.llm_provider === "gemini") {
        if (!Object.keys(changes).length && !trimmedKey) {
          setNotice({ tone: "info", message: "لا توجد تغييرات للحفظ." });
          return;
        }
        updated = await aiSettingsApi.configureGemini({
          api_key: trimmedKey || undefined,
          llm_model: draft.llm_model.trim(),
          embedding_model: draft.embedding_model.trim(),
          embedding_dimensions: Number.parseInt(draft.embedding_dimensions, 10),
        });
      } else {
        if (!Object.keys(changes).length) {
          setNotice({ tone: "info", message: "لا توجد تغييرات للحفظ." });
          return;
        }
        updated = await aiSettingsApi.updateSettings(changes);
      }
      setApiKey("");
      setShowKeyInput(false);
      if (!mounted.current) return;
      setView(updated);
      setDraft(createDraftFromView(updated));
      setTestResult(null);
      setNotice({
        tone: "success",
        message: tenantMode
          ? "تم حفظ الإعدادات وتأكيدها من الخادم لهذه المؤسسة."
          : "تم حفظ إعدادات المنصة وتأكيدها من الخادم، وتُستخدم في المحادثات.",
      });
    } catch (error) {
      if (mounted.current) {
        setNotice({ tone: "error", message: error instanceof Error ? error.message : "تعذر حفظ إعدادات المزوّد." });
      }
    } finally {
      operationLock.current.finish();
      if (mounted.current) setSaving(false);
    }
  };

  const handleTestConnection = async () => {
    if (!canManage || !operationLock.current.tryStart()) return;
    setTesting(true); setNotice(null);
    try {
      const result = tenantMode
        ? await aiSettingsApi.testOrganizationConnection()
        : await aiSettingsApi.testConnection();
      if (!mounted.current) return;
      setTestResult(result);
    } catch (error) {
      if (!mounted.current) return;
      setTestResult(null);
      setNotice({ tone: "error", message: error instanceof Error ? error.message : "تعذر فحص اتصال المزوّد." });
    } finally {
      operationLock.current.finish();
      if (mounted.current) setTesting(false);
    }
  };

  return (
    <AiProviderView
      view={view}
      loadState={loadState}
      loadError={loadError}
      canManage={canManage}
      draft={draft}
      onDraftChange={handleDraftChange}
      onRefresh={() => void load()}
      onTestConnection={() => void handleTestConnection()}
      onSave={() => void handleSave()}
      tenantMode={tenantMode}
      apiKey={apiKey}
      onApiKeyChange={setApiKey}
      showKeyInput={showKeyInput}
      onToggleKeyInput={() => setShowKeyInput((open) => !open)}
      saving={saving}
      testing={testing}
      testResult={testResult}
      notice={notice}
      className={className}
    />
  );
}
