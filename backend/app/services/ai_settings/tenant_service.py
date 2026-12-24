"""إعدادات مزوّد الذكاء على مستوى المؤسسة مع عزل كامل بين المستأجرين.

الإعدادات غير السرية تُحفظ في ``bayan_tenant_ai_settings`` بمفتاح
``(tenant_id, key)``؛ أمّا مفاتيح API فتبقى خارج قاعدة البيانات وفي ذاكرة
عملية الـ API فقط، ولا تُعاد في أي استجابة ولا تُكتب في السجلات. لكل طلب
محادثة نطاق مؤقت (contextvar) يقرأ إعداد المؤسسة المحفوظ فعليًا.
"""

from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

import httpx

from app.core.config import PROVIDER_EMBEDDING_DEFAULTS, get_settings
from app.services.ai_settings import service as _settings_service
from app.services.ai_settings.models import (
    AISettingsUpdate,
    AISettingsView,
    GeminiAPIKeyUpdate,
    TenantAISettingsUpdate,
)
from app.services.ai_settings.runtime import RuntimeAIConfig, use_ai_config
from app.services.ai_settings.service import (
    _MANAGED_FIELDS,
    AISettingsError,
    _coerce,
    embedding_identity,
    validate_effective,
)

_LOCK = threading.RLock()
_TENANT_KEYS: dict[tuple[str, str], str] = {}
_MEMORY_TENANT_SETTINGS: dict[str, dict[str, str]] = {}
_DB_BACKOFF_UNTIL = 0.0


def _clean_tenant(tenant_id: str) -> str:
    value = str(tenant_id or "").strip()
    if not value or len(value) > 128 or not value.isprintable():
        raise AISettingsError("نطاق المؤسسة غير صالح.")
    return value


def _stored(tenant_id: str) -> dict[str, str]:
    global _DB_BACKOFF_UNTIL
    with _LOCK:
        if time.monotonic() < _DB_BACKOFF_UNTIL:
            return dict(_MEMORY_TENANT_SETTINGS.get(tenant_id, {}))
    repository = _settings_service._repository()
    if repository is None:
        with _LOCK:
            return dict(_MEMORY_TENANT_SETTINGS.get(tenant_id, {}))
    try:
        repository.ensure_schema()
        return repository.load_tenant(tenant_id)
    except Exception:  # noqa: BLE001 — فشل القراءة يعيد للافتراضات
        with _LOCK:
            _DB_BACKOFF_UNTIL = time.monotonic() + 15.0
        return dict(_MEMORY_TENANT_SETTINGS.get(tenant_id, {}))


def _tenant_values(tenant_id: str) -> dict[str, Any]:
    settings = get_settings()
    values: dict[str, Any] = {
        "llm_provider": settings.llm_provider,
        "llm_model": settings.llm_model,
        "embedding_model": settings.embedding_model,
        "embedding_dimensions": settings.embedding_dimensions,
        "ollama_base_url": settings.ollama_base_url,
        "openai_base_url": settings.openai_base_url,
        "rag_score_threshold": settings.rag_score_threshold,
    }
    for field, raw in _stored(tenant_id).items():
        if field in _MANAGED_FIELDS:
            values[field] = _coerce(field, raw)
    return values


def _effective_embedding_model(values: dict[str, Any]) -> str:
    explicit = str(values.get("embedding_model") or "").strip()
    if explicit:
        return explicit
    provider = str(values.get("llm_provider") or "").strip().lower()
    return PROVIDER_EMBEDDING_DEFAULTS.get(provider, "")


def _effective_key(tenant_id: str, provider: str) -> str:
    provider = str(provider or "").strip().lower()
    if provider not in {"gemini", "openai"}:
        return ""
    with _LOCK:
        stored = _TENANT_KEYS.get((tenant_id, provider), "")
    if stored:
        return stored
    # A platform-admin key configured from /platform/settings lives in process
    # memory; tenants without their own key inherit it just like env keys.
    from app.services.ai_settings.runtime import runtime_key

    global_key = runtime_key(provider)
    if global_key:
        return global_key
    if provider == "gemini":
        return os.getenv("GEMINI_API_KEY", "").strip() or os.getenv(
            "GOOGLE_API_KEY", ""
        ).strip()
    return os.getenv("OPENAI_API_KEY", "").strip()


