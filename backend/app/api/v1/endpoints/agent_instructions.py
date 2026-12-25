"""بوابة هندسة أوامر الوكلاء — عرض وتحديث وإعادة تعيين توجيهات البرومبتات.

العقد:
  GET   /ai/agent-instructions                — عرض التوجيهات الفعالة — متاح لكل زائر
  PUT   /ai/agent-instructions/{agent_key}    — تحديث توجيهات وكيل — مدير المنصة فقط
  POST  /ai/agent-instructions/{agent_key}/reset — إعادة للافتراضي — مدير المنصة فقط

التوجيهات تُلحق بالبرومبت الأساسي ولا تلغيه — قواعد الأمان الدستورية
(القراءة فقط، الاستناد للمصادر) محصّنة في القوالب الأصلية.
"""

from fastapi import APIRouter, HTTPException, Request

from app.api.v1.endpoints.auth import _require_principal
from app.services.agent_instructions import service
from app.services.agent_instructions.models import (
    AgentInstructionUpdate,
    AgentInstructionView,
)
from app.services.agent_instructions.registry import AGENT_INSTRUCTIONS_REGISTRY

router = APIRouter(
    prefix="/ai/agent-instructions",
    tags=["هندسة أوامر الوكلاء"],
)

_ALLOWED_INSTRUCTION_ROLES = frozenset({"platform_admin", "admin", "owner"})


def _require_platform_admin(request: Request):
    principal = _require_principal(request)
    if not (set(principal.roles) & _ALLOWED_INSTRUCTION_ROLES):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "forbidden",
                "message": "هندسة أوامر الوكلاء تتطلب دور مدير المنصة.",
            },
        )
    return principal


def _require_known_agent(agent_key: str) -> None:
    if agent_key not in AGENT_INSTRUCTIONS_REGISTRY:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "unknown_agent",
                "message": f"وكيل غير معروف: {agent_key}",
            },
        )


@router.get("")
def get_agent_instructions() -> service.AgentInstructionsCatalog:
    """عرض كامل لتوجيهات كل الوكلاء — الفعالة والافتراضية معاً."""
    return service.describe_all()


@router.put("/{agent_key}")
def update_agent_instructions(
    agent_key: str,
    payload: AgentInstructionUpdate,
    request: Request,
) -> AgentInstructionView:
    """تحديث توجيهات وكيل واحد — تُحفظ وتسري فوراً في البرومبتات."""
    _require_known_agent(agent_key)
    principal = _require_platform_admin(request)
    try:
        return service.update(agent_key, payload, actor=principal.audit_actor)
    except service.AgentInstructionsError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_instructions", "message": str(exc)},
        ) from exc


@router.post("/{agent_key}/reset")
def reset_agent_instructions(agent_key: str, request: Request) -> AgentInstructionView:
    """إعادة توجيهات وكيل واحد إلى الافتراضية المدروسة."""
    _require_known_agent(agent_key)
    principal = _require_platform_admin(request)
    try:
        return service.reset(agent_key, actor=principal.audit_actor)
    except service.AgentInstructionsError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_instructions", "message": str(exc)},
        ) from exc
