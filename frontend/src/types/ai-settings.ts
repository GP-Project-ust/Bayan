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

/** فحص واحد من فحوص الاتصال الحية للمزوّد. */
export interface AIConnectionCheck {
  name: string;
  ok: boolean;
  detail: string;
}

/** نتيجة POST /api/v1/ai/settings/test الكاملة. */
export interface AIConnectionTestResult {
  provider: string;
  embedding_model: string;
  checks: AIConnectionCheck[];
  all_ok: boolean;
}
