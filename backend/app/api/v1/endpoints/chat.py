"""نقطة نهاية المحادثة — البوابة الرئيسية للمستخدم إلى وكلاء بيان.

تحمي البوابة (توصية الفصل الثامن — ADR-009):
  - فشل مغلق: لا هوية موثقة = 401 — المحادثة لم تعد مكشوفة
  - حد معدل لكل مستخدم (نافذة منزلقة دقيقة): تجاوز الحد = 429
  - نطاق المستأجر من الهوية نفسها (لا من متغير بيئة)
  - فتحة الأدوار: مشاهد الكتالوج المسموحة لصاحب الجلسة حصراً
  - سجل خادمي: كل سؤال وإجابة يُحفظان باسم (المستأجر + المستخدم) —
    بأفضل جهد: فشل الحفظ لا يفقد المستخدم إجابته (تحذير في السجل فقط)

تستقبل السؤال العربي، تمرّره عبر مخطط LangGraph (Supervisor يوجّه للوكلاء)،
وتعيد الإجابة مع أثر التنفيذ (أي وكيل شارك وبأي ترتيب) والجدول والمصادر إن وُجدت.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Request

from app.agents.graph import bayan_graph
from app.core.config import get_settings
from app.core.logging import logger
from app.schemas.chat import (
    AnalysisPayload,
    ChartPayload,
    ChatRequest,
    ChatResponse,
    CitationItem,
    ReportArtifact,
    ReportDocument,
    TablePayload,
)
from app.services.ai_settings.tenant_service import tenant_ai_scope
from app.services.auth.roles import resolve_allowed_views
from app.services.auth.security.agent_access import AgentAccess, safe_history
from app.services.auth.security.masking import redact_text
from app.services.chat_history.service import (
    ChatHistoryError,
    get_chat_history_service,
)
from app.services.onboarding.governance.identity import AuthorizationError
from app.services.ratelimit import RateLimitExceeded, get_rate_limiter
from app.services.scenes import resolve_scene_for_principal

router = APIRouter()


def _principal_or_401(http_request: Request):
    """الهوية من middleware الحقن — بلا هوية صالحة لا محادثة (فشل مغلق)."""
    principal = getattr(http_request.state, "principal", None)
    if principal is None:
        raise HTTPException(
            status_code=401,
            detail={"code": "identity_required", "message": "المصادقة مطلوبة."},
        )
    return principal


def _require_chat_permission(principal) -> None:
    """رفض حسابات الخدمة والأدوار التي لا تملك صلاحية استخدام المحادثة."""
    if "chat.use" not in getattr(principal, "permissions", frozenset()):
        raise HTTPException(
            status_code=403,
            detail={"code": "permission_denied", "message": "لا تملك صلاحية استخدام المحادثة."},
        )


def _resolve_tenant_id(http_request: Request) -> str:
    """مستأجر الجلسة من الهوية؛ وعند غيابها مستأجر الكتالوج العام (التوافق فقط)."""
    principal = getattr(http_request.state, "principal", None)
    tenant_id = getattr(principal, "tenant_id", "") if principal is not None else ""
    return tenant_id or get_settings().catalog_tenant_id


def _enforce_chat_rate_limit(http_request: Request) -> None:
    """حد معدل المحادثة لكل مستخدم — 429 مع مهلة إعادة المحاولة."""
    principal = getattr(http_request.state, "principal", None)
    user_id = getattr(principal, "user_id", "") if principal is not None else ""
    if not user_id:
        return  # بلا هوية يرفض الفحص المغلق قبل الوصول هنا
    settings = get_settings()
    try:
        get_rate_limiter().check(
            f"chat:{user_id}",
            limit=settings.chat_rate_limit_per_minute,
            window_secs=60,
        )
    except RateLimitExceeded as exc:
        raise HTTPException(
            status_code=429,
            detail={
                "code": "rate_limited",
                "message": f"كثيرة جداً — أعد المحاولة بعد {exc.retry_after} ثانية.",
            },
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc


def _resolve_request_scene(principal, scene_id: str | None) -> dict | None:
    """تحقق من المشهد الصريح؛ عند غيابه تختار البوابة بين المسموح للمستخدم."""
    if scene_id is None:
        return None
    try:
        return resolve_scene_for_principal(principal, scene_id)
    except AuthorizationError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


def _persist_history(
    *, tenant_id: str, user_id: str, conversation_id: str,
    question: str, answer: str, agent_route: str, sql_query: str, scene_id: str,
) -> None:
    """حفظ دورة سؤال/جواب في السجل الخادمي — بأفضل جهد لا يفقد الإجابة."""
    try:
        service = get_chat_history_service()
        service.create_conversation(
            tenant_id=tenant_id, user_id=user_id,
            title=question, conversation_id=conversation_id,
            scene_id=scene_id,
        )
        service.append_message(
            tenant_id=tenant_id, user_id=user_id, conversation_id=conversation_id,
            role="user", content=question,
        )
        if str(answer or "").strip():
            service.append_message(
                tenant_id=tenant_id, user_id=user_id, conversation_id=conversation_id,
                role="assistant", content=answer,
                agent_route=agent_route, sql_query=sql_query,
            )
    except ChatHistoryError as exc:
        logger.warning("تعذر حفظ سجل المحادثة [%s]: %s", conversation_id[:8], exc.message)
    except Exception as exc:  # noqa: BLE001 — السجل لا يعطل الإجابة أبداً
        logger.warning("فشل غير متوقع في سجل المحادثة (%s)", type(exc).__name__)


def _normalize_citations(raw: list | None) -> list[CitationItem]:
    if not raw:
        return []
    return [
        item if isinstance(item, CitationItem) else CitationItem.model_validate(item)
        for item in raw
    ]


def _normalize_analysis(raw: dict | AnalysisPayload | None) -> AnalysisPayload | None:
    if not raw:
        return None
    return raw if isinstance(raw, AnalysisPayload) else AnalysisPayload.model_validate(raw)


def _normalize_report_document(
    raw: dict | ReportDocument | None,
) -> ReportDocument | None:
    if not raw:
        return None
    return raw if isinstance(raw, ReportDocument) else ReportDocument.model_validate(raw)


def _normalize_chart(raw: dict | ChartPayload | None) -> ChartPayload | None:
    if not raw:
        return None
    return raw if isinstance(raw, ChartPayload) else ChartPayload.model_validate(raw)


def _normalize_report(raw: dict | ReportArtifact | None) -> ReportArtifact | None:
    if not raw:
        return None
    return raw if isinstance(raw, ReportArtifact) else ReportArtifact.model_validate(raw)


@router.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest, http_request: Request) -> ChatResponse:
    """معالجة سؤال عربي عبر سلسلة الوكلاء وإرجاع الإجابة (هوية مطلوبة)."""
    principal = _principal_or_401(http_request)
    _require_chat_permission(principal)
    _enforce_chat_rate_limit(http_request)
    conversation_id = request.conversation_id or str(uuid.uuid4())
    tenant_id = _resolve_tenant_id(http_request)
    allowed_views = resolve_allowed_views(principal.roles, principal.allowed_views)
    scene = _resolve_request_scene(principal, request.scene_id)
    access = AgentAccess.from_request(
        http_request, principal, scene_id=scene["id"] if scene else None,
    )
    question = redact_text(request.question)

    with tenant_ai_scope(tenant_id):
        state = access.invoke(
            bayan_graph,
            {
                "question": question,
                "conversation_id": conversation_id,
                "history": safe_history(request.history),
                "tenant_id": tenant_id,
                "allowed_views": allowed_views,
                "scene_id": scene["id"] if scene else None,
                "scene_name": scene["name_ar"] if scene else None,
                "scene_tables": scene["table_names"] if scene else [],
                "agent_trace": [],
                "citations": [],
            }
        )

    results = state.get("query_results") or []
    table = (
        TablePayload.from_results(results, truncated=bool(state.get("rows_truncated")))
        if results
        else None
    )
    citations = _normalize_citations(state.get("citations"))
    analysis = _normalize_analysis(state.get("analysis"))
    chart = _normalize_chart(state.get("chart"))
    report = _normalize_report(state.get("report"))
    reports = [ _normalize_report(item) for item in (state.get("reports") or []) ]
    report_document = _normalize_report_document(state.get("report_document"))
    answer = redact_text(state.get("answer") or "")
    route = state.get("route", "")

    _persist_history(
        tenant_id=tenant_id, user_id=principal.user_id,
        conversation_id=conversation_id, question=question,
        answer=answer, agent_route=route, sql_query=state.get("sql_query", ""),
        scene_id=scene["id"] if scene else None,
    )

    return ChatResponse(
        conversation_id=conversation_id,
        question=question,
        answer=answer,
        route=route,
        agent_trace=state.get("agent_trace", []),
        table=table,
        citations=citations,
        analysis=analysis,
        chart=chart,
        report=report,
        reports=[item for item in reports if item is not None],
        report_document=report_document,
        report_error=state.get("report_error"),
        scene_id=scene["id"] if scene else None,
        scene_name=scene["name_ar"] if scene else None,
        scene_tables=scene["table_names"] if scene else [],
    )
