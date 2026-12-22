"""نقاط نهاية التقارير التحليلية والتصدير — /api/v1/reports (سقالة Sprint 3 — UC-03 / FR-24).

مُوصَّلة مسبقاً في router.py لمنع تعارض الفروع المتوازية على الملفات المشتركة (ADR-004 / ADR-011).
يُستكمل تنفيذها في مهمة وكيل التقارير ومحرك التصدير (Sprint 3):
  - POST /api/v1/reports/export   تصدير التقرير المنسق بصيغ PDF / Excel / CSV ضمن صلاحيات RBAC
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response

from app.api.v1.endpoints.chat import _principal_or_401
from app.services.auth.security.agent_access import AgentAccess
from app.services.onboarding.governance.identity import AuthorizationError
from app.services.reporting import store
from app.services.reporting.service import MEDIA_TYPES, authorize

router = APIRouter(prefix="/reports", tags=["التقارير والتصدير"])


@router.get("/{report_id}/download")
def download_report(report_id: UUID, request: Request):
    principal = _principal_or_401(request)
    try:
        entry = store.load(principal, str(report_id))
        if entry is None:
            raise HTTPException(404, detail="التقرير غير متاح أو انتهت صلاحيته؛ أعد طلبه.")
        metadata, content = entry
        authorize(AgentAccess.from_request(request, principal), metadata)
    except AuthorizationError as exc:
        raise HTTPException(403, detail={"code": exc.code, "message": exc.message}) from exc
    return Response(
        content=content, media_type=MEDIA_TYPES[metadata["format"]],
        headers={
            "Content-Disposition": f'attachment; filename="{metadata["filename"]}"',
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        },
    )
