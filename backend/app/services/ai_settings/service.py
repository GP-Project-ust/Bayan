"""منطق إعدادات الذكاء الموحّد: التطبيق وقت التشغيل، الحفظ، وفحص الاتصال.

النموذج: إعدادات البيئة (‎.env) هي الخط الأساس، وأي قيمة حُفظت من الواجهة
تتجاوزها عند الإقلاع وبعد كل حفظ ناجح. التطبيق يجري على النسخة المشتركة من
``get_settings()`` تحت قفل واحد — فترى كل الطلبات اللاحقة القيم الجديدة فوراً
دون إعادة تشغيل. المفاتيح السحابية تبقى في بيئة التشغيل حصراً (لا تُدار هنا).
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any

import httpx

from app.core.config import (
    PROVIDER_EMBEDDING_DEFAULTS,
    SUPPORTED_AI_PROVIDERS,
    get_settings,
)
from app.core.logging import logger
from app.services.ai_settings.models import AISettingsUpdate, AISettingsView
from app.services.ai_settings.repository import AISettingsRepository
from app.services.ingestion.runtime import is_postgres_platform, normalize_postgres_dsn

_APPLY_LOCK = threading.RLock()

# الحقول القابلة للإدارة من الواجهة — لا شيء غيرها يُطبَّق أو يُخزَّن
_MANAGED_FIELDS = (
    "llm_provider",
    "llm_model",
    "embedding_model",
    "embedding_dimensions",
    "ollama_base_url",
    "openai_base_url",
    "rag_score_threshold",
)

# مطابقات التحويل النصي لكل حقل عند الحفظ والتحميل
_FIELD_TYPES: dict[str, type] = {
    "llm_provider": str,
    "llm_model": str,
    "embedding_model": str,
    "embedding_dimensions": int,
    "ollama_base_url": str,
    "openai_base_url": str,
    "rag_score_threshold": float,
}


class AISettingsError(ValueError):
    """قيمة مقترحة لا تجتاز التحقق — رسالة آمنة للعرض في الواجهة."""


def _repository() -> AISettingsRepository | None:
    """مخزن PostgreSQL عند توفر قاعدة المنصة، وإلا لا استمرارية (env فقط)."""
    settings = get_settings()
    if not is_postgres_platform():
        return None
    return AISettingsRepository(normalize_postgres_dsn(settings.database_url))


def embedding_identity(provider: str, model: str, dimensions: int) -> str:
    """هوية إعداد التضمين — تغيّرها يعني وجوب إعادة فهرسة المستندات."""
    return f"{provider.strip().lower()}:{model.strip()}:{int(dimensions)}"


def _coerce(field: str, raw: str) -> Any:
    try:
        if _FIELD_TYPES[field] is int:
            return int(raw)
        if _FIELD_TYPES[field] is float:
            return float(raw)
        return raw
    except (TypeError, ValueError) as exc:
        raise AISettingsError(f"قيمة محفوظة غير صالحة للحقل {field}") from exc


def apply_overrides(overrides: dict[str, Any]) -> None:
    """تطبيق القيم المحفوظة على النسخة المشتركة من الإعدادات — فوراً وبأمان.

    تحدث تحت قفل واحد؛ القراء المتزامنون يرون إما القيم القديمة أو الجديدة
    كاملة (لا قيماً نصف مطبقة) لأن كل ``setattr`` على سلاسل نصية/أعداد ذرّي.
    """
    settings = get_settings()
    with _APPLY_LOCK:
        for field, value in overrides.items():
            if field not in _MANAGED_FIELDS:
                continue
            if value is None:
                continue
            current = getattr(settings, field, None)
            if current != value:
                setattr(settings, field, value)
                logger.info(
                    "طُبّق إعداد ذكاء وقت التشغيل: %s = %s (كان: %s)",
                    field,
                    value,
                    current,
                )


def reset_runtime_overrides() -> None:
    """إعادة الحقول المُدارة إلى قيم بيئة التشغيل (اختبارات وإدارة)."""
    import os

    from app.core.config import Settings

    settings = get_settings()
    with _APPLY_LOCK:
        for field in _MANAGED_FIELDS:
            raw = os.getenv(field.upper())
            if raw is not None:
                setattr(settings, field, _coerce(field, raw))
            else:
                setattr(settings, field, Settings.model_fields[field].default)


def bootstrap_runtime_settings() -> bool:
    """تحميل الإعدادات المحفوظة عند الإقلاع — فشل القاعدة لا يعطل التطبيق.

    يعيد True إن وُجدت إعدادات محفوظة وطُبّقت. بيئة بلا PostgreSQL تبقى
    على إعدادات البيئة فقط مع تحذير واحد في السجل (لا ضجيج عند كل طلب).
    """
    repository = _repository()
    if repository is None:
        logger.warning(
            "قاعدة المنصة ليست PostgreSQL — إعدادات الذكاء من البيئة فقط (بلا حفظ)"
        )
        return False
    try:
        repository.ensure_schema()
        stored = repository.load()
    except Exception as exc:  # noqa: BLE001 — فشل مفتوح إلى إعدادات البيئة
        logger.warning("تعذر تحميل إعدادات الذكاء المحفوظة: %s", type(exc).__name__)
        return False
    if not stored:
        return False
    overrides: dict[str, Any] = {}
    for field, raw in stored.items():
        if field in _MANAGED_FIELDS:
            overrides[field] = _coerce(field, raw)
    validate_effective(overrides)
    apply_overrides(overrides)
    logger.info("طُبّقت إعدادات الذكاء المحفوظة (%d حقلاً) عند الإقلاع", len(overrides))
    return True


def validate_effective(overrides: dict[str, Any]) -> None:
    """تحقق صارم من التركيبة الفعالة (المستقبلية) قبل أي تطبيق أو حفظ.

    تُطبَّق على مزيج (الإعدادات الحالية + المقترحات) كي تُرفض التركيبات
    المكسورة (مثل مزوّد سحابي بلا نموذج) قبل المساس بالحالة المشتركة.
    """
    current = get_settings()
    merged = {
        field: overrides.get(field, getattr(current, field))
        for field in _MANAGED_FIELDS
    }

    provider = str(merged["llm_provider"]).strip().lower()
    if provider not in SUPPORTED_AI_PROVIDERS:
        raise AISettingsError(
            f"مزوّد غير معتمد: {provider!r} (المعتمد: {sorted(SUPPORTED_AI_PROVIDERS)})"
        )

    if not str(merged["llm_model"]).strip():
        raise AISettingsError("اسم نموذج المحادثة مطلوب")

    model = str(merged["embedding_model"]).strip()
    if model and provider in PROVIDER_EMBEDDING_DEFAULTS:
        # اسم صريح لنموذج تضمين — يُقبل كما هو (يتيح نماذج Ollama البديلة)
        pass
    elif not model and provider not in PROVIDER_EMBEDDING_DEFAULTS:
        raise AISettingsError("لا يوجد افتراض تضمين لهذا المزوّد — حدد نموذجاً")

    dimensions = int(merged["embedding_dimensions"])
    if not 64 <= dimensions <= 4096:
        raise AISettingsError("أبعاد التضمين يجب أن تكون بين 64 و 4096")

    for url_field in ("ollama_base_url", "openai_base_url"):
        url = str(merged[url_field]).strip()
        if url and not url.lower().startswith(("http://", "https://")):
            raise AISettingsError(f"رابط {url_field} يجب أن يبدأ بـ http:// أو https://")

    threshold = float(merged["rag_score_threshold"])
    if not 0.0 <= threshold <= 1.0:
        raise AISettingsError("عتبة تشابه RAG يجب أن تكون بين 0.0 و 1.0")


def effective_embedding_identity() -> str:
    """هوية التضمين الفعالة الآن (تُستخدم لتحذير إعادة الفهرسة)."""
    settings = get_settings()
    return embedding_identity(
        settings.llm_provider,
        settings.effective_embedding_model,
        settings.embedding_dimensions,
    )


def describe(persisted_identity: str | None = None) -> AISettingsView:
    """بناء العرض الكامل للإعدادات (بدون أي أسرار)."""
    settings = get_settings()
    explicit_model = settings.embedding_model.strip()
    repository = _repository()
    can_persist = repository is not None
    meta = {}
    if can_persist:
        try:
            meta = repository.load_meta() if repository else {}
        except Exception:  # noqa: BLE001 — العرض لا ينهار بسبب الميتاداتا
            meta = {}
    current_identity = effective_embedding_identity()
    return AISettingsView(
        llm_provider=settings.llm_provider,
        llm_model=settings.llm_model,
        embedding_model=settings.effective_embedding_model,
        embedding_model_is_default=not explicit_model,
        embedding_dimensions=settings.embedding_dimensions,
        ollama_base_url=settings.ollama_base_url,
        openai_base_url=settings.openai_base_url,
        rag_score_threshold=settings.rag_score_threshold,
        supported_providers=sorted(SUPPORTED_AI_PROVIDERS),
        provider_embedding_defaults=dict(PROVIDER_EMBEDDING_DEFAULTS),
        can_persist=can_persist,
        updated_at=meta.get("updated_at"),
        updated_by=meta.get("updated_by"),
        reindex_required=(
            persisted_identity is not None and persisted_identity != current_identity
        ),
    )


def update(payload: AISettingsUpdate, *, actor: str) -> AISettingsView:
    """تحديث آمن: تحقق ← حفظ ← تطبيق. لا حفظ عند فشل أي خطوة."""
    changes = payload.changed_fields()
    if not changes:
        return describe()

    provider = str(changes.get("llm_provider", get_settings().llm_provider)).strip().lower()
    if provider not in SUPPORTED_AI_PROVIDERS:
        raise AISettingsError(
            f"مزوّد غير معتمد (المعتمد: {sorted(SUPPORTED_AI_PROVIDERS)})"
        )

    previous_identity = effective_embedding_identity()
    # المزوّد المقترح يستبدل نموذج التضمين الصريح إن كان الافتراض هو المستخدم
    proposed = dict(changes)
    if "llm_provider" in proposed and "embedding_model" not in proposed:
        current = get_settings()
        if not current.embedding_model.strip():
            proposed["embedding_model"] = ""

    validate_effective(proposed)

    repository = _repository()
    if repository is None:
        # بلا قاعدة: تطبيق مؤقت للعملية الحالية فقط (يُوثّق في العرض)
        apply_overrides(
            {field: value for field, value in proposed.items() if field in _MANAGED_FIELDS}
        )
        view = describe()
        return view.model_copy(update={"can_persist": False})

    serialized = {field: str(value) for field, value in proposed.items()}
    updated_at = datetime.now(timezone.utc).isoformat()
    try:
        repository.ensure_schema()
        repository.save(serialized, updated_by=actor, updated_at=updated_at)
    except AISettingsError:
        raise
    except Exception as exc:  # noqa: BLE001 — فشل الحفظ يوقف التطبيق
        raise AISettingsError("تعذر حفظ الإعدادات في قاعدة المنصة") from exc

    apply_overrides(proposed)
    new_identity = effective_embedding_identity()
    reindex_required = new_identity != previous_identity
    view = describe(persisted_identity=previous_identity)
    if reindex_required:
        logger.warning(
            "تغيّرت هوية التضمين (%s ← %s) — يلزم إعادة فهرسة المستندات",
            previous_identity,
            new_identity,
        )
    return view


# -------------------------------------------------------------- فحص الاتصال

def _check_result(name: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"name": name, "ok": ok, "detail": detail}


def _provider_has_api_key(provider: str) -> bool:
    import os

    if provider == "gemini":
        return bool(
            os.getenv("GEMINI_API_KEY", "").strip()
            or os.getenv("GOOGLE_API_KEY", "").strip()
        )
    if provider == "openai":
        return bool(os.getenv("OPENAI_API_KEY", "").strip())
    return True  # mock وollama لا يحتاجان مفاتيح


def test_connection() -> dict[str, Any]:
    """فحص حي للمزوّد الموحّد: جاهزية الدردشة والتضمين — بلا أي أسرار في النتيجة.

    كل فحص معزول بعلامته الخاصة وزمن استجابته؛ فشل فحص لا يمنع الباقي.
    """
    from app.core.embeddings import get_embeddings

    settings = get_settings()
    provider = settings.llm_provider.strip().lower()
    checks: list[dict[str, Any]] = []

    if provider == "mock":
        checks.append(_check_result("mock", True, "وضع حتمي بلا اتصال — جاهز دائماً"))
    elif provider == "ollama":
        try:
            response = httpx.get(
                settings.ollama_base_url.rstrip("/") + "/api/tags", timeout=5
            )
            payload = response.json() if response.status_code == 200 else {}
            names = sorted(
                model.get("name", "") for model in payload.get("models", []) if model.get("name")
            )
            detail = f"الخادم يعمل — {len(names)} نموذجاً متاحاً"
            missing = [
                name
                for name in (settings.llm_model, settings.effective_embedding_model)
                if name
                and not any(
                    available == name or available.startswith(name + ":") for available in names
                )
            ]
            if missing:
                detail += f" (نواقص محتملة: {', '.join(missing)} — راجع make llm)"
            checks.append(_check_result("ollama", response.status_code == 200, detail))
        except Exception as exc:  # noqa: BLE001
            checks.append(
                _check_result("ollama", False, f"تعذر الوصول إلى Ollama ({type(exc).__name__})")
            )
    else:  # openai / gemini — فحص وجود المفتاح في البيئة (لا تُكشف قيمته أبداً)
        has_key = _provider_has_api_key(provider)
        detail = (
            "المفتاح مضبوط في بيئة التشغيل"
            if has_key
            else f"مفتاح {provider.upper()} غير مضبوط في البيئة — الدردشة والتضمين سيفشلان"
        )
        checks.append(_check_result(f"{provider}_api_key", has_key, detail))

    # فحص التضمين الحي: تضمين جملة قصيرة والتحقق من الأبعاد
    try:
        vectors = get_embeddings(["فحص اتصال التضمين"])
        dimensions_ok = len(vectors) == 1 and len(vectors[0]) == settings.embedding_dimensions
        checks.append(
            _check_result(
                "embedding",
                dimensions_ok,
                f"التضمين يعمل بأبعاد {settings.embedding_dimensions}"
                if dimensions_ok
                else f"أعاد المزوّد أبعاداً غير متطابقة (المتوقع {settings.embedding_dimensions})",
            )
        )
    except Exception as exc:  # noqa: BLE001
        checks.append(
            _check_result("embedding", False, f"تعذر التضمين ({type(exc).__name__})")
        )

    return {
        "provider": provider,
        "embedding_model": settings.effective_embedding_model,
        "checks": checks,
        "all_ok": all(check["ok"] for check in checks),
    }
