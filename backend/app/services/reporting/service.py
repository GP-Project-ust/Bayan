"""Generate and reauthorize reports without granting agents storage authority."""

from app.schemas.chat import ReportArtifact
from app.services.auth.resource_scope import ResourceAuthorization
from app.services.auth.security.agent_access import current_agent_access
from app.services.auth.security.gateway import QueryGateway
from app.services.onboarding.governance.identity import AuthorizationError
from app.services.reporting import store
from app.services.reporting.composer import compose_report_document
from app.services.reporting.documents import render_csv, render_docx, render_pdf, render_xlsx
from app.services.reporting.intent import report_format
from app.services.reporting.planner import build_report_plan

MEDIA_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv",
}


def authorize(access, metadata):
    principal = access.principal
    policy = ResourceAuthorization()
    context = policy.require_report(
        principal, tenant_id=principal.tenant_id, user_id=principal.user_id,
    )
    access.grants.require_live(context)
    if metadata.get("citations"):
        policy.require_document(principal, tenant_id=principal.tenant_id)
    if metadata.get("scope"):
        gateway = QueryGateway(
            principal, access.grants, access.resolver, scene_id=metadata.get("scene_id"),
        )
        if gateway.report_scope() != metadata["scope"]:
            raise AuthorizationError(
                "report_access_changed", "تغيرت صلاحيات البيانات؛ أعد طلب التقرير.",
            )


def create_report(state: dict, format_name: str | None = None) -> dict:
    access = current_agent_access()
    format_name = format_name or report_format(state.get("question", ""))
    if format_name not in MEDIA_TYPES:
        raise ValueError("صيغة التقرير غير مدعومة.")
    rows = state.get("query_results") or []
    if state.get("error") or not (rows or state.get("citations")):
        raise ValueError("لا توجد نتائج موثقة كافية لإنشاء التقرير.")
    if rows and not state.get("report_scope"):
        raise ValueError("تعذر التحقق من نطاق بيانات التقرير؛ أعد تنفيذ السؤال.")
    if format_name in {"csv", "xlsx"} and not rows:
        raise ValueError("تصدير Excel أو CSV يتطلب نتائج جدولية؛ اطلب PDF أو Word للمراجع النصية.")
    plan = build_report_plan(state)
    title = str(state.get("report_title") or plan.title)
    metadata = {
        "scope": state.get("report_scope"), "scene_id": access.scene_id,
        "citations": bool(state.get("citations")), "format": format_name,
        "title": title,
        "filename": f"bayan-report.{format_name}",
    }
    authorize(access, metadata)
    document = compose_report_document(state, plan).model_copy(update={"title": title})
    if format_name == "csv":
        content = render_csv(rows)
    elif format_name == "xlsx":
        content = render_xlsx(rows, document=document)
    elif format_name == "pdf":
        content = render_pdf(state, title, document=document)
    else:
        content = render_docx(state, title, document=document)
    authorize(access, metadata)
    report_id = store.save(access.principal, content, metadata)
    return ReportArtifact(
        report_id=report_id, title=title, filename=metadata["filename"], format=format_name,
        download_url=f"/api/v1/reports/{report_id}/download",
    ).model_dump()


def create_reports(state: dict) -> list[dict]:
    """Issue separately protected artifacts for each supported download option.

    One renderer failing must not hide the formats that still succeeded; if
    every format fails, the first error is raised so the caller can report it.
    """
    rows = state.get("query_results") or []
    formats = ["pdf", "docx", "xlsx"] if rows else ["pdf", "docx"]
    plan = build_report_plan(state)
    prepared = {**state, "report_title": state.get("report_title") or plan.title}
    reports: list[dict] = []
    first_error: Exception | None = None
    for format_name in formats:
        try:
            reports.append(create_report(prepared, format_name))
        except Exception as exc:  # noqa: BLE001 — keep the other formats available
            if first_error is None:
                first_error = exc
    if reports:
        return reports
    if first_error is not None:
        raise first_error
    return []
