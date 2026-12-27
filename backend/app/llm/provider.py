"""مصنع النماذج الموحّد — البوابة الوحيدة في بيان للاتصال بأي نموذج لغوي.

قاعدة دستورية: **لا يستورد أي وكيل SDK مزوّداً مباشرةً** —
كل وكيل يطلب نموذجه عبر get_llm(role) فيحصل على:
  1) نموذجاً مضبوطاً مسبقاً بدوره (درجة حرارة منخفضة للـ SQL، ...)
  2) مزوّداً قابلاً للتبديل من متغير واحد LLM_PROVIDER دون أي تغيير في الكود.

الأدوار المعتمدة (وفق وثيقة التصميم — الوكلاء الخمسة):
  supervisor  — توجيه سريع: نموذج خفيف ودرجة حرارة 0 (قرارات حتمية)
  sql         — توليد SQL: أقوى نموذج متاح ودرجة حرارة 0 (صحة قبل كل شيء)
  rag         — إجابات موثقة: حرارة منخفضة جداً (بلا اختلاق)
  analyst     — تحليل: حرارة منخفضة (استنتاج مقيد بالبيانات)
  reporter    — تنسيق عربي: حرارة معتدلة (صياغة طبيعية)

المزوّدون (ADR-008 — مزوّد موحّد للدردشة والتضمين معاً):
  mock   — افتراضي التطوير: ردود حتمية بلا أي اتصال (راجع mock.py)
  ollama — محلي: Qwen 2.5 (بلا مفاتيح، داخل شبكة الجامعة)
  openai — سحابي متوافق (يشمل OpenRouter عبر OPENAI_BASE_URL):
           يتطلب حزمة langchain-openai الاختيارية
  gemini — سحابي: يتطلب langchain-google-genai الاختيارية
  الحزم السحابية تُثبَّت عند الحاجة فقط حتى تبقى بيئة الفريق خفيفة، وتُدار
  المفاتيح من .env حصراً — ولا تُرفع إلى Git أبداً.

ملاحظة: anthropic غير معتمد لأنه لا يقدم API للتضمين، والمسار الموحّد
(ADR-008) يشترط مزوّداً واحداً يخدم الدردشة والتضمين معاً.
"""

import os

from langchain_core.language_models.chat_models import BaseChatModel

from app.core.config import get_settings
from app.llm.mock import MockChatModel
from app.services.ai_settings.runtime import current_ai_config, runtime_key

# خرائط الأدوار: نموذج افتراضي لكل دور + درجة حرارة مناسبة لمهمته.
# (النموذج الفعلي يُستبدل من LLM_MODEL عند الرغبة — الأدوار تبقى ثابتة)
ROLE_TEMPERATURES: dict[str, float] = {
    "supervisor": 0.0,
    "sql": 0.0,
    "rag": 0.1,
    "analyst": 0.2,
    "reporter": 0.4,
}

DEFAULT_ROLE = "reporter"  # الدور العام حين لا يحدد الطالب دوره

# حزم SDK السحابية الاختيارية — تُثبَّت عند تفعيل المزوّد فقط
_SDK_PACKAGES = {
    "openai": "langchain-openai",
    "gemini": "langchain-google-genai",
}


def _provider_has_key(provider: str, override_key: str = "") -> bool:
    """Whether a cloud provider has any usable API key configured."""
    if str(override_key or "").strip():
        return True
    if runtime_key(provider):
        return True
    if provider == "gemini":
        return bool(
            os.getenv("GOOGLE_API_KEY", "").strip()
            or os.getenv("GEMINI_API_KEY", "").strip()
        )
    if provider == "openai":
        return bool(os.getenv("OPENAI_API_KEY", "").strip())
    return True


