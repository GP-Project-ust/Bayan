"""بوابة إعدادات الذكاء الموحّد — عرض وتحديث وفحص المزوّد (ADR-008).

العقد:
  GET  /ai/settings       — عرض الإعدادات الفعلية (لا أسرار) — متاح لكل زائر
  PUT  /ai/settings       — تحديث المزوّد/النماذج/الأبعاد — دور مدير المنصة فقط
  POST /ai/settings/test  — فحص حي لاتصال المزوّد والتضمين — دور مدير المنصة فقط

مفتاح Gemini يمكن أن يأتي من GEMINI_API_KEY/GOOGLE_API_KEY في البيئة، أو
يُرسل عبر مسار Gemini المخصص من لوحة الإدارة ليبقى في ذاكرة العملية فقط.
لا يُكتب المفتاح في قاعدة البيانات ولا يُعاد في أي استجابة.
"""

from fastapi import APIRouter, HTTPException, Request

from app.api.v1.endpoints.auth import _require_principal
from app.services.ai_settings import service, tenant_service
from app.services.ai_settings.models import (
    AISettingsUpdate,
    AISettingsView,
    GeminiAPIKeyUpdate,
    TenantAISettingsUpdate,
)
from app.services.auth.authorization import AuthorizationEngine
from app.services.auth.roles import PERMISSION_SETTINGS_MANAGE

router = APIRouter(
    prefix="/ai/settings",
    tags=["إعدادات الذكاء"],
)

_PLATFORM_ADMIN_ROLE = "platform_admin"


def _require_platform_admin(request: Request):
    principal = _require_principal(request)
    if _PLATFORM_ADMIN_ROLE not in principal.roles:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "forbidden",
                "message": "إدارة مزوّد الذكاء تتطلب دور مدير المنصة.",
            },
        )
    return principal


@router.get("")
def get_ai_settings(request: Request) -> AISettingsView:
    """عرض الإعدادات الفعلية للمزوّد الموحّد — يتطلب مصادقة ولا يكشف أي أسرار."""
    _require_principal(request)
    return service.describe()


@router.put("")
def update_ai_settings(
    payload: AISettingsUpdate,
    request: Request,
) -> AISettingsView:
    """تحديث إعدادات المزوّد — يُحفظ في bayan_ai_settings ويُطبَّق فوراً."""
    principal = _require_platform_admin(request)
    try:
        return service.update(payload, actor=principal.audit_actor)
    except service.AISettingsError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_settings", "message": str(exc)},
        ) from exc


@router.put("/gemini")
def configure_gemini(
    payload: GeminiAPIKeyUpdate,
    request: Request,
) -> AISettingsView:
    """تفعيل Gemini من الواجهة؛ المفتاح يُحفظ في ذاكرة العملية فقط."""
    principal = _require_platform_admin(request)
    try:
        return service.configure_gemini(payload, actor=principal.audit_actor)
    except service.AISettingsError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_gemini_settings", "message": str(exc)},
        ) from exc


def _require_org_settings_admin(request: Request):
    """إدارة اتصال النموذج للمؤسسة: مالك/مسؤول المؤسسة المخوّل فقط."""
    principal = _require_principal(request)
    if "platform_admin" not in principal.roles:
        try:
            AuthorizationEngine().require(
                principal, principal.tenant_id, PERMISSION_SETTINGS_MANAGE,
            )
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "permission_denied",
                    "message": "إدارة إعدادات النموذج تتطلب دور مسؤول المؤسسة المخوّل.",
                },
            ) from exc
    return principal


@router.get("/organization", response_model=AISettingsView)
def get_organization_ai_settings(request: Request) -> AISettingsView:
    """إعدادات النموذج المحفوظة لهذه المؤسسة فقط دون أي مفاتيح."""
    principal = _require_org_settings_admin(request)
    try:
        return tenant_service.describe_for_tenant(principal.tenant_id)
    except tenant_service.AISettingsError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_settings", "message": str(exc)},
        ) from exc


@router.put("/organization", response_model=AISettingsView)
def update_organization_ai_settings(
    payload: TenantAISettingsUpdate,
    request: Request,
) -> AISettingsView:
    """تحديث مزوّد/نموذج/عنوان المؤسسة ومفتاحها الاختياري دون كشف المفتاح."""
    principal = _require_org_settings_admin(request)
    try:
        return tenant_service.update_for_tenant(
            principal.tenant_id, payload, actor=principal.audit_actor,
        )
    except tenant_service.AISettingsError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_settings", "message": str(exc)},
        ) from exc


@router.put("/organization/gemini", response_model=AISettingsView)
def configure_organization_gemini(
    payload: GeminiAPIKeyUpdate,
    request: Request,
) -> AISettingsView:
    """تفعيل Gemini لهذه المؤسسة؛ المفتاح يبقى في ذاكرة الخدمة فقط."""
    principal = _require_org_settings_admin(request)
    try:
        return tenant_service.configure_tenant_gemini(
            principal.tenant_id, payload, actor=principal.audit_actor,
        )
    except tenant_service.AISettingsError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_gemini_settings", "message": str(exc)},
        ) from exc


@router.post("/organization/test")
def test_organization_ai_settings(request: Request) -> dict:
    """فحص اتصال بسيط بلا بيانات مؤسسة مع تمييز سبب الفشل."""
    principal = _require_org_settings_admin(request)
    try:
        return tenant_service.test_tenant_connection(principal.tenant_id)
    except tenant_service.AISettingsError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_settings", "message": str(exc)},
        ) from exc


@router.post("/test")
def test_ai_settings(request: Request) -> dict:
    """فحص حي: جاهزية المزوّد (دردشة + تضمين) بنتيجة مفصلة لكل فحص."""
    _require_platform_admin(request)
    return service.test_connection()
