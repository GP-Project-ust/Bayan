"""اختبارات شاملة لإصلاح طلبات التقرير PDF/Excel التابعة ونظام تخصيص هوية التقارير والشعار."""

from __future__ import annotations

import io
from datetime import datetime, timezone

import pytest
from PIL import Image

from app.agents.sql_agent import _resolve_effective_sql_question
from app.agents.supervisor import _deterministic_route_plan
from app.services.reports.branding_store import (
    _MEM_STORE,
    delete_branding_logo,
    get_branding_settings,
    load_custom_tenant_branding,
    save_branding_logo,
    save_branding_settings,
)
from app.services.reports.context_builder import build_report_context
from app.services.reports.docx_builder import build_official_docx
from app.services.reports.exporters import export_docx_to_pdf
from app.services.reports.intent import detect_official_report_intent


def test_pdf_and_excel_follow_up_and_direct_report_intent():
    fu_pdf = detect_official_report_intent("خلي التقرير pdf")
    assert fu_pdf.is_official_report is True
    assert fu_pdf.is_follow_up is True

    fu_excel = detect_official_report_intent("صدرها اكسل")
    assert fu_excel.is_official_report is True
    assert fu_excel.is_follow_up is True

    direct_pdf = detect_official_report_intent("أعطني تقرير pdf عن أفضل 10 عملاء")
    assert direct_pdf.is_official_report is True
    assert direct_pdf.is_follow_up is False

    negated = detect_official_report_intent("لا تصدر ملف pdf فقط اعرض النتيجة")
    assert negated.is_official_report is False


def test_supervisor_and_sql_agent_resolve_prior_question_for_pdf_followup():
    history = [
        {"role": "user", "content": "من هم أفضل 10 عملاء؟"},
        {"role": "assistant", "content": "إليك قائمة أفضل 10 عملاء..."},
    ]
    route, plan = _deterministic_route_plan("خلي التقرير pdf", history=history)
    assert route == "sql_agent"
    assert plan == ["sql_agent", "reporter_agent"]

    effective_q = _resolve_effective_sql_question("خلي التقرير pdf", history)
    assert effective_q == "من هم أفضل 10 عملاء؟"

    # Direct report with its own topic must NOT be overwritten by older history.
    direct_q = _resolve_effective_sql_question("أعطني تقرير pdf عن المبيعات الشهرية", history)
    assert direct_q == "أعطني تقرير pdf عن المبيعات الشهرية"


def test_branding_store_and_pdf_logo_roundtrip(monkeypatch):
    monkeypatch.setattr("app.services.reports.branding_store._db_url", lambda: "")
    tenant = "tenant-branding-test"
    _MEM_STORE.pop(tenant, None)

    saved = save_branding_settings(
        tenant,
        institution_name="شركة باجيلا للتجارة والتأجير",
        report_subtitle="التقرير المالي التنفيذي",
        approval_footer="معتمد من الإدارة المالية — سري",
        primary_navy_hex="#0A2342",
        accent_teal_hex="#007681",
        accent_gold_hex="#D29E2C",
        logo_width_mm=20.0,
    )
    assert saved.is_custom is True
    assert saved.institution_name == "شركة باجيلا للتجارة والتأجير"
    assert saved.has_logo is False

    buf = io.BytesIO()
    Image.new("RGB", (120, 60), color=(10, 35, 66)).save(buf, format="PNG")
    with_logo = save_branding_logo(tenant, buf.getvalue(), "image/png")
    assert with_logo.has_logo is True
    assert with_logo.logo_data_url and with_logo.logo_data_url.startswith("data:image/png;base64,")

    with pytest.raises(ValueError):
        save_branding_logo(tenant, b"not-an-image", "image/png")

    branding = load_custom_tenant_branding(tenant)
    assert branding is not None
    assert branding.is_placeholder is False
    assert branding.logo_bytes is not None

    ctx = build_report_context({
        "question": "من هم أفضل 10 عملاء؟",
        "tenant_id": tenant,
        "conversation_id": "conv-1",
        "answer": "قائمة أفضل العملاء.",
        "query_results": [{"customer": "KARL SEAL", "total_sales": 221.55}],
        "analysis": {"summary": "أعلى عميل هو KARL SEAL بإجمالي 221.55."},
    })
    docx_bytes = build_official_docx(
        ctx, branding, "11111111-1111-1111-1111-111111111111", datetime.now(timezone.utc)
    )
    pdf_bytes = export_docx_to_pdf(
        docx_bytes, title=ctx.title, report_id="11111111-1111-1111-1111-111111111111"
    )
    assert pdf_bytes.startswith(b"%PDF-")

    after_del = delete_branding_logo(tenant)
    assert after_del.has_logo is False
    assert get_branding_settings(tenant).institution_name == "شركة باجيلا للتجارة والتأجير"
    _MEM_STORE.pop(tenant, None)


def test_plain_top_n_and_report_skip_unrequested_analyst_stats():
    """قوائم الترتيب البسيط والتقارير لا تشغّل المحلل الإحصائي إلا بطلب صريح."""
    route, plan = _deterministic_route_plan("أعطني أعلى 10 عملاء إنفاقاً")
    assert route == "sql_agent"
    assert plan == ["sql_agent", "reporter_agent"]

    route_rep, plan_rep = _deterministic_route_plan("أعطني تقرير pdf بأعلى 10 عملاء")
    assert route_rep == "sql_agent"
    assert plan_rep == ["sql_agent", "reporter_agent"]

    route_an, plan_an = _deterministic_route_plan("حلّل توزيع ومتوسط إنفاق أعلى 10 عملاء")
    assert route_an == "sql_agent"
    assert plan_an == ["sql_agent", "analyst_agent", "reporter_agent"]