def set_tenant_key(tenant_id: str, provider: str, api_key: str) -> None:
    tenant = _clean_tenant(tenant_id)
    provider = str(provider or "").strip().lower()
    key = str(api_key or "").strip()
    if not key:
        return
    with _LOCK:
        _TENANT_KEYS[(tenant, provider)] = key


def clear_tenant_keys(tenant_id: str | None = None) -> None:
    """مساعدة الاختبارات لمسح مفاتيح الذاكرة دون لمس ملف البيئة."""
    with _LOCK:
        if tenant_id is None:
            _TENANT_KEYS.clear()
            _MEMORY_TENANT_SETTINGS.clear()
            return
        for key in [k for k in _TENANT_KEYS if k[0] == tenant_id]:
            _TENANT_KEYS.pop(key, None)
        _MEMORY_TENANT_SETTINGS.pop(tenant_id, None)


def describe_for_tenant(
    tenant_id: str, *, persisted_identity: str | None = None,
) -> AISettingsView:
    tenant = _clean_tenant(tenant_id)
    values = _tenant_values(tenant)
    provider = str(values["llm_provider"]).strip().lower()
    explicit_embedding = str(values["embedding_model"]).strip()
    embedding_model = _effective_embedding_model(values)
    dimensions = int(values["embedding_dimensions"])
    repository = _settings_service._repository()
    can_persist = repository is not None
    meta: dict[str, str] = {}
    if repository is not None and time.monotonic() >= _DB_BACKOFF_UNTIL:
        try:
            repository.ensure_schema()
            meta = repository.load_tenant_meta(tenant)
        except Exception:  # noqa: BLE001
            meta = {}
    current_identity = embedding_identity(provider, embedding_model, dimensions)
    key_configured = bool(_effective_key(tenant, provider))
    return AISettingsView(
        llm_provider=provider,
        llm_model=str(values["llm_model"]),
        embedding_model=embedding_model,
        embedding_model_is_default=not explicit_embedding,
        embedding_dimensions=dimensions,
        ollama_base_url=str(values["ollama_base_url"]),
        openai_base_url=str(values["openai_base_url"]),
        rag_score_threshold=float(values["rag_score_threshold"]),
        supported_providers=sorted(
            {"mock", "ollama", "openai", "gemini"}
        ),
        provider_embedding_defaults=dict(PROVIDER_EMBEDDING_DEFAULTS),
        can_persist=can_persist,
        updated_at=meta.get("updated_at"),
        updated_by=meta.get("updated_by"),
        reindex_required=(
            persisted_identity is not None and persisted_identity != current_identity
        ),
        gemini_configured=bool(_effective_key(tenant, "gemini")),
        api_key_configured=key_configured,
    )


def update_for_tenant(
    tenant_id: str,
    payload: TenantAISettingsUpdate | AISettingsUpdate,
    *,
    actor: str,
) -> AISettingsView:
    tenant = _clean_tenant(tenant_id)
    if isinstance(payload, TenantAISettingsUpdate):
        changes = payload.tenant_changes()
        supplied_key = (payload.api_key or "").strip()
    else:
        changes = payload.changed_fields()
        supplied_key = ""

    current = _tenant_values(tenant)
    provider = str(changes.get("llm_provider", current["llm_provider"])).strip().lower()
    proposed = {**current, **changes}
    proposed["llm_provider"] = provider
    if "llm_provider" in changes and "embedding_model" not in changes:
        proposed["embedding_model"] = ""
        changes["embedding_model"] = ""
    validate_effective(proposed)

    previous_identity = embedding_identity(
        str(current["llm_provider"]).strip().lower(),
        _effective_embedding_model(current),
        int(current["embedding_dimensions"]),
    )

    if changes:
        serialized = {field: str(value) for field, value in changes.items()}
        updated_at = datetime.now(timezone.utc).isoformat()
        repository = _settings_service._repository()
        try:
            if repository is None:
                with _LOCK:
                    _MEMORY_TENANT_SETTINGS.setdefault(tenant, {}).update(serialized)
            else:
                repository.ensure_schema()
                repository.save_tenant(
                    tenant, serialized, updated_by=actor, updated_at=updated_at,
                )
        except AISettingsError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise AISettingsError("تعذر حفظ إعدادات النموذج الخاصة بالمؤسسة") from exc

    if supplied_key and provider in {"gemini", "openai"}:
        set_tenant_key(tenant, provider, supplied_key)

    new_identity = embedding_identity(
        provider, _effective_embedding_model(proposed), int(proposed["embedding_dimensions"])
    )
    return describe_for_tenant(
        tenant, persisted_identity=previous_identity if new_identity != previous_identity else None
    )


