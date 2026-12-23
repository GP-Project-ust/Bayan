/**
 * عقد إعدادات الذكاء الموحّد (ADR-008) — مطابق لعقد خدمة
 * ‎/api/v1/ai/settings حصراً: لا حقول خارج العقد ولا أسرار.
 */

/**
 * العرض الكامل لإعدادات المزوّد الموحّد كما تعيده خدمة
 * GET/PUT /api/v1/ai/settings (بلا أي مفاتيح سحابية).
 */
export interface AISettingsView {
  llm_provider: string;
  llm_model: string;
  embedding_model: string;
  embedding_model_is_default: boolean;
  embedding_dimensions: number;
  ollama_base_url: string;
  openai_base_url: string;
  rag_score_threshold: number;
  supported_providers: string[];
  provider_embedding_defaults: Record<string, string>;
  can_persist: boolean;
  updated_at: string | null;
  updated_by: string | null;
  reindex_required: boolean;
  /** لا يعيد المفتاح؛ يوضح وجوده فقط. */
  gemini_configured?: boolean;
  api_key_configured?: boolean;
}

/**
 * حمولة تحديث جزئي — كل الحقول اختيارية، وتُرسل الحقول المتغيّرة فقط.
 * المفاتيح السحابية ليست جزءاً من العقد أبداً.
 */
export interface AISettingsUpdate {
  llm_provider?: string;
  llm_model?: string;
  embedding_model?: string;
  embedding_dimensions?: number;
  ollama_base_url?: string;
  openai_base_url?: string;
  rag_score_threshold?: number;
}

/** إعداد Gemini من لوحة الإدارة — api_key لا يُخزّن في قاعدة البيانات. */
export interface GeminiSettingsUpdate {
  api_key?: string;
  llm_model?: string;
  embedding_model?: string;
  embedding_dimensions?: number;
}

/** تحديث إعدادات النموذج الخاصة بالمؤسسة، مع مفتاح اختياري لا يُعاد للواجهة. */
export interface TenantAISettingsUpdate extends AISettingsUpdate {
  api_key?: string;
}

/** فحص واحد من فحوص الاتصال الحية للمزوّد. */
export interface AIConnectionCheck {
  name: string;
  ok: boolean;
  detail: string;
  category?: string;
}

/** نتيجة فحص الاتصال: outcome يميّز النجاح/غياب المفتاح/رفض الاعتماد/تعذر الوصول. */
export interface AIConnectionTestResult {
  provider: string;
  embedding_model: string;
  checks: AIConnectionCheck[];
  all_ok: boolean;
  outcome?: string;
  isolated?: boolean;
}
