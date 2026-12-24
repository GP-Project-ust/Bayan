"""نقطة دخول بيان — تطبيق FastAPI الرئيسي."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.endpoints.auth import _get_auth_service
from app.api.v1.endpoints.dev_indexer import router as indexer_router
from app.api.v1.endpoints.onboarding import router as onboarding_router
from app.api.v1.endpoints.playground import router as dev_router
from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.logging import logger, setup_logging


@asynccontextmanager
async def lifespan(app: FastAPI):
    """دورة حياة التطبيق — تجهيز إعدادات الذكاء الموحّد ثم بدء الخدمة."""
    setup_logging()
    settings = get_settings()
    logger.info("تشغيل %s إصدار %s", settings.app_name, settings.version)
    # إعدادات الذكاء المحفوظة (ADR-008): تُطبَّق عند الإقلاع فوق إعدادات
    # البيئة؛ فشل القاعدة لا يعطل التطبيق (فشل مفتوح إلى .env).
    from app.services.ai_settings import service as ai_settings_service

    ai_settings_service.bootstrap_runtime_settings()
    yield
    logger.info("إيقاف بيان")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=settings.version,
        description="المساعد المؤسسي الذكي — واجهة برمجية لوكلاء LangGraph",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        # ترويسات مخصصة تقرؤها الواجهة من جافاسكربت؛ بلا كشفها يحجبها المتصفح
        # في بنية الأصول المنفصلة (web/API) فتسقط الواجهة لقيمة occurred_at
        # المتحركة وينكسر عقد اللقطة الثابتة لسجل التدقيق.
        expose_headers=["X-Audit-As-Of", "Cache-Control", "X-Content-Type-Options"],
    )

    @app.middleware("http")
    async def inject_authenticated_principal(request: Request, call_next):
        """حقن هوية Principal الحقيقية من توكن الجلسة — عقد governance حرفياً.

        الفشل المغلق محفوظ: بلا ترويسة أو بجلسة غير صالحة لا يُضبط أي
        principal، فترفض مسارات التهيئة 401 تماماً كما صُممت (ADR الحوكمة).
        الاستعلام يجري فقط عند وجود ترويسة Authorization — مسارات الدردشة
        المفتوحة لا تدفع أي كلفة.
        """
        header = (request.headers.get("authorization") or "").strip()
        if header.lower().startswith("bearer "):
            token = header[7:].strip()
            try:
                principal = _get_auth_service(request).validate_token(token)
            except Exception:  # noqa: BLE001 — فشل الخدمة لا يعطل الطلب
                principal = None
            if principal is not None:
                request.state.principal = principal
        return await call_next(request)

    app.include_router(api_router, prefix=settings.api_prefix)
    app.include_router(onboarding_router, prefix=settings.api_prefix)

    # أدوات التطوير — تُقدَّم خارج بادئة الـ API وتعطَّل في الإنتاج
    app.include_router(dev_router)
    app.include_router(indexer_router)
    return app


app = create_app()
