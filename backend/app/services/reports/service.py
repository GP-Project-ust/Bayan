"""خدمة إنشاء وحفظ واسترجاع التقارير الرسمية الآمنة (Fail-Closed).

المسؤوليات بالتسلسل:
  1. التحقق من هوية ``Principal`` الموثقة وصلاحية ``conversations.export`` ونطاق المستأجر.
  2. بناء السياق المصادق عبر ``build_report_context``.
  3. توليد معرف خادمي ``UUID`` وختم الوقت ومدة الصلاحية.
  4. بناء مستند Word عبر ``build_official_docx`` والتحقق منه عبر ``validate_official_docx``.
  5. فحص حد الحجم الأقصى قبل أي حفظ.
  6. الحفظ الذري في ``ReportRepository`` (لا يُرجع ``ReportArtifact`` أبداً عند فشل الحفظ).
  7. عند التنزيل: إعادة فحص الجلسة والصلاحية والملكية ونطاق المشاهد وانتهاء الصلاحية.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath
from typing import Any, Callable

from app.core.config import get_settings
from app.core.logging import logger
from app.schemas.chat import ReportArtifact
from app.services.auth.roles import PERMISSION_CONVERSATIONS_EXPORT, resolve_allowed_views
from app.services.onboarding.governance.identity import Principal
from app.services.reports.branding import ReportBranding, get_default_branding
from app.services.reports.branding_store import load_custom_tenant_branding
from app.services.reports.context_builder import build_report_context
from app.services.reports.docx_builder import build_official_docx
from app.services.reports.repository import (
    DEFAULT_MAX_REPORT_BYTES,
    DEFAULT_REPORT_TTL_SECONDS,
    DOCX_MIME_TYPE,
    InMemoryReportRepository,
    PostgresReportRepository,
    ReportRepository,
    StoredReport,
    StoredReportMetadata,
)
from app.services.reports.validator import validate_official_docx

_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
_UNSAFE_FILENAME_CHARS_RE = re.compile(r"[^A-Za-z0-9._-]+")


class ReportServiceError(RuntimeError):
    """خطأ منضبط من خدمة التقارير لا يسرب تفاصيل داخلية أو بيانات مؤسسية."""

    def __init__(self, code: str, message: str, *, status_code: int = 500):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class ReportAuthorizationError(ReportServiceError):
    """رفض مصادقة أو صلاحية (401 أو 403)."""


class ReportSizeLimitError(ReportServiceError):
    """تجاوز الحد الأقصى لحجم التقرير (413)."""

    def __init__(self, message: str):
        super().__init__("report_too_large", message, status_code=413)


class ReportNotFoundError(ReportServiceError):
    """التقرير غير موجود أو منتهي الصلاحية أو خارج نطاق الوصول (404)."""

    def __init__(self, message: str = "التقرير غير موجود أو غير متاح."):
        super().__init__("report_not_found", message, status_code=404)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _default_uuid() -> str:
    return str(uuid.uuid4())


def is_valid_report_id(report_id: str) -> bool:
    """التحقق الصارم من أن المعرف UUID قياسي خالٍ من أي مسار أو محارف تحكم."""
    if not isinstance(report_id, str):
        return False
    return bool(_UUID_RE.fullmatch(report_id.strip().lower()))


def sanitize_download_filename(filename: str, *, fallback_id: str = "report") -> str:
    """تطهير اسم الملف لمنع Path Traversal وحقن الترويسات (CR/LF)."""
    raw = str(filename or "").replace("\\", "/")
    base = PurePosixPath(raw).name
    cleaned = _UNSAFE_FILENAME_CHARS_RE.sub("_", base).strip("._-")
    if not cleaned or cleaned in {".", ".."}:
        short = re.sub(r"[^A-Za-z0-9-]", "", fallback_id)[:8] or "official"
        cleaned = f"report-{short}"
    if not cleaned.lower().endswith(".docx"):
        cleaned = f"{cleaned}.docx"
    return cleaned[:96]


def _require_export_principal(principal: Principal | None) -> Principal:
    """تطبيق الفشل المغلق على هوية Principal وصلاحية التصدير الحالية."""
    if (
        principal is None
        or not getattr(principal, "user_id", "")
        or not getattr(principal, "tenant_id", "")
        or not getattr(principal, "session_id", "")
        or not getattr(principal, "membership_id", "")
    ):
        raise ReportAuthorizationError(
            "identity_required",
            "المصادقة مطلوبة.",
            status_code=401,
        )
    if PERMISSION_CONVERSATIONS_EXPORT not in principal.permissions:
        raise ReportAuthorizationError(
            "permission_denied",
            "صلاحية تصدير التقارير مطلوبة.",
            status_code=403,
        )
    return principal


def _effective_scope(
    principal: Principal,
    requested_views: Any,
) -> tuple[str, ...] | None:
    """تحديد نطاق المشاهد المسموح دون توسيع صلاحيات Principal أبداً."""
    principal_views = resolve_allowed_views(principal.roles, principal.allowed_views)
    if principal_views is None:
        if isinstance(requested_views, (list, tuple)):
            cleaned = tuple(str(v).strip() for v in requested_views if str(v).strip())
            return cleaned or None
        return None

    allowed_set = set(principal_views)
    if isinstance(requested_views, (list, tuple)):
        narrowed = tuple(
            str(v).strip()
            for v in requested_views
            if str(v).strip() and str(v).strip() in allowed_set
        )
        return narrowed or tuple(principal_views)
    return tuple(principal_views)


class ReportService:
    """الخدمة الموحدة لإنشاء وحفظ واسترجاع التقارير الرسمية الآمنة."""

    def __init__(
        self,
        *,
        repository: ReportRepository,
        branding: ReportBranding | None = None,
        max_bytes: int = DEFAULT_MAX_REPORT_BYTES,
        ttl_seconds: int = DEFAULT_REPORT_TTL_SECONDS,
        clock: Callable[[], datetime] | None = None,
        id_generator: Callable[[], str] | None = None,
    ):
        if max_bytes <= 0:
            raise ValueError("max_bytes يجب أن يكون موجباً.")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds يجب أن يكون موجباً.")
        self._repository = repository
        self._branding = branding or get_default_branding()
        self._max_bytes = int(max_bytes)
        self._ttl_seconds = int(ttl_seconds)
        self._clock = clock or _utcnow
        self._id_generator = id_generator or _default_uuid

    @property
    def max_bytes(self) -> int:
        return self._max_bytes

    @property
    def ttl_seconds(self) -> int:
        return self._ttl_seconds

    def create_and_store_report(
        self,
        state: Mapping[str, Any],
        *,
        principal: Principal | None,
        branding: ReportBranding | None = None,
    ) -> ReportArtifact:
        """بناء التقرير والتحقق منه وحفظه ذرياً مع ملكية Principal الموثقة."""
        verified_principal = _require_export_principal(principal)

        if not isinstance(state, Mapping):
            raise ReportServiceError(
                "invalid_state", "حالة التقرير غير صالحة.", status_code=400
            )

        state_tenant = str(state.get("tenant_id") or "").strip()
        if state_tenant and state_tenant != verified_principal.tenant_id:
            raise ReportAuthorizationError(
                "tenant_mismatch",
                "نطاق المؤسسة في الطلب لا يطابق الجلسة الموثقة.",
                status_code=403,
            )

        authoritative_scope = _effective_scope(
            verified_principal, state.get("allowed_views")
        )
        scoped_state = dict(state)
        scoped_state["tenant_id"] = verified_principal.tenant_id
        if authoritative_scope is not None:
            scoped_state["allowed_views"] = list(authoritative_scope)

        context = build_report_context(scoped_state)

        raw_id = str(self._id_generator()).strip().lower()
        if not is_valid_report_id(raw_id):
            raise ReportServiceError(
                "invalid_generated_id",
                "تعذر توليد معرّف صالح للتقرير.",
                status_code=500,
            )

        issued_at = self._clock()
        if issued_at.tzinfo is None:
            issued_at = issued_at.replace(tzinfo=timezone.utc)
        expires_at = issued_at + timedelta(seconds=self._ttl_seconds)

        active_branding = (
            branding
            or load_custom_tenant_branding(verified_principal.tenant_id)
            or self._branding
        )
        content = build_official_docx(context, active_branding, raw_id, issued_at)

        if len(content) > self._max_bytes:
            raise ReportSizeLimitError(
                f"حجم ملف التقرير ({len(content)} بايت) يتجاوز الحد الأقصى المسموح "
                f"({self._max_bytes} بايت)."
            )

        validate_official_docx(
            content,
            context,
            branding=active_branding,
            report_id=raw_id,
            max_compressed_bytes=self._max_bytes,
        )

        safe_filename = sanitize_download_filename(
            f"report-{raw_id[:8]}.docx", fallback_id=raw_id
        )
        metadata = StoredReportMetadata(
            report_id=raw_id,
            tenant_id=verified_principal.tenant_id,
            owner_user_id=verified_principal.user_id,
            conversation_id=context.conversation_id,
            title=context.title,
            filename=safe_filename,
            format="docx",
            content_type=DOCX_MIME_TYPE,
            content_size=len(content),
            created_at=issued_at,
            expires_at=expires_at,
            access_scope=authoritative_scope,
        )

        try:
            self._repository.save_report(metadata=metadata, content=content)
        except Exception as exc:  # noqa: BLE001 — منع تسرب تفاصيل التخزين وإرجاع رابط غير محفوظ
            logger.warning(
                "تعذر حفظ التقرير الرسمي [%s]: %s", raw_id[:8], type(exc).__name__
            )
            raise ReportServiceError(
                "storage_failed",
                "تعذر حفظ ملف التقرير الرسمي حالياً.",
                status_code=503,
            ) from exc

        return ReportArtifact(
            report_id=raw_id,
            title=context.title,
            filename=safe_filename,
            format="docx",
            download_url=f"/api/v1/reports/{raw_id}/download",
        )

    def get_authorized_report(
        self,
        *,
        principal: Principal | None,
        report_id: str,
    ) -> StoredReport:
        """استرجاع التقرير بعد التحقق من الهوية والصلاحية والملكية والنطاق والانتهاء."""
        verified_principal = _require_export_principal(principal)

        clean_id = str(report_id or "").strip().lower()
        if not is_valid_report_id(clean_id):
            raise ReportNotFoundError()

        try:
            stored = self._repository.get_report(
                tenant_id=verified_principal.tenant_id,
                report_id=clean_id,
                now=self._clock(),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "تعذر قراءة التقرير [%s]: %s", clean_id[:8], type(exc).__name__
            )
            raise ReportServiceError(
                "storage_unavailable",
                "تعذر استرجاع التقرير الرسمي حالياً.",
                status_code=503,
            ) from exc

        if stored is None:
            raise ReportNotFoundError()

        # القاعدة الافتراضية: التقرير متاح لمنشئه المخول فقط داخل المؤسسة
        if stored.metadata.owner_user_id != verified_principal.user_id:
            raise ReportNotFoundError()

        # إعادة فحص نطاق المشاهد الحالي للمستخدم (لمنع التنزيل بعد تضييق الصلاحيات)
        current_views = resolve_allowed_views(
            verified_principal.roles, verified_principal.allowed_views
        )
        if current_views is not None:
            if stored.metadata.access_scope is None:
                raise ReportNotFoundError()
            current_set = set(current_views)
            if any(view not in current_set for view in stored.metadata.access_scope):
                raise ReportNotFoundError()

        return stored

    def purge_expired_reports(self) -> int:
        """تنظيف التقارير المنتهية الصلاحية عند الاستدعاء الصريح."""
        return self._repository.purge_expired(now=self._clock())


_service: ReportService | None = None
_REPORT_PRINCIPAL_VAR: ContextVar[Principal | None] = ContextVar(
    "bayan_report_principal", default=None
)


@contextmanager
def bind_report_principal(principal: Principal | None) -> Iterator[None]:
    """ربط هوية Principal الموثقة بسياق التنفيذ الحالي فقط (معزول لكل طلب)."""
    previous = _REPORT_PRINCIPAL_VAR.get()
    token = _REPORT_PRINCIPAL_VAR.set(principal)
    try:
        yield
    finally:
        try:
            _REPORT_PRINCIPAL_VAR.reset(token)
        except ValueError:
            # عند استهلاك مولد بث (SSE) في threadpool قد يختلف سياق الإغلاق
            _REPORT_PRINCIPAL_VAR.set(previous)


def current_report_principal() -> Principal | None:
    """قراءة هوية Principal المربوطة بسياق الطلب الحالي أو None عند غيابها."""
    return _REPORT_PRINCIPAL_VAR.get()


def reset_report_service() -> None:
    """إعادة ضبط النسخة المشتركة — للاختبارات المعزولة."""
    global _service  # noqa: PLW0603
    _service = None


def get_report_service() -> ReportService:
    """الخدمة المشتركة — Postgres في الإنتاج وذاكرة للاختبارات المعزولة فقط."""
    global _service  # noqa: PLW0603
    if _service is None:
        database_url = (get_settings().database_url or "").strip()
        if database_url.startswith(("postgresql://", "postgres://")):
            repository: ReportRepository = PostgresReportRepository(
                database_url=database_url
            )
        else:
            logger.warning(
                "خدمة التقارير تعمل بمستودع الذاكرة (لا قاعدة منصة صالحة) — للاختبار فقط"
            )
            repository = InMemoryReportRepository()
        _service = ReportService(repository=repository)
    return _service
