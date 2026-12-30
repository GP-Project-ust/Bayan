"""عقود إعدادات الذكاء الموحّد: التحقق الصارم قبل أي تطبيق أو تخزين."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ProviderName = Literal["mock", "ollama", "openai", "gemini"]
OcrProviderName = Literal["auto", "gemini", "openai", "tesseract", "none"]

MIN_DIMENSIONS = 64
MAX_DIMENSIONS = 4096


class AISettingsUpdate(BaseModel):
    """حمولة تحديث إعدادات المزوّد — كل الحقول اختيارية (تحديث جزئي آمن).

    المفاتيح السحابية ليست جزءاً من العقد: تُدار من بيئة التشغيل حصراً
    ولا تُخزَّن في قاعدة البيانات أبداً.
    """

    llm_provider: ProviderName | None = None
    llm_model: str | None = Field(default=None, min_length=1, max_length=160)
    embedding_model: str | None = Field(
        default=None, max_length=160,
        description="فارغ = الافتراض الرسمي للمزوّد",
    )
    embedding_dimensions: int | None = Field(
        default=None, ge=MIN_DIMENSIONS, le=MAX_DIMENSIONS
    )
    ollama_base_url: str | None = Field(default=None, min_length=1, max_length=300)
    openai_base_url: str | None = Field(
        default=None, max_length=300,
        description="فارغ = نقطة OpenAI الرسمية (أو OpenRouter عند الضبط)",
    )
    rag_score_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    ocr_provider: OcrProviderName | None = None

    def changed_fields(self) -> dict[str, object]:
        return {
            field: value
            for field, value in self.model_dump(exclude_none=True).items()
        }


class GeminiAPIKeyUpdate(BaseModel):
    """إعداد Gemini من لوحة الإدارة دون تخزين المفتاح في قاعدة البيانات."""

    api_key: str | None = Field(default=None, min_length=10, max_length=512)
    llm_model: str | None = Field(default=None, min_length=1, max_length=160)
    embedding_model: str | None = Field(default=None, max_length=160)
    embedding_dimensions: int | None = Field(
        default=None, ge=MIN_DIMENSIONS, le=MAX_DIMENSIONS
    )


class TenantAISettingsUpdate(AISettingsUpdate):
    """إعدادات النموذج الخاصة بمؤسسة، مع مفتاح اختياري لا يُعاد ولا يُسجَّل."""

    api_key: str | None = Field(default=None, min_length=4, max_length=512)

    def tenant_changes(self) -> dict[str, object]:
        return self.model_dump(exclude_none=True, exclude={"api_key"})


class AISettingsView(BaseModel):
    """العرض الكامل لحالة الإعدادات للقراءة من الواجهات."""

    llm_provider: str
    llm_model: str
    embedding_model: str
    embedding_model_is_default: bool
    embedding_dimensions: int
    ollama_base_url: str
    openai_base_url: str
    rag_score_threshold: float
    ocr_provider: str = "auto"
    supported_providers: list[str]
    provider_embedding_defaults: dict[str, str]
    can_persist: bool
    updated_at: str | None = None
    updated_by: str | None = None
    reindex_required: bool = Field(
        default=False,
        description="تغيّرت هوية التضمين عن آخر حفظ — يلزم إعادة فهرسة المستندات",
    )
    gemini_configured: bool = Field(
        default=False,
        description="وجود إعداد Gemini دون كشف المفتاح",
    )
    api_key_configured: bool = Field(
        default=False,
        description="وجود مفتاح للمزوّد الحالي دون كشف قيمته",
    )
