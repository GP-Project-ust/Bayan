"""منطق هندسة أوامر الوكلاء: القراءة والتحديث والاستهلاك الفوري في البرومبتات.

النموذج: سجل الوكلاء (registry) هو مصدر التعريفات الافتراضية، وأي توجيه
محفوظ من الواجهة يتجاوزه عند الاستهلاك. الوكلاء يقرؤون التوجيهات الفعالة
عبر effective_instructions مع ذاكرة مؤقتة قصيرة (TTL) كي لا تُضرب القاعدة
مع كل سؤال، ويفشلون مفتوحين إلى الافتراضي عند تعذر القاعدة.

الأمان الدستوري: التوجيهات تُلحق بالبرومبت الأساسي ولا تحل محله — قواعد
القراءة فقط والاستناد للمصادر محصّنة في القالب الأصلي.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone

from app.core.config import get_settings
from app.core.logging import logger
from app.services.agent_instructions.models import (
    AgentInstructionsCatalog,
    AgentInstructionUpdate,
    AgentInstructionView,
)
from app.services.agent_instructions.registry import AGENT_INSTRUCTIONS_REGISTRY
from app.services.agent_instructions.repository import AgentInstructionsRepository
from app.services.ingestion.runtime import is_postgres_platform, normalize_postgres_dsn

# عمر ذاكرة التوجيهات المؤقتة (ثوانٍ) — توازن بين فورية التطبيق وحمل القاعدة
_TTL_SECONDS = 5.0

_cache_lock = threading.Lock()
_cached_instructions: dict[str, tuple[float, str]] = {}


class AgentInstructionsError(ValueError):
    """قيمة مقترحة لا تجتاز التحقق — رسالة آمنة للعرض في الواجهة."""


def _repository() -> AgentInstructionsRepository | None:
    """مخزن PostgreSQL عند توفر قاعدة المنصة، وإلا لا استمرارية (افتراضي فقط)."""
    settings = get_settings()
    if not is_postgres_platform():
        return None
    return AgentInstructionsRepository(normalize_postgres_dsn(settings.database_url))


def _invalidate_cache(agent_key: str | None = None) -> None:
    """إبطال الذاكرة المؤقتة (لعامل واحد أو للجميع) بعد أي تحديث."""
    with _cache_lock:
        if agent_key is None:
            _cached_instructions.clear()
        else:
            _cached_instructions.pop(agent_key, None)


def _load_stored(agent_key: str) -> str:
    """قراءة التوجيه المحفوظ لعامل واحد — سلسلة فارغة عند غيابه أو فشل القاعدة."""
    repository = _repository()
    if repository is None:
        return ""
    try:
        repository.ensure_schema()
        stored = repository.load_all()
    except Exception as exc:  # noqa: BLE001 — فشل مفتوح إلى الافتراضي
        logger.warning("تعذر تحميل توجيهات الوكلاء: %s", type(exc).__name__)
        return ""
    entry = stored.get(agent_key)
    return str(entry["instructions"]).strip() if entry else ""


def effective_instructions(agent_key: str) -> str:
    """التوجيهات الفعالة الآن لعامل واحد — المحفوظة أو الافتراضية.

    ذاكرة TTL قصيرة تمنع ضرب القاعدة مع كل سؤال؛ الفشل يعيد الافتراضي.
    """
    definition = AGENT_INSTRUCTIONS_REGISTRY.get(agent_key)
    if definition is None:
        raise AgentInstructionsError(f"وكيل غير معروف: {agent_key!r}")

    now = time.monotonic()
    with _cache_lock:
        cached = _cached_instructions.get(agent_key)
        if cached and now - cached[0] < _TTL_SECONDS:
            return cached[1]

    stored = _load_stored(agent_key)
    effective = stored or definition.default_instructions

    with _cache_lock:
        _cached_instructions[agent_key] = (now, effective)
    return effective


def reset_instruction_cache() -> None:
    """إبطال كامل الذاكرة المؤقتة — للاختبارات وإدارة التشغيل."""
    _invalidate_cache()


def describe_all() -> AgentInstructionsCatalog:
    """بناء العرض الكامل لتوجيهات كل الوكلاء."""
    repository = _repository()
    can_persist = repository is not None
    stored: dict[str, dict[str, str]] = {}
    if can_persist:
        try:
            repository.ensure_schema()  # type: ignore[union-attr]
            stored = repository.load_all()  # type: ignore[union-attr]
        except Exception as exc:  # noqa: BLE001 — العرض لا ينهار بسبب القاعدة
            logger.warning("تعذر تحميل توجيهات الوكلاء للعرض: %s", type(exc).__name__)
            stored = {}

    views: list[AgentInstructionView] = []
    for definition in AGENT_INSTRUCTIONS_REGISTRY.values():
        entry = stored.get(definition.key)
        instructions = entry["instructions"] if entry else definition.default_instructions
        views.append(
            AgentInstructionView(
                agent_key=definition.key,
                name=definition.name,
                description=definition.description,
                applies_to=definition.applies_to,
                instructions=instructions,
                default_instructions=definition.default_instructions,
                is_default=entry is None,
                can_persist=can_persist,
                updated_at=entry.get("updated_at") if entry else None,
                updated_by=entry.get("updated_by") if entry else None,
            )
        )
    return AgentInstructionsCatalog(agents=views, can_persist=can_persist)


def update(agent_key: str, payload: AgentInstructionUpdate, *, actor: str) -> AgentInstructionView:
    """تحديث آمن لتوجيهات وكيل: تحقق ← حفظ ← إبطال ذاكرة ← عرض محدّث."""
    definition = AGENT_INSTRUCTIONS_REGISTRY.get(agent_key)
    if definition is None:
        raise AgentInstructionsError(f"وكيل غير معروف: {agent_key!r}")

    instructions = payload.instructions.strip()
    if not instructions:
        raise AgentInstructionsError("لا يمكن حفظ توجيهات فارغة — استخدم إعادة التعيين")

    repository = _repository()
    if repository is None:
        # بلا قاعدة: التوجيه يسري على هذه العملية فقط (يُوثَّق في العرض)
        _invalidate_cache(agent_key)
        with _cache_lock:
            _cached_instructions[agent_key] = (time.monotonic(), instructions)
        return AgentInstructionView(
            agent_key=definition.key,
            name=definition.name,
            description=definition.description,
            applies_to=definition.applies_to,
            instructions=instructions,
            default_instructions=definition.default_instructions,
            is_default=False,
            can_persist=False,
        )

    updated_at = datetime.now(timezone.utc).isoformat()
    try:
        repository.ensure_schema()
        repository.save(
            agent_key,
            instructions,
            updated_by=actor,
            updated_at=updated_at,
        )
    except Exception as exc:  # noqa: BLE001 — فشل الحفظ يوقف التحديث
        raise AgentInstructionsError("تعذر حفظ توجيهات الوكيل في قاعدة المنصة") from exc

    _invalidate_cache(agent_key)
    return AgentInstructionView(
        agent_key=definition.key,
        name=definition.name,
        description=definition.description,
        applies_to=definition.applies_to,
        instructions=instructions,
        default_instructions=definition.default_instructions,
        is_default=False,
        can_persist=True,
        updated_at=updated_at,
        updated_by=actor,
    )


def reset(agent_key: str, *, actor: str) -> AgentInstructionView:
    """إعادة توجيهات وكيل إلى الافتراضية."""
    definition = AGENT_INSTRUCTIONS_REGISTRY.get(agent_key)
    if definition is None:
        raise AgentInstructionsError(f"وكيل غير معروف: {agent_key!r}")

    repository = _repository()
    if repository is not None:
        try:
            repository.ensure_schema()
            repository.delete(agent_key)
        except Exception as exc:  # noqa: BLE001
            raise AgentInstructionsError("تعذر حذف توجيهات الوكيل من قاعدة المنصة") from exc

    _invalidate_cache(agent_key)
    return AgentInstructionView(
        agent_key=definition.key,
        name=definition.name,
        description=definition.description,
        applies_to=definition.applies_to,
        instructions=definition.default_instructions,
        default_instructions=definition.default_instructions,
        is_default=True,
        can_persist=repository is not None,
    )
