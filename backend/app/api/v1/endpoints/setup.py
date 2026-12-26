"""نقاط نهاية التهيئة الأولية للنسخة المؤسسية الواحدة (/api/v1/setup)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.api.v1.endpoints.auth import _get_auth_service, _require_principal
from app.services.ai_settings.models import TenantAISettingsUpdate
from app.services.ai_settings.service import AISettingsError
from app.services.ai_settings.tenant_service import (
    test_tenant_connection,
    update_for_tenant,
)
from app.services.auth import AuthenticationError
from app.services.setup import (
    SetupDatabaseRequest,
    SetupDatabaseTestResult,
    SetupDatabaseView,
    SetupError,
    SetupInstitutionRequest,
    SetupInstitutionResponse,
    SetupOwnerRequest,
    SetupService,
    SetupStatusView,
    create_setup_service,
)

router = APIRouter(prefix="/setup", tags=["التهيئة الأولية"])


def _get_setup_service(request: Request) -> SetupService:
    service = getattr(request.app.state, "setup_service", None)
    if not isinstance(service, SetupService):
        service = create_setup_service()
        request.app.state.setup_service = service
    return service


@router.get("/status", response_model=SetupStatusView)
def setup_status(request: Request) -> SetupStatusView:
    """الحالة العامة لتهيئة النسخة — لا تكشف أي أسرار أو بيانات حساسة."""
    auth_service = _get_auth_service(request)
    return _get_setup_service(request).get_status(auth_service)


@router.post("/owner", status_code=201)
def setup_owner(payload: SetupOwnerRequest, request: Request) -> dict:
    """إنشاء أول حساب مالك (IT Admin) لنسخة جديدة — يُقفل نهائياً فور وجود أول مستخدم."""
    auth_service = _get_auth_service(request)
    setup_service = _get_setup_service(request)
    try:
        return setup_service.bootstrap_owner(auth_service, payload)
    except SetupError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "setup_locked", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_input", "message": str(exc)},
        ) from exc


@router.put("/institution", response_model=SetupInstitutionResponse)
def setup_institution(
    payload: SetupInstitutionRequest, request: Request
) -> SetupInstitutionResponse:
    """حفظ هوية المؤسسة وتوليد مسودة أولية لتوجيهات الوكلاء."""
    principal = _require_principal(request)
    try:
        return _get_setup_service(request).update_institution(principal, payload)
    except SetupError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.put("/ai")
def setup_ai(payload: TenantAISettingsUpdate, request: Request) -> dict:
    """ضبط مزود الذكاء الاصطناعي أثناء التهيئة (أو لاحقاً من الإعدادات)."""
    principal = _require_principal(request)
    setup_service = _get_setup_service(request)
    try:
        setup_service.get_database_view(principal)  # تحقق صلاحية المالك/المسؤول قبل التعديل
        settings_view = update_for_tenant(
            principal.tenant_id, payload, actor=principal.user_id
        )
        status_after = setup_service.mark_ai_configured(principal, True)
        return {"ai": settings_view.model_dump(), "setup": status_after.model_dump()}
    except SetupError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except AISettingsError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "ai_settings_invalid", "message": str(exc)},
        ) from exc


@router.post("/ai/test")
def setup_ai_test(request: Request) -> dict:
    """اختبار اتصال مزود الذكاء الاصطناعي أثناء التهيئة."""
    principal = _require_principal(request)
    # التأكد من صلاحية المالك/المسؤول
    try:
        _get_setup_service(request).get_database_view(principal)
    except SetupError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    result = test_tenant_connection(principal.tenant_id)
    return result.model_dump() if hasattr(result, "model_dump") else dict(result)


@router.get("/database", response_model=SetupDatabaseView)
def get_setup_database(request: Request) -> SetupDatabaseView:
    """عرض آمن لإعدادات قاعدة بيانات المؤسسة دون كشف كلمة المرور."""
    principal = _require_principal(request)
    try:
        return _get_setup_service(request).get_database_view(principal)
    except SetupError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.put("/database", response_model=SetupDatabaseView)
def save_setup_database(
    payload: SetupDatabaseRequest, request: Request
) -> SetupDatabaseView:
    """حفظ بيانات اتصال القراءة فقط لقاعدة المؤسسة مع تشفير كلمة المرور بـ AEAD."""
    principal = _require_principal(request)
    try:
        view = _get_setup_service(request).save_database_config(principal, payload)
        _trigger_background_smart_index(request, principal)
        return view
    except SetupError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.post("/database/test", response_model=SetupDatabaseTestResult)
def test_setup_database(
    request: Request, payload: SetupDatabaseRequest | None = None
) -> SetupDatabaseTestResult:
    """اختبار الاتصال بقاعدة بيانات المؤسسة للقراءة فقط واكتشاف العروض والجداول."""
    principal = _require_principal(request)
    try:
        return _get_setup_service(request).test_database_connection(principal, payload)
    except SetupError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.post("/complete", response_model=SetupStatusView)
def complete_setup(request: Request) -> SetupStatusView:
    """إنهاء معالج التهيئة الأولية وإغلاقه للانتقال للوضع التشغيلي اليومي."""
    principal = _require_principal(request)
    try:
        return _get_setup_service(request).complete_setup(principal)
    except SetupError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


def _trigger_background_smart_index(request: Request, principal: object) -> None:
    """تشغيل الفهرسة الخلفية ببطاقات الجداول تلقائياً بعد حفظ القاعدة."""
    import os

    if os.getenv("PYTEST_CURRENT_TEST"):
        return
    try:
        from app.api.v1.endpoints.onboarding import (
            SmartIndexReq,
            _get_workflow_runtime,
            start_smart_index_job,
        )

        service, _, _ = _get_workflow_runtime(request)
        tenant_id = getattr(principal, "tenant_id", None) or "default"
        orgs = service.list_organizations(include_archived=False)
        match = next(
            (o for o in orgs if o.get("tenant_id") == tenant_id or o.get("id") == tenant_id),
            None,
        )
        if match and match.get("id"):
            start_smart_index_job(
                request=request,
                organization_id=str(match["id"]),
                req=SmartIndexReq(),
                x_bayan_tenant_id=str(match["id"]),
            )
    except Exception:  # noqa: BLE001
        return
