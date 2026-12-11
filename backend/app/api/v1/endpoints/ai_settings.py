"""بوابة إعدادات الذكاء الموحّد — عرض وتحديث وفحص المزوّد (ADR-008).

العقد:
  GET  /ai/settings       — عرض الإعدادات الفعلية (لا أسرار) — متاح لكل زائر
  PUT  /ai/settings       — تحديث المزوّد/النماذج/الأبعاد — دور مدير المنصة فقط
  POST /ai/settings/test  — فحص حي لاتصال المزوّد والتضمين — دور مدير المنصة فقط

المفاتيح السحابية (OPENAI_API_KEY / GEMINI_API_KEY) تبقى في بيئة التشغيل
حصراً ولا تُقرأ ولا تُكتب عبر هذه البوابة.
"""

from fastapi import APIRouter, HTTPException, Request

from app.api.v1.endpoints.auth import _require_principal
from app.services.ai_settings import service
from app.services.ai_settings.models import AISettingsUpdate, AISettingsView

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
def get_ai_settings() -> AISettingsView:
    """عرض الإعدادات الفعلية للمزوّد الموحّد — بلا أي أسرار."""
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


@router.post("/test")
def test_ai_settings(request: Request) -> dict:
    """فحص حي: جاهزية المزوّد (دردشة + تضمين) بنتيجة مفصلة لكل فحص."""
    _require_platform_admin(request)
    return service.test_connection()