def configure_tenant_gemini(
    tenant_id: str, payload: GeminiAPIKeyUpdate, *, actor: str,
) -> AISettingsView:
    tenant = _clean_tenant(tenant_id)
    supplied = (payload.api_key or "").strip()
    existing = supplied or _effective_key(tenant, "gemini")
    if not existing:
        raise AISettingsError(
            "أدخل مفتاح Gemini API أو اضبط GEMINI_API_KEY/GOOGLE_API_KEY في بيئة التشغيل"
        )
    update_payload = TenantAISettingsUpdate(
        llm_provider="gemini",
        llm_model=payload.llm_model.strip() if payload.llm_model else "gemini-2.5-flash",
        embedding_model=(
            payload.embedding_model.strip() if payload.embedding_model is not None else ""
        ),
        embedding_dimensions=payload.embedding_dimensions,
        api_key=existing,
    )
    return update_for_tenant(tenant, update_payload, actor=actor)


def tenant_runtime_config(tenant_id: str) -> RuntimeAIConfig:
    tenant = _clean_tenant(tenant_id)
    values = _tenant_values(tenant)
    provider = str(values["llm_provider"]).strip().lower()
    return RuntimeAIConfig(
        provider=provider,
        llm_model=str(values["llm_model"]),
        embedding_model=_effective_embedding_model(values),
        embedding_dimensions=int(values["embedding_dimensions"]),
        ollama_base_url=str(values["ollama_base_url"]),
        openai_base_url=str(values["openai_base_url"]),
        rag_score_threshold=float(values["rag_score_threshold"]),
        api_key=_effective_key(tenant, provider),
    )


@contextmanager
def tenant_ai_scope(tenant_id: str) -> Iterator[RuntimeAIConfig | None]:
    """نطاق آمن: إن تعذّر قراءة إعداد المؤسسة يعود المساعد للإعداد العام."""
    try:
        config: RuntimeAIConfig | None = tenant_runtime_config(tenant_id)
    except Exception:  # noqa: BLE001 — fail open to platform settings
        config = None
    with use_ai_config(config):
        yield config


def _check(name: str, ok: bool, detail: str, category: str) -> dict[str, Any]:
    return {"name": name, "ok": ok, "detail": detail, "category": category}


def _classify_error(exc: Exception) -> tuple[str, str]:
    text = f"{type(exc).__name__} {exc}".lower()
    status = getattr(exc, "status_code", None)
    try:
        status = int(status) if status is not None else None
    except (TypeError, ValueError):
        status = None
    if status in {401, 403} or any(
        token in text
        for token in (
            "api key", "api_key", "unauthorized", "authentication", "permission",
            "invalid key", "not valid", "credentials", "401", "403",
        )
    ):
        return "credentials_rejected", "رفض المزوّد بيانات الاعتماد — تحقق من مفتاح API."
    if status in {502, 503, 504} or any(
        token in text
        for token in (
            "timeout", "timed out", "connect", "network", "dns", "unreachable",
            "connection", "refused", "502", "503", "504",
        )
    ):
        return "unreachable", "تعذّر الوصول إلى الخدمة — تحقق من العنوان والشبكة."
    return "failed", "فشل اختبار اتصال النموذج."