def get_llm(role: str = DEFAULT_ROLE) -> BaseChatModel:
    """إرجاع نموذج محادثة مضبوطاً بالدور المطلوب وفق مزوّد البيئة.

    الاستخدام داخل أي وكيل:
        llm = get_llm("sql")
    """
    if role not in ROLE_TEMPERATURES:
        raise ValueError(f"دور غير معروف: {role!r} (المعتمد: {sorted(ROLE_TEMPERATURES)})")

    settings = get_settings()
    override = current_ai_config()
    if override is not None:
        provider = override.provider.strip().lower()
        model_name = override.llm_model.strip() or settings.llm_model
        ollama_url = override.ollama_base_url or settings.ollama_base_url
        openai_url = override.openai_base_url
        override_key = override.api_key.strip()
    else:
        provider = settings.llm_provider.strip().lower()
        model_name = settings.llm_model
        ollama_url = settings.ollama_base_url
        openai_url = settings.openai_base_url
        override_key = ""

    if provider == "mock":
        return MockChatModel(role=role)

    if provider in ("openai", "gemini") and not _provider_has_key(provider, override_key):
        # Fail safe to the deterministic mock instead of crashing every query
        # after a restart that cleared the in-memory API key.
        return MockChatModel(role=role)

    if provider == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(
            model=model_name,
            base_url=ollama_url,
            temperature=ROLE_TEMPERATURES[role],
        )

    if provider in ("openai", "gemini"):
        # استيراد كسول: الحزم السحابية اختيارية ولا تُثبَّت إلا عند التفعيل
        try:
            if provider == "openai":
                from langchain_openai import ChatOpenAI

                base_url = (
                    openai_url.strip().rstrip("/") or None
                )  # فارغ = نقطة OpenAI الرسمية
                extra = {"base_url": base_url} if base_url else {}
                if override_key:
                    extra["api_key"] = override_key
                return ChatOpenAI(
                    model=model_name,
                    temperature=ROLE_TEMPERATURES[role],
                    max_tokens=settings.llm_max_tokens,
                    **extra,
                )
            from langchain_google_genai import ChatGoogleGenerativeAI

            api_key = (
                override_key
                or runtime_key("gemini")
                or os.getenv("GOOGLE_API_KEY", "").strip()
                or os.getenv("GEMINI_API_KEY", "").strip()
            )
            class _NormalizedGeminiChat(ChatGoogleGenerativeAI):
                """Flatten Gemini 3.x list-of-parts AIMessage.content into plain text."""

                @staticmethod
                def _flatten_msg(msg):
                    content = getattr(msg, "content", None)
                    if isinstance(content, list):
                        parts = []
                        for item in content:
                            if isinstance(item, dict) and item.get("type") == "text":
                                parts.append(str(item.get("text") or ""))
                            elif isinstance(item, str):
                                parts.append(item)
                        if parts:
                            msg = msg.model_copy(update={"content": "".join(parts)})
                    return msg

                def invoke(self, *args, **kwargs):
                    return self._flatten_msg(super().invoke(*args, **kwargs))

                async def ainvoke(self, *args, **kwargs):
                    return self._flatten_msg(await super().ainvoke(*args, **kwargs))

            return _NormalizedGeminiChat(
                model=model_name,
                temperature=ROLE_TEMPERATURES[role],
                **({"google_api_key": api_key} if api_key else {}),
            )
        except ImportError as exc:  # pragma: no cover — يعتمد على بيئة العضو
            raise ValueError(
                f"المزوّد {provider} يتطلب تثبيت {_SDK_PACKAGES[provider]} — "
                "راجع تعليق التثبيت في backend/requirements.txt"
            ) from exc

    if provider == "anthropic":
        raise ValueError(
            "مزوّد anthropic غير معتمد في المسار الموحّد (ADR-008): "
            "لا يقدم API للتضمين، والمزوّد الواحد يجب أن يخدم الدردشة والتضمين معاً. "
            "استخدم ollama أو openai أو gemini."
        )

    raise ValueError(
        f"مزوّد غير مدعوم: {provider!r} "
        "(المعتمد: mock / ollama / openai / gemini)"
    )


def active_provider(settings=None) -> str:
    """Return the provider effective for this request, including tenant scope.

    ``settings`` is passed explicitly by callers so tests can inject a local
    settings object through their module's ``get_settings`` binding.
    """
    override = current_ai_config()
    if override is not None:
        provider = override.provider.strip().lower()
        if provider in ("openai", "gemini") and not _provider_has_key(
            provider, override.api_key.strip(),
        ):
            return "mock"
        return provider
    base = settings if settings is not None else get_settings()
    provider = base.llm_provider.strip().lower()
    if provider in ("openai", "gemini") and not _provider_has_key(provider):
        return "mock"
    return provider
