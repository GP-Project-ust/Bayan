"""نقاط نهاية التقارير التحليلية والتصدير — /api/v1/reports (Sprint 3 — UC-03 / FR-24).

مُوصَّلة مسبقاً في router.py لمنع تعارض الفروع المتوازية على الملفات المشتركة (ADR-004 / ADR-011).
ينفذ نقطة التنزيل المحمية بالجلسة:
  - GET /api/v1/reports/{report_id}/download

تكامل Sprint 3: التنزيل يسجَّل في سجل التدقيق الأمني (report.export) عبر
AuditRepository من عمل عبدالكريم، مع الحفاظ على محرك وليد للتخزين والتصدير.
"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, File, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field

from app.services.audit.repository import AuditUnavailable
from app.services.auth.roles import (
    PERMISSION_CONVERSATIONS_EXPORT,
    PERMISSION_MEMBERS_MANAGE,
    PERMISSION_SETTINGS_MANAGE,
)
from app.services.auth.tenant_scope import TenantContext
from app.services.reports.branding_store import (
    delete_branding_logo,
    get_branding_settings,
    save_branding_logo,
    save_branding_settings,
)
from app.services.reports.exporters import (
    HTML_PRINT_MIME_TYPE,
    PDF_MIME_TYPE,
    XLSX_MIME_TYPE,
    export_docx_to_pdf,
    export_docx_to_printable_html,
    export_docx_to_xlsx,
)
from app.services.reports.repository import DOCX_MIME_TYPE
from app.services.reports.service import (
    ReportAuthorizationError,
    ReportNotFoundError,
    ReportService,
    ReportServiceError,
    get_report_service,
    sanitize_download_filename,
)

router = APIRouter(prefix="/reports", tags=["التقارير والتصدير"])


def _resolve_report_service(request: Request) -> ReportService:
    injected = getattr(request.app.state, "report_service", None)
    if isinstance(injected, ReportService):
        return injected
    return get_report_service()


def _record_report_export(
    request: Request, decision: str, *, report_id: str, fmt: str
) -> None:
    """تسجيل حدث تصدير تقرير في سجل التدقيق (report.export) — بذل جهد أفضل.

    فشل التسجيل لا يمنع التنزيل المسموح؛ أما المرفوض فيتحول 503 كي لا يمر رفض بلا أثر.
    """
    principal = getattr(request.state, "principal", None)
    if principal is None:
        return
    from app.api.v1.endpoints.auth import _get_auth_service

    context = TenantContext.from_principal(principal)
    events = _get_auth_service(request).audit_service().events
    try:
        events.record(
            context, "report.export", decision,
            target_user_id=None, rows_count=0,
        )
    except AuditUnavailable:
        if decision == "denied":
            raise HTTPException(
                status_code=503,
                detail={"code": "audit_unavailable", "message": "تعذر تسجيل العملية."},
            ) from None


@router.get("/{report_id}/download")
def download_report(
    report_id: str,
    request: Request,
    format: str = Query(default="docx", description="صيغة التصدير: pdf أو docx أو xlsx أو html"),
    delivery: str = Query(default="attachment", description="طريقة التسليم: attachment أو blob"),
) -> Response:
    """تنزيل تقرير رسمي محمي بالجلسة والصلاحية والملكية وعزل المؤسسة (pdf / docx / xlsx / html)."""
    requested_format = format.strip().lower()
    if requested_format not in {"pdf", "docx", "xlsx", "html"}:
        raise HTTPException(
            status_code=400,
            detail={"code": "unsupported_format", "message": "صيغة التصدير غير مدعومة."},
        )
    delivery_mode = delivery.strip().lower()
    if delivery_mode not in {"attachment", "blob"}:
        raise HTTPException(
            status_code=400,
            detail={"code": "unsupported_delivery", "message": "طريقة التسليم غير مدعومة."},
        )

    principal = getattr(request.state, "principal", None)
    if principal is None:
        raise HTTPException(
            status_code=401,
            detail={"code": "identity_required", "message": "المصادقة مطلوبة."},
        )
    if PERMISSION_CONVERSATIONS_EXPORT not in getattr(principal, "permissions", ()):
        _record_report_export(request, "denied", report_id=report_id, fmt=requested_format)
        raise HTTPException(
            status_code=403,
            detail={"code": "permission_denied", "message": "صلاحية تصدير التقارير مطلوبة."},
        )

    service = _resolve_report_service(request)
    try:
        stored = service.get_authorized_report(principal=principal, report_id=report_id)
    except ReportAuthorizationError as exc:
        _record_report_export(request, "denied", report_id=report_id, fmt=requested_format)
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except ReportNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except ReportServiceError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": "تعذر استرجاع التقرير حالياً."},
        ) from exc

    _record_report_export(request, "allowed", report_id=report_id, fmt=requested_format)

    safe_name = sanitize_download_filename(
        stored.metadata.filename, fallback_id=stored.metadata.report_id
    )

    def _build_download_response(
        payload: bytes, *, mime_type: str, download_name: str
    ) -> Response:
        if delivery_mode == "blob":
            return Response(
                content=payload,
                media_type="application/vnd.bayan.report",
                headers={
                    "Cache-Control": "private, no-store",
                    "X-Content-Type-Options": "nosniff",
                },
            )
        encoded = quote(download_name, safe="")
        return Response(
            content=payload,
            media_type=mime_type,
            headers={
                "Content-Disposition": (
                    f'attachment; filename="{download_name}"; filename*=UTF-8\'\'{encoded}'
                ),
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    if requested_format == "pdf":
        pdf_bytes = export_docx_to_pdf(
            stored.content,
            title=stored.metadata.title,
            report_id=stored.metadata.report_id,
        )
        pdf_name = (
            f"{safe_name[:-5]}.pdf"
            if safe_name.lower().endswith(".docx")
            else f"{safe_name}.pdf"
        )
        return _build_download_response(
            pdf_bytes, mime_type=PDF_MIME_TYPE, download_name=pdf_name
        )

    if requested_format == "xlsx":
        xlsx_bytes = export_docx_to_xlsx(
            stored.content,
            title=stored.metadata.title,
            report_id=stored.metadata.report_id,
        )
        xlsx_name = (
            f"{safe_name[:-5]}.xlsx"
            if safe_name.lower().endswith(".docx")
            else f"{safe_name}.xlsx"
        )
        return _build_download_response(
            xlsx_bytes, mime_type=XLSX_MIME_TYPE, download_name=xlsx_name
        )

    if requested_format == "html":
        html_bytes = export_docx_to_printable_html(
            stored.content,
            title=stored.metadata.title,
            report_id=stored.metadata.report_id,
        )
        return Response(
            content=html_bytes,
            media_type=HTML_PRINT_MIME_TYPE,
            headers={
                "Content-Disposition": "inline",
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
            },
        )

    return _build_download_response(
        stored.content, mime_type=DOCX_MIME_TYPE, download_name=safe_name
    )


class ReportBrandingUpdatePayload(BaseModel):
    institution_name: str = Field(..., min_length=1, max_length=120)
    report_subtitle: str = Field(default="التقرير المؤسسي الرسمي", max_length=160)
    approval_footer: str = Field(default="", max_length=220)
    primary_navy_hex: str = Field(default="0A2342", max_length=7)
    accent_teal_hex: str = Field(default="007681", max_length=7)
    accent_gold_hex: str = Field(default="D29E2C", max_length=7)
    logo_width_mm: float = Field(default=18.0, ge=8.0, le=45.0)


def _require_branding_principal(request: Request, *, write: bool = False):
    principal = getattr(request.state, "principal", None)
    if principal is None or not getattr(principal, "tenant_id", ""):
        raise HTTPException(
            status_code=401,
            detail={"code": "identity_required", "message": "المصادقة مطلوبة."},
        )
    perms = set(getattr(principal, "permissions", ()) or ())
    allowed = (
        {PERMISSION_SETTINGS_MANAGE, PERMISSION_MEMBERS_MANAGE, PERMISSION_CONVERSATIONS_EXPORT}
        if not write
        else {PERMISSION_SETTINGS_MANAGE, PERMISSION_MEMBERS_MANAGE}
    )
    if not (perms & allowed):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "permission_denied",
                "message": "صلاحية إدارة المؤسسة مطلوبة لتعديل هوية التقارير.",
            },
        )
    return principal


@router.get("/branding")
def read_report_branding(request: Request) -> dict:
    """قراءة إعدادات ترويسة وتذييل وشعار التقارير للمؤسسة الحالية."""
    principal = _require_branding_principal(request, write=False)
    return get_branding_settings(principal.tenant_id).to_dict()


@router.put("/branding")
def update_report_branding(
    payload: ReportBrandingUpdatePayload,
    request: Request,
) -> dict:
    """حفظ إعدادات الترويسة والتذييل والألوان للتقارير الرسمية."""
    principal = _require_branding_principal(request, write=True)
    try:
        view = save_branding_settings(
            principal.tenant_id,
            institution_name=payload.institution_name,
            report_subtitle=payload.report_subtitle,
            approval_footer=payload.approval_footer,
            primary_navy_hex=payload.primary_navy_hex,
            accent_teal_hex=payload.accent_teal_hex,
            accent_gold_hex=payload.accent_gold_hex,
            logo_width_mm=payload.logo_width_mm,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_branding", "message": str(exc)},
        ) from exc
    return view.to_dict()


@router.post("/branding/logo")
async def upload_report_branding_logo(
    request: Request,
    file: UploadFile = File(...),
) -> dict:
    """رفع شعار المؤسسة (PNG/JPG/WebP) ليظهر في ترويسة تقارير Word وPDF."""
    principal = _require_branding_principal(request, write=True)
    raw = await file.read()
    try:
        view = save_branding_logo(principal.tenant_id, raw, file.content_type)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_logo", "message": str(exc)},
        ) from exc
    return view.to_dict()


@router.delete("/branding/logo")
def remove_report_branding_logo(request: Request) -> dict:
    """حذف شعار المؤسسة المخصص من ترويسة التقارير."""
    principal = _require_branding_principal(request, write=True)
    return delete_branding_logo(principal.tenant_id).to_dict()