def test_tenant_connection(tenant_id: str) -> dict[str, Any]:
    """فحص اتصال بسيط بلا بيانات مؤسسة، مع تمييز نوع النتيجة للمسؤول."""
    from app.core.embeddings import get_embeddings
    from app.llm.provider import get_llm

    tenant = _clean_tenant(tenant_id)
    config = tenant_runtime_config(tenant)
    provider = config.provider
    checks: list[dict[str, Any]] = []
    outcome = "ok"

    with use_ai_config(config):
        if provider == "mock":
            checks.append(
                _check(
                    "mock", True,
                    "مزوّد تجريبي معزول (mock) — فحص محلي بلا اتصال خارجي.",
                    "isolated_mock",
                )
            )
            outcome = "isolated_mock"
        elif provider == "ollama":
            try:
                response = httpx.get(
                    config.ollama_base_url.rstrip("/") + "/api/tags", timeout=5
                )
                ok = response.status_code == 200
                checks.append(
                    _check(
                        "ollama", ok,
                        "اتصال Ollama يعمل." if ok else "تعذّر الوصول إلى خدمة Ollama.",
                        "ok" if ok else "unreachable",
                    )
                )
                if not ok:
                    outcome = "unreachable"
            except Exception:  # noqa: BLE001
                checks.append(
                    _check("ollama", False, "تعذّر الوصول إلى خدمة Ollama.", "unreachable")
                )
                outcome = "unreachable"
        else:
            label = provider.upper()
            if not config.api_key:
                checks.append(
                    _check(
                        f"{provider}_api_key", False,
                        f"مفتاح {label} غير مضبوط في إعدادات المؤسسة.",
                        "missing_key",
                    )
                )
                outcome = "missing_key"
            else:
                try:
                    response = get_llm("supervisor").invoke(
                        "Return only the word OK. Do not include any other text."
                    )
                    text = str(getattr(response, "content", response)).strip()
                    ok = bool(text)
                    detail = (
                        f"اتصال {label} للمحادثة يعمل."
                        if ok
                        else f"أعاد {label} استجابة فارغة."
                    )
                    checks.append(
                        _check(
                            "provider_chat", ok, detail,
                            "ok" if ok else "failed",
                        )
                    )
                    if not ok:
                        outcome = "failed"
                except Exception as exc:  # noqa: BLE001
                    category, detail = _classify_error(exc)
                    checks.append(_check("provider_chat", False, detail, category))
                    outcome = category

        try:
            vectors = get_embeddings(["فحص اتصال التضمين"])
            dimensions_ok = (
                len(vectors) == 1 and len(vectors[0]) == config.embedding_dimensions
            )
            checks.append(
                _check(
                    "embedding", dimensions_ok,
                    f"التضمين يعمل بأبعاد {config.embedding_dimensions}"
                    if dimensions_ok
                    else f"أعاد المزوّد أبعاداً غير متطابقة (المتوقع {config.embedding_dimensions})",
                    "ok" if dimensions_ok else "failed",
                )
            )
            if not dimensions_ok and outcome == "ok":
                outcome = "failed"
        except Exception as exc:  # noqa: BLE001
            category, detail = _classify_error(exc)
            checks.append(
                _check(
                    "embedding", False,
                    f"تعذّر التضمين: {detail}" if category != "credentials_rejected"
                    else "رفض المزوّد بيانات الاعتماد أثناء التضمين — تحقق من مفتاح API.",
                    category,
                )
            )
            if outcome in {"ok", "isolated_mock"}:
                outcome = category

    all_ok = all(check["ok"] for check in checks)
    if outcome in {"ok", "isolated_mock"} and not all_ok:
        outcome = "failed"
    return {
        "provider": provider,
        "embedding_model": config.embedding_model,
        "checks": checks,
        "all_ok": all_ok,
        "outcome": outcome,
        "isolated": provider == "mock",
    }
