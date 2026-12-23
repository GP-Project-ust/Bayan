"""اختبارات وكيل التقارير الرسمية (Issue #63) — المرحلة 1: السياق، الدقة، والنية.

جميع الاختبارات تعتمد بيانات اصطناعية صريحة وتعمل في وضع ``LLM_PROVIDER=mock``
دون أي اتصال خارجي أو مساس بالعقود المشتركة.
"""

from __future__ import annotations

import copy
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

import pytest

from app.services.reports import (
    EMPTY_TEXT_DISPLAY,
    INVALID_NUMBER_DISPLAY,
    MISSING_DISPLAY,
    XML_CONTROL_REPLACEMENT,
    ReportContextError,
    ReportDataInsufficientError,
    build_report_context,
    detect_official_report_intent,
    format_value,
)

# ---------------------------------------------------------------------------
# 1) تنسيق القيم وحفظ الدقة (Zero Precision Loss / None vs 0 vs False)
# ---------------------------------------------------------------------------


def test_format_value_preserves_decimal_zero_false_none_and_dates():
    assert format_value(None) == MISSING_DISPLAY
    assert format_value("") == EMPTY_TEXT_DISPLAY
    assert format_value("   ") == "   "
    assert format_value(0) == "0"
    assert format_value(-42) == "-42"
    assert format_value(False) == "لا"
    assert format_value(True) == "نعم"
    # التحقق من التمايز الصريح بين القيم الأربع
    assert len({format_value(None), format_value(""), format_value(0), format_value(False)}) == 4

    # Decimal بدون تقريب أو تحويل إلى float أو ترميز علمي
    assert format_value(Decimal("12500.0075")) == "12500.0075"
    assert format_value(Decimal("0.00")) == "0.00"
    assert format_value(Decimal("-99.950")) == "-99.950"
    assert format_value(Decimal("1E+4")) == "10000"

    # القيم غير المحدودة لا تتحول إلى صفر أبداً
    assert format_value(Decimal("NaN")) == INVALID_NUMBER_DISPLAY
    assert format_value(Decimal("Infinity")) == INVALID_NUMBER_DISPLAY
    assert format_value(float("nan")) == INVALID_NUMBER_DISPLAY
    assert format_value(float("inf")) == INVALID_NUMBER_DISPLAY

    # المعرفات ذات الأصفار البادئة والنصوص المختلطة محفوظة
    assert format_value("004120") == "004120"
    assert format_value("قسم CS-101 — المستوى 2") == "قسم CS-101 — المستوى 2"

    # التواريخ والأوقات تحفظ المنطقة الزمنية والوقت
    tz = timezone(timedelta(hours=3))
    dt = datetime(2026, 12, 15, 14, 30, 5, tzinfo=tz)
    assert format_value(dt) == "2026-12-15T14:30:05+03:00"
    assert format_value(date(2026, 12, 15)) == "2026-12-15"
    assert format_value(time(8, 15, 0)) == "08:15:00"

    # استبدال محارف التحكم الممنوعة في XML برمز الاستبدال الصريح دون دمج الأرقام بصمت
    assert format_value("12\x003\x07") == f"12{XML_CONTROL_REPLACEMENT}3{XML_CONTROL_REPLACEMENT}"


# ---------------------------------------------------------------------------
# 2) تجهيز سياق التقرير من AgentState (أكثر من 50 صفاً، عدم التعديل، المراجع)
# ---------------------------------------------------------------------------


def test_context_builder_preserves_over_50_rows_and_truncation_notice():
    synthetic_rows = [
        {
            "student_code": f"S-{i:04d}",
            "amount": Decimal("100.25") + Decimal(i),
            "exempt": i % 2 == 0,
            "note": None if i % 3 == 0 else "مسجل",
        }
        for i in range(75)
    ]
    state = {
        "question": "أعد تقريراً رسمياً عن الحالات السبعين",
        "tenant_id": "tenant-alpha",
        "conversation_id": "conv-75",
        "route": "sql_agent",
        "route_plan": ["sql_agent", "analyst_agent", "reporter_agent"],
        "sql_query": "SELECT student_code, amount, exempt, note FROM v_demo",
        "query_results": synthetic_rows,
        "rows_truncated": True,
        "answer": "تم استخراج 75 صفاً.",
    }
    snapshot = copy.deepcopy(state)

    ctx = build_report_context(state)

    # عدم تعديل المدخلات في مكانها
    assert state == snapshot
    assert ctx.table is not None
    # لا يُقص عند حد عرض الواجهة TablePayload (50 صفاً)
    assert ctx.table.row_count == 75
    assert len(ctx.table.rows) == 75
    assert ctx.table.columns == ("student_code", "amount", "exempt", "note")
    assert ctx.table.rows[0] == ("S-0000", "100.25", "نعم", "—")
    assert ctx.table.rows[1] == ("S-0001", "101.25", "لا", "مسجل")
    assert ctx.rows_truncated is True
    assert ctx.truncation_notice is not None and "75" in ctx.truncation_notice


def test_context_builder_rejects_silent_truncation_above_max_rows():
    state = {
        "question": "أعد تقريراً رسمياً",
        "tenant_id": "tenant-alpha",
        "query_results": [{"id": i} for i in range(6)],
    }
    with pytest.raises(ReportContextError) as exc_info:
        build_report_context(state, max_rows=5)
    assert exc_info.value.code == "row_limit_exceeded"


def test_context_builder_handles_heterogeneous_row_columns_without_dropping():
    state = {
        "question": "صدّر تقريراً رسمياً",
        "tenant_id": "tenant-alpha",
        "query_results": [
            {"code": "001", "balance": Decimal("0.00")},
            {"code": "002", "department": "علوم الحاسوب", "active": False},
        ],
    }
    ctx = build_report_context(state)
    assert ctx.table is not None
    assert ctx.table.columns == ("code", "balance", "department", "active")
    assert ctx.table.rows[0] == ("001", "0.00", "—", "—")
    assert ctx.table.rows[1] == ("002", "—", "علوم الحاسوب", "لا")


def test_context_builder_preserves_analysis_chart_and_citations_faithfully():
    state = {
        "question": "أنشئ تقريراً رسمياً بصيغة Word عن توزيع الفئات",
        "tenant_id": "tenant-beta",
        "conversation_id": "conv-rich",
        "allowed_views": ["v_program_stats"],
        "query_results": [
            {"category": "أ", "total": 25},
            {"category": "ب", "total": 15},
        ],
        "analysis": {
            "summary": "يتركز التوزيع في الفئة أ.",
            "metrics": {"total": 40, "exact_ratio": Decimal("0.6250")},
            "outliers": [
                {
                    "row_label": "أ",
                    "column": "total",
                    "value": 25.0,
                    "score": 2.1,
                    "reason": "أعلى من المتوسط العام في العينة",
                }
            ],
            "trend": "مستقر",
        },
        "chart": {
            "chart_type": "bar",
            "title": "توزيع الحالات حسب الفئة",
            "x_label": "الفئة",
            "y_label": "العدد",
            "labels": ["أ", "ب"],
            "values": [25.0, 15.0],
            "series_name": "الحالات",
        },
        "citations": [
            {
                "doc_id": "doc-1",
                "doc_title": "اللائحة التنظيمية",
                "section": "المادة 7",
                "page": None,
                "excerpt": "تُعتمد البيانات الرسمية وفق السجل الموحد.",
                "score": 0.89,
            },
            # تكرار مطابق يجب إزالته دون تعديل الباقي
            {
                "doc_id": "doc-1",
                "doc_title": "اللائحة التنظيمية",
                "section": "المادة 7",
                "page": None,
                "excerpt": "تُعتمد البيانات الرسمية وفق السجل الموحد.",
                "score": 0.89,
            },
        ],
        "policy_context": "المادة 7: اعتماد السجل الموحد.",
    }
    ctx = build_report_context(state)
    assert ctx.allowed_views == ("v_program_stats",)
    assert ctx.analysis is not None
    assert ctx.analysis.metrics == (("total", "40"), ("exact_ratio", "0.6250"))
    assert len(ctx.analysis.outliers) == 1
    assert ctx.analysis.outliers[0].reason == "أعلى من المتوسط العام في العينة"
    assert ctx.chart is not None
    assert ctx.chart.labels == ("أ", "ب")
    assert ctx.chart.values == ("25.0", "15.0")
    assert len(ctx.citations) == 1
    assert ctx.citations[0].page is None
    assert ctx.citations[0].score == "0.89"


def test_context_builder_distinguishes_zero_rows_from_missing_evidence_and_errors():
    # 1) غياب tenant_id مرفوض
    with pytest.raises(ReportContextError) as exc_tenant:
        build_report_context({"question": "أعد تقريراً رسمياً", "query_results": [{"x": 1}]})
    assert exc_tenant.value.code == "missing_tenant"

    # 2) خطأ سابق بدون أي بيانات أو مراجع -> رفض
    with pytest.raises(ReportDataInsufficientError) as exc_err:
        build_report_context(
            {
                "question": "أعد تقريراً رسمياً",
                "tenant_id": "t1",
                "error": "تعذر تنفيذ SQL",
                "query_results": [],
                "citations": [],
            }
        )
    assert exc_err.value.code == "upstream_error"

    # 3) طلب تابع مع أرقام في history فقط دون نتائج فعلية في الحالة -> رفض (لا اختلاق من history)
    with pytest.raises(ReportDataInsufficientError) as exc_hist:
        build_report_context(
            {
                "question": "حوّلها إلى Word",
                "tenant_id": "t1",
                "history": [{"role": "assistant", "content": "يوجد 500 طالب."}],
            }
        )
    assert exc_hist.value.code == "insufficient_evidence"

    # 4) استعلام SQL ناجح أعاد صفراً من الصفوف -> مقبول بإفصاح صريح عن 0 صفوف
    zero_ctx = build_report_context(
        {
            "question": "أعد تقريراً رسمياً عن الطلاب المخالفين",
            "tenant_id": "t1",
            "sql_query": "SELECT * FROM v_demo WHERE 1=0",
            "query_results": [],
            "agent_trace": [
                {
                    "agent": "sql_agent",
                    "status": "done",
                    "sql": "SELECT * FROM v_demo WHERE 1=0",
                    "rows_count": 0,
                }
            ],
            "route_plan": ["sql_agent", "reporter_agent"],
        }
    )
    assert zero_ctx.has_zero_row_query_result is True
    assert zero_ctx.table is not None and zero_ctx.table.row_count == 0
    assert "0 صفوف" in zero_ctx.executive_summary_seed


def test_context_builder_requires_successful_sql_trace_for_zero_rows():
    state = {
        "question": "أعد تقريراً رسمياً عن الطلاب المخالفين",
        "tenant_id": "t1",
        "sql_query": "SELECT * FROM v_demo WHERE 1=0",
        "query_results": [],
    }
    with pytest.raises(ReportDataInsufficientError):
        build_report_context(state)

    failed_trace = {
        **state,
        "agent_trace": [
            {
                "agent": "sql_agent",
                "status": "failed",
                "sql": state["sql_query"],
                "rows_count": 0,
            }
        ],
    }
    with pytest.raises(ReportDataInsufficientError):
        build_report_context(failed_trace)

    mismatched_trace = {
        **state,
        "agent_trace": [
            {
                "agent": "sql_agent",
                "status": "done",
                "sql": "SELECT * FROM v_other",
                "rows_count": 0,
            }
        ],
    }
    with pytest.raises(ReportDataInsufficientError):
        build_report_context(mismatched_trace)


def test_validator_rejects_false_rtl_values_and_bounded_zip_expansion():
    from io import BytesIO
    from zipfile import ZIP_DEFLATED, ZipFile

    from lxml import etree

    from app.services.reports import (
        ReportValidationError,
        build_official_docx,
        get_default_branding,
        validate_official_docx,
    )

    context = build_report_context(
        {
            "question": "أعد تقريراً رسمياً عن الطلاب",
            "tenant_id": "tenant-rtl-check",
            "query_results": [{"student": "S-01", "count": 1}],
        }
    )
    branding = get_default_branding()
    report_id = "72537634-3600-4de5-b784-743d2c63d457"
    content = build_official_docx(
        context,
        branding,
        report_id,
        datetime(2026, 12, 15, 19, 15, 0, tzinfo=timezone.utc),
    )

    def disable_rtl(raw: bytes) -> bytes:
        root = etree.fromstring(raw)
        for node in root.xpath(
            "//w:pPr/w:bidi | //w:rPr/w:rtl | //w:tblPr/w:bidiVisual",
            namespaces={
                "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
            },
        ):
            node.set("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val", "0")
        return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    false_rtl = _tamper_docx_part(content, "word/document.xml", disable_rtl)
    with pytest.raises(ReportValidationError) as exc_info:
        validate_official_docx(false_rtl, context, branding=branding, report_id=report_id)
    assert any("RTL" in issue or "w:rtl" in issue for issue in exc_info.value.issues)

    expanded = BytesIO()
    with ZipFile(BytesIO(content), "r") as source, ZipFile(
        expanded, "w", compression=ZIP_DEFLATED
    ) as target:
        for item in source.infolist():
            target.writestr(item, source.read(item.filename))
        target.writestr("word/media/large.png", b"X" * (2 * 1024 * 1024))
    with pytest.raises(ReportValidationError) as zip_info:
        validate_official_docx(
            expanded.getvalue(),
            context,
            branding=branding,
            report_id=report_id,
            max_uncompressed_bytes=1024 * 1024,
        )
    assert zip_info.value.code == "zip_limits_exceeded"


def test_validator_builds_xml_parser_with_external_entities_and_network_disabled(monkeypatch):
    from importlib import import_module

    validator_module = import_module("app.services.reports.validator")
    real_parser = validator_module.etree.XMLParser
    observed: dict[str, object] = {}

    def capture_parser(**kwargs):
        observed.update(kwargs)
        return real_parser(**kwargs)

    monkeypatch.setattr(validator_module.etree, "XMLParser", capture_parser)
    issues: list[str] = []
    root = validator_module._parse_xml_bytes(b"<root><child /></root>", "test.xml", issues)

    assert root is not None
    assert issues == []
    assert observed["resolve_entities"] is False
    assert observed["no_network"] is True
    assert observed["huge_tree"] is False


def test_context_builder_discloses_partial_error_when_partial_evidence_exists():
    ctx = build_report_context(
        {
            "question": "أعد تقريراً رسمياً",
            "tenant_id": "t1",
            "query_results": [{"category": "أ", "count": 3}],
            "error": "تعذر استرجاع اللوائح المساندة",
        }
    )
    assert ctx.partial_error_notice is not None
    assert ctx.table is not None and ctx.table.row_count == 1


def test_context_builder_hardening_immutability_unexecuted_sql_and_sanitization():
    # 1) عدم الخلط بين استعلام SQL لم يُنفذ واستعلام ناجح أعاد صفراً
    with pytest.raises(ReportDataInsufficientError) as exc_unexecuted:
        build_report_context(
            {
                "question": "أعد تقريراً رسمياً",
                "tenant_id": "t1",
                "route_plan": ["sql_agent", "reporter_agent"],
                "sql_query": "",
                "query_results": [],
            }
        )
    assert exc_unexecuted.value.code == "insufficient_evidence"

    # 2) رفض المسار المحجوب داخل build_report_context نفسه
    with pytest.raises(ReportDataInsufficientError) as exc_blocked:
        build_report_context(
            {
                "question": "أعد تقريراً رسمياً",
                "tenant_id": "t1",
                "route": "refusal",
                "query_results": [{"id": 1}],
            }
        )
    assert exc_blocked.value.code == "blocked_route"

    # 3) الإفصاح عند تنظيف محارف XML + الحصانة ضد تعديل الحالة بعد البناء + حفظ القيم
    raw_rows = [{"code": "12\x003", "note": ""}]
    state = {
        "question": "أعد تقريراً رسمياً",
        "tenant_id": "t1",
        "query_results": raw_rows,
        "analysis": {
            "summary": "ملخص",
            "metrics": {"null_metric": None, "exact": Decimal("10.005")},
            "outliers": [],
        },
    }
    ctx = build_report_context(state)
    raw_rows.append({"code": "999", "note": "مضاف لاحقاً"})
    assert ctx.table is not None
    assert ctx.table.row_count == 1
    assert ctx.table.rows[0] == (f"12{XML_CONTROL_REPLACEMENT}3", "")
    assert ctx.sanitization_notice is not None
    assert ctx.analysis is not None
    assert ctx.analysis.metrics == (("null_metric", "—"), ("exact", "10.005"))
    with pytest.raises((AttributeError, TypeError)):
        ctx.title = "معدل"  # type: ignore[misc]
    with pytest.raises(TypeError):
        ctx.table.rows[0] = ("x", "y")  # type: ignore[index]


# ---------------------------------------------------------------------------
# 3) كشف نية التقرير الرسمي (طلب صريح / نفي / استفسار عام / محادثة عادية)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "question",
    [
        "أعد تقريراً رسمياً عن أعداد الطلاب",
        "أنشئ تقريراً رسمياً بصيغة Word عن المتأخرين",
        "صدّر تقريراً عن الرسوم الدراسية",
        "أعد مستنداً إدارياً عن الحالات المسجلة",
        "أريد ملف Word بالنتائج الحالية",
        "Export an official report in docx format",
    ],
)
def test_intent_accepts_explicit_official_report_requests(question: str):
    result = detect_official_report_intent(
        question,
        state={
            "route": "sql_agent",
            "route_plan": ["sql_agent", "analyst_agent", "reporter_agent"],
        },
    )
    assert result.is_official_report is True


def test_intent_marks_follow_up_word_request_for_coordination():
    result = detect_official_report_intent("حوّلها إلى Word")
    assert result.is_official_report is True
    assert result.is_follow_up is True
    assert result.needs_supervisor_coordination is True


@pytest.mark.parametrize(
    "question",
    [
        "لا تنشئ تقريراً رسمياً عن الطلاب",
        "لا تصدر ملف Word لهذه النتائج",
        "حلل توزيع الطلاب بدون تقرير",
        "أعرض النتائج فقط بدون تصدير",
        "أريد البيانات دون ملف وورد",
    ],
)
def test_intent_rejects_explicit_negations(question: str):
    result = detect_official_report_intent(question)
    assert result.is_official_report is False
    assert result.matched_rule == "explicit_negation"


@pytest.mark.parametrize(
    "question",
    [
        "ما هو التقرير الرسمي؟",
        "كيف أكتب تقريراً رسمياً؟",
        "اشرح لي طريقة إعداد تقرير رسمي",
        "ماذا يعني خيار «تقرير رسمي»؟",
    ],
)
def test_intent_rejects_meta_and_general_inquiries(question: str):
    result = detect_official_report_intent(question)
    assert result.is_official_report is False
    assert result.matched_rule == "meta_inquiry"


@pytest.mark.parametrize(
    "question",
    [
        "كم عدد الطلاب في كل كلية؟",
        "قارن أعداد الطلاب حسب القسم",
        "حلل توزيع الرسوم المتأخرة",
        "ما شروط القبول وفق اللائحة؟",
        "أعطني تقرير مختصر في الدردشة",
        "تقرير سريع عن أعداد الخريجين",
    ],
)
def test_intent_rejects_normal_queries_analysis_only_and_bare_report_word(question: str):
    # حتى مع وجود analyst_agent وreporter_agent في الخطة، لا يصدر ملف بدون طلب صريح
    result = detect_official_report_intent(
        question,
        state={
            "route": "sql_agent",
            "route_plan": ["sql_agent", "analyst_agent", "reporter_agent"],
        },
    )
    assert result.is_official_report is False


def test_intent_blocks_refusal_and_direct_supervisor_routes():
    for blocked_route in ("refusal", "supervisor"):
        result = detect_official_report_intent(
            "أعد تقريراً رسمياً بصيغة Word",
            state={"route": blocked_route},
        )
        assert result.is_official_report is False
        assert result.matched_rule == "blocked_route"


# ---------------------------------------------------------------------------
# 4) المرحلة الثانية — محرك بناء Word عربي RTL والمدقق البنيوي والمحتوى
# ---------------------------------------------------------------------------

def _make_valid_test_png() -> bytes:
    """توليد صورة PNG اختبارية صالحة 2×2 بكسل دون أي مكتبة صور خارجية."""
    import struct
    import zlib

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)
    raw_scanlines = b"\x00\x00\x76\x81\x00\x76\x81\x00\x0a\x23\x42\x0a\x23\x42"
    idat = zlib.compress(raw_scanlines)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", idat)
        + _chunk(b"IEND", b"")
    )


_TINY_TEST_PNG = _make_valid_test_png()


def _tamper_docx_part(content: bytes, part_name: str, transform) -> bytes:
    """مساعد اختبار سلبي لتعديل جزء XML داخل حاوية DOCX وإعادة ضغطه."""
    from io import BytesIO
    from zipfile import ZipFile

    out = BytesIO()
    with ZipFile(BytesIO(content), "r") as zin, ZipFile(out, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == part_name:
                data = transform(data)
            zout.writestr(item, data)
    return out.getvalue()


def _delete_docx_part(content: bytes, prefix: str) -> bytes:
    from io import BytesIO
    from zipfile import ZipFile

    out = BytesIO()
    with ZipFile(BytesIO(content), "r") as zin, ZipFile(out, "w") as zout:
        for item in zin.infolist():
            if item.filename.startswith(prefix):
                continue
            zout.writestr(item, zin.read(item.filename))
    return out.getvalue()


def test_build_and_validate_full_official_docx_with_logo_and_no_llm(monkeypatch):
    from io import BytesIO
    from zipfile import ZipFile

    from docx import Document
    from lxml import etree

    from app.llm import provider as llm_provider
    from app.services.reports import (
        ReportBranding,
        build_official_docx,
        get_default_branding,
        validate_official_docx,
    )

    def _forbid_llm(*args, **kwargs):
        raise AssertionError("يجب ألا يستدعي محرك Word أي نموذج لغوي")

    monkeypatch.setattr(llm_provider, "get_llm", _forbid_llm)

    state = {
        "question": "أعد تقريراً رسمياً عن أداء الأقسام والرسوم",
        "tenant_id": "tenant-secret-scope-99",
        "allowed_views": ["v_restricted_finance"],
        "sql_query": "SELECT secret_col FROM v_restricted_finance",
        "conversation_id": "conv-full-01",
        "query_results": [
            {
                "code": "004120",
                "department": "قسم CS-101 — الذكاء الاصطناعي",
                "amount": Decimal("12500.0075"),
                "balance": Decimal("-42.50"),
                "count": 0,
                "exempt": False,
                "note": None,
                "empty_col": "",
            },
            {
                "code": "004121",
                "department": "قسم المحاسبة — Bayan AI Platform",
                "amount": Decimal("0.00"),
                "balance": Decimal("350.25"),
                "count": 14,
                "exempt": True,
                "note": "مكتمل",
                "empty_col": "ملاحظة",
            },
        ],
        "analysis": {
            "summary": "تركز المبالغ في قسم CS-101 مع رصد قيمة سالبة واحدة.",
            "metrics": {"الإجمالي": Decimal("12500.0075"), "عدد_الصفوف": 2, "الصفر": 0},
            "outliers": [
                {
                    "row_label": "004120",
                    "column": "balance",
                    "value": -42.5,
                    "score": 2.45,
                    "reason": "رصيد سالب خارج النطاق المعتاد",
                }
            ],
            "trend": "مستقر",
        },
        "citations": [
            {
                "doc_id": "reg-01",
                "doc_title": "لائحة الرسوم — Policy Guide",
                "section": "المادة 4",
                "page": 3,
                "excerpt": "تُراجع الأرصدة السالبة خلال 14 يوماً.",
                "score": 0.91,
            },
            {
                "doc_id": "reg-02",
                "doc_title": "Academic Regulation 2026",
                "section": None,
                "page": None,
                "excerpt": "All codes preserve leading zeros such as 004120.",
                "score": None,
            },
        ],
        "policy_context": "المادة 4: مراجعة الأرصدة السالبة.",
    }
    ctx = build_report_context(state)
    default_b = get_default_branding()
    branding = ReportBranding(
        institution_name=default_b.institution_name,
        report_subtitle=default_b.report_subtitle,
        approval_footer=default_b.approval_footer,
        placeholder_notice=default_b.placeholder_notice,
        logo_bytes=_TINY_TEST_PNG,
        is_placeholder=True,
    )
    issued_at = datetime(2026, 12, 15, 18, 30, 0, tzinfo=timezone(timedelta(hours=3)))
    report_id = "85ea7acd-0c73-4d64-b30d-b97334c13c6b"

    ctx_snapshot = copy.deepcopy(ctx)
    content = build_official_docx(ctx, branding, report_id, issued_at)
    assert ctx == ctx_snapshot

    report = validate_official_docx(content, ctx, branding=branding, report_id=report_id)
    assert report.valid is True
    assert report.row_count == 2
    assert report.citation_count == 2
    assert report.has_header is True
    assert report.has_footer is True
    assert report.has_page_fields is True
    assert report.has_logo is True
    assert report.rtl_paragraphs > 0
    assert report.rtl_tables > 0

    # فحص خصائص الصفحة A4 والخطوط والاتجاهات وعدم تسريب الحقول الداخلية
    doc = Document(BytesIO(content))
    sec = doc.sections[0]
    assert round(sec.page_width.mm) == 210
    assert round(sec.page_height.mm) == 297

    with ZipFile(BytesIO(content)) as zf:
        doc_xml_bytes = zf.read("word/document.xml")
        doc_xml_text = doc_xml_bytes.decode("utf-8")
        assert "tenant-secret-scope-99" not in doc_xml_text
        assert "v_restricted_finance" not in doc_xml_text
        assert "secret_col" not in doc_xml_text

        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        root = etree.fromstring(doc_xml_bytes)
        assert root.xpath("//w:rPr/w:rFonts[@w:cs='Tahoma']", namespaces=ns)
        # مقاطع لاتينية مضبوطة LTR (w:rtl='0') داخل النص المختلط دون عكس
        assert root.xpath("//w:rPr/w:rtl[@w:val='0']", namespaces=ns)
        assert root.xpath("//w:rPr/w:rtl[@w:val='1']", namespaces=ns)
        # الحفاظ على العبارة الإنجليزية متعددة الكلمات كمقطع واحد غير معكوس
        assert "Bayan AI Platform" in "".join(root.xpath("//w:t/text()", namespaces=ns))

    # المرجع ذو page=None لا يخترع رقم صفحة له
    body_text = "\n".join(p.text for p in doc.paragraphs)
    assert "الصفحة 3" in body_text
    assert "Academic Regulation 2026 · " not in body_text


def test_build_and_validate_over_50_rows_truncated_and_missing_optional_sections():
    from app.services.reports import (
        build_official_docx,
        get_default_branding,
        validate_official_docx,
    )

    state = {
        "question": "أعد تقريراً رسمياً للجدول الطويل",
        "tenant_id": "t1",
        "query_results": [
            {"idx": i, "code": f"ROW-{i:03d}", "val": Decimal("10.005") + Decimal(i)}
            for i in range(65)
        ],
        "rows_truncated": True,
        # غياب analysis وcitations عمداً
    }
    ctx = build_report_context(state)
    branding = get_default_branding()
    issued_at = datetime(2026, 12, 15, 19, 0, 0, tzinfo=timezone.utc)
    content = build_official_docx(ctx, branding, "rep-65-rows", issued_at)

    report = validate_official_docx(content, ctx, branding=branding, report_id="rep-65-rows")
    assert report.row_count == 65
    assert report.citation_count == 0


def test_build_and_validate_zero_rows_and_rag_only_reports():
    from app.services.reports import (
        build_official_docx,
        get_default_branding,
        validate_official_docx,
    )

    branding = get_default_branding()
    issued_at = datetime(2026, 12, 15, 19, 5, 0, tzinfo=timezone.utc)

    # 1) استعلام ناجح أعاد صفراً من الصفوف
    zero_ctx = build_report_context(
        {
            "question": "أعد تقريراً رسمياً عن الحالات المتجاوزة",
            "tenant_id": "t1",
            "sql_query": "SELECT * FROM v_demo WHERE 1=0",
            "query_results": [],
            "agent_trace": [
                {
                    "agent": "sql_agent",
                    "status": "done",
                    "sql": "SELECT * FROM v_demo WHERE 1=0",
                    "rows_count": 0,
                }
            ],
        }
    )
    zero_bytes = build_official_docx(zero_ctx, branding, "rep-zero", issued_at)
    zero_report = validate_official_docx(
        zero_bytes, zero_ctx, branding=branding, report_id="rep-zero"
    )
    assert zero_report.row_count == 0

    # 2) تقرير مراجع لائحية فقط (RAG-only)
    rag_ctx = build_report_context(
        {
            "question": "أعد تقريراً رسمياً عن شروط القبول في اللائحة",
            "tenant_id": "t1",
            "citations": [
                {
                    "doc_id": "doc-adm-1",
                    "doc_title": "لائحة القبول والتسجيل",
                    "section": "المادة 2",
                    "page": 1,
                    "excerpt": "يشترط استيفاء معدل القبول المعتمد.",
                    "score": 0.94,
                }
            ],
            "policy_context": "المادة 2 من لائحة القبول.",
        }
    )
    rag_bytes = build_official_docx(rag_ctx, branding, "rep-rag", issued_at)
    rag_report = validate_official_docx(
        rag_bytes, rag_ctx, branding=branding, report_id="rep-rag"
    )
    assert rag_report.citation_count == 1


def test_validator_rejects_tampered_values_deleted_rows_broken_rtl_and_external_links():
    from app.services.reports import (
        ReportValidationError,
        build_official_docx,
        get_default_branding,
        validate_official_docx,
    )

    ctx = build_report_context(
        {
            "question": "أعد تقريراً رسمياً",
            "tenant_id": "t1",
            "query_results": [
                {"item": "أ", "amount": Decimal("12500.0075")},
                {"item": "ب", "amount": Decimal("300.0000")},
            ],
        }
    )
    branding = get_default_branding()
    valid_bytes = build_official_docx(
        ctx, branding, "rep-tamper", datetime(2026, 12, 15, 19, 10, 0, tzinfo=timezone.utc)
    )

    # 1) ملف تالف / غير ZIP
    with pytest.raises(ReportValidationError):
        validate_official_docx(b"not-a-docx-zip", ctx, branding=branding, report_id="rep-tamper")

    # 2) تغيير قيمة خلية داخل document.xml
    altered_value = _tamper_docx_part(
        valid_bytes,
        "word/document.xml",
        lambda b: b.replace(b"12500.0075", b"12500.0100"),
    )
    with pytest.raises(ReportValidationError):
        validate_official_docx(altered_value, ctx, branding=branding, report_id="rep-tamper")

    # 3) حذف صف من الجدول داخل document.xml
    deleted_row = _tamper_docx_part(
        valid_bytes,
        "word/document.xml",
        lambda b: b.replace(b"300.0000", b""),
    )
    with pytest.raises(ReportValidationError):
        validate_official_docx(deleted_row, ctx, branding=branding, report_id="rep-tamper")

    # 4) إزالة w:bidiVisual من الجدول
    no_bidi_tbl = _tamper_docx_part(
        valid_bytes,
        "word/document.xml",
        lambda b: b.replace(b"w:bidiVisual", b"w:tblCaption"),
    )
    with pytest.raises(ReportValidationError):
        validate_official_docx(no_bidi_tbl, ctx, branding=branding, report_id="rep-tamper")

    # 5) إزالة حقل PAGE من التذييل
    no_page = _tamper_docx_part(
        valid_bytes,
        "word/footer1.xml",
        lambda b: b.replace(b" PAGE ", b" AUTHOR "),
    )
    with pytest.raises(ReportValidationError):
        validate_official_docx(no_page, ctx, branding=branding, report_id="rep-tamper")

    # 6) وجود بقايا وسم قالب {{...}}
    leftover_tag = _tamper_docx_part(
        valid_bytes,
        "word/document.xml",
        lambda b: b.replace(b"300.0000", b"{{MISSING}}"),
    )
    with pytest.raises(ReportValidationError):
        validate_official_docx(leftover_tag, ctx, branding=branding, report_id="rep-tamper")

    # 7) حقن ارتباط خارجي في rels
    ext_rels = _tamper_docx_part(
        valid_bytes,
        "word/_rels/document.xml.rels",
        lambda b: b.replace(
            b"</Relationships>",
            b'<Relationship Id="rId999" '
            b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
            b'Target="https://evil.example/leak" TargetMode="External"/></Relationships>',
        ),
    )
    with pytest.raises(ReportValidationError):
        validate_official_docx(ext_rels, ctx, branding=branding, report_id="rep-tamper")

    # 8) تمرير شعار مع حذف word/media/
    from app.services.reports import ReportBranding

    b_logo = ReportBranding(
        institution_name=branding.institution_name,
        report_subtitle=branding.report_subtitle,
        approval_footer=branding.approval_footer,
        placeholder_notice=branding.placeholder_notice,
        logo_bytes=_TINY_TEST_PNG,
        is_placeholder=True,
    )
    with_logo = build_official_docx(
        ctx, b_logo, "rep-logo", datetime(2026, 12, 15, 19, 10, 0, tzinfo=timezone.utc)
    )
    missing_media = _delete_docx_part(with_logo, "word/media/")
    with pytest.raises(ReportValidationError):
        validate_official_docx(missing_media, ctx, branding=b_logo, report_id="rep-logo")


# ---------------------------------------------------------------------------
# 5) المرحلة الثالثة — التخزين الآمن، الصلاحيات، العزل، ونقطة التنزيل
# ---------------------------------------------------------------------------


def _make_principal(
    *,
    user_id: str,
    tenant_id: str,
    roles: tuple[str, ...] = ("analyst",),
    allowed_views: tuple[str, ...] = (),
    session_id: str = "ses-1",
    membership_id: str = "mem-1",
):
    from app.services.auth.service import resolve_permissions
    from app.services.onboarding.governance.identity import Principal

    return Principal(
        user_id=user_id,
        tenant_id=tenant_id,
        roles=frozenset(roles),
        permissions=resolve_permissions(list(roles)),
        membership_id=membership_id,
        session_id=session_id,
        display_name="مستخدم اختباري",
        allowed_views=allowed_views,
    )


def _sample_report_state(tenant_id: str = "tenant-a", conv_id: str = "conv-1") -> dict:
    return {
        "question": "أعد تقريراً رسمياً عن الحالات التجريبية",
        "tenant_id": tenant_id,
        "conversation_id": conv_id,
        "query_results": [
            {"code": "001", "department": "علوم الحاسوب", "total": Decimal("25.50")},
            {"code": "002", "department": "الهندسة", "total": Decimal("15.00")},
        ],
    }


def _build_api_client_for_principal(principal, report_service):
    from fastapi.testclient import TestClient

    from app.main import app
    from app.services.auth import AuthService, InMemoryAuthRepository, hash_password

    class _StubAuthService(AuthService):
        """خدمة مصادقة تجريبية بجلسة حية كاملة عبر InMemoryAuthRepository.

        بوابة الوكلاء (AgentAccess/RestrictedGrantStore) تتحقق من عضوية حية
        وربطها بجلسة سارية عند كل استعلام — لهذا لا يكفي زرع العضوية يدوياً،
        بل ننشئ مستخدماً حقيقياً وندخل به دخولاً فعلياً ثم نعيد Principal
        المتوقعة من الجلسة كي تبقى هوية الاختبار متطابقة مع صاحب الجلسة.
        """

        def __init__(self, target_principal):
            super().__init__(repository=InMemoryAuthRepository(), session_ttl_minutes=60)
            self._target = target_principal
            if target_principal is not None:
                # مستخدم حقيقي بمعرّف داخلي؛ ننقل العضوية والجلسة بعد ذلك
                # إلى معرّف الـ Principal الاختبارية كي تتطابق الهوية عبر البوابة.
                self._repository.create_user(
                    email=f"{target_principal.user_id}@bayan.test",
                    password_hash=hash_password("Test1234", iterations=1000),
                    display_name="مختبر التقارير",
                    tenant_id=target_principal.tenant_id,
                )
                created_user = self._repository.find_user_by_email(
                    f"{target_principal.user_id}@bayan.test"
                )
                internal_id = created_user["user_id"]
                membership = self._repository._memberships[internal_id]
                # مطابقة معرّف العضوية مع ما يحمله الـ Principal الاختبارية
                membership["membership_id"] = target_principal.membership_id
                membership_id = target_principal.membership_id
                # نقل العضوية إلى معرّف الـ Principal (تفرد العضوية النشطة)
                self._repository._memberships[target_principal.user_id] = membership
                del self._repository._memberships[internal_id]
                membership.update(
                    user_id=target_principal.user_id,
                    roles=list(target_principal.roles),
                    allowed_views=list(target_principal.allowed_views or ()),
                )
                self._repository._users[target_principal.user_id] = created_user
                del self._repository._users[internal_id]
                # جلسة حية يحمل معرّفَها الـ Principal نفسه (تطلبها require_live)
                created = self._repository.create_session(
                    user_id=target_principal.user_id,
                    tenant_id=target_principal.tenant_id,
                    ttl_minutes=60,
                    membership_id=membership_id,
                )
                self._repository._sessions[created["token"]]["session_id"] = (
                    target_principal.session_id
                )

        def validate_token(self, token: str):
            if token == "valid-token":
                return self._target
            return None

    app.state.auth_service = _StubAuthService(principal)
    app.state.report_service = report_service
    client = TestClient(app)
    if principal is not None:
        client.headers.update({"Authorization": "Bearer valid-token"})
    return client


def test_phase3_service_save_retrieve_and_byte_integrity():
    from io import BytesIO

    from docx import Document

    from app.schemas.chat import ReportArtifact
    from app.services.reports import (
        InMemoryReportRepository,
        ReportService,
    )

    repo = InMemoryReportRepository()
    fixed_now = datetime(2026, 12, 15, 20, 0, 0, tzinfo=timezone.utc)
    service = ReportService(
        repository=repo,
        clock=lambda: fixed_now,
        id_generator=lambda: "85ea7acd-0c73-4d64-b30d-b97334c13c6b",
    )
    owner_a = _make_principal(user_id="usr-a1", tenant_id="tenant-a", roles=("owner",))

    artifact = service.create_and_store_report(
        _sample_report_state("tenant-a"), principal=owner_a
    )
    assert isinstance(artifact, ReportArtifact)
    assert artifact.report_id == "85ea7acd-0c73-4d64-b30d-b97334c13c6b"
    assert artifact.format == "docx"
    assert (
        artifact.download_url
        == "/api/v1/reports/85ea7acd-0c73-4d64-b30d-b97334c13c6b/download"
    )
    assert "token" not in artifact.download_url

    stored = service.get_authorized_report(
        principal=owner_a, report_id=artifact.report_id
    )
    assert stored.metadata.owner_user_id == "usr-a1"
    assert stored.metadata.tenant_id == "tenant-a"
    assert stored.metadata.content_size == len(stored.content)
    doc = Document(BytesIO(stored.content))
    assert len(doc.tables) >= 2


def test_phase3_failures_never_save_or_return_artifact(monkeypatch):
    from app.services.reports import (
        InMemoryReportRepository,
        ReportAuthorizationError,
        ReportService,
        ReportServiceError,
        ReportSizeLimitError,
        ReportValidationError,
    )

    owner = _make_principal(user_id="usr-a1", tenant_id="tenant-a", roles=("owner",))
    state = _sample_report_state("tenant-a")

    # 1) فشل بناء DOCX
    repo1 = InMemoryReportRepository()
    svc1 = ReportService(repository=repo1)
    monkeypatch.setattr(
        "app.services.reports.service.build_official_docx",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("build_boom")),
    )
    with pytest.raises(RuntimeError):
        svc1.create_and_store_report(state, principal=owner)
    assert repo1._records == {}

    # 2) فشل المدقق
    monkeypatch.undo()
    repo2 = InMemoryReportRepository()
    svc2 = ReportService(repository=repo2)
    monkeypatch.setattr(
        "app.services.reports.service.validate_official_docx",
        lambda *a, **kw: (_ for _ in ()).throw(
            ReportValidationError("tampered", "فشل التحقق")
        ),
    )
    with pytest.raises(ReportValidationError):
        svc2.create_and_store_report(state, principal=owner)
    assert repo2._records == {}

    # 3) فشل التخزين لا يُرجع ReportArtifact ولا يسرب تفاصيل داخلية
    monkeypatch.undo()

    class _FailingRepo(InMemoryReportRepository):
        def save_report(self, *, metadata, content):
            raise OSError("pg_secret_host=10.0.0.99 connection refused")

    svc3 = ReportService(repository=_FailingRepo())
    with pytest.raises(ReportServiceError) as exc_store:
        svc3.create_and_store_report(state, principal=owner)
    assert exc_store.value.status_code == 503
    assert "10.0.0.99" not in exc_store.value.message

    # 4) تجاوز الحد الأقصى للحجم قبل الحفظ
    repo4 = InMemoryReportRepository()
    svc4 = ReportService(repository=repo4, max_bytes=128)
    with pytest.raises(ReportSizeLimitError) as exc_size:
        svc4.create_and_store_report(state, principal=owner)
    assert exc_size.value.status_code == 413
    assert repo4._records == {}

    # 5) غياب Principal موثقة أو هوية ناقصة -> 401 Fail-Closed
    with pytest.raises(ReportAuthorizationError) as exc_no_auth:
        svc4.create_and_store_report(state, principal=None)
    assert exc_no_auth.value.status_code == 401

    incomplete = _make_principal(
        user_id="usr-x", tenant_id="tenant-a", roles=("owner",), session_id=""
    )
    with pytest.raises(ReportAuthorizationError) as exc_inc:
        svc4.create_and_store_report(state, principal=incomplete)
    assert exc_inc.value.status_code == 401

    # 6) تناقض tenant_id بين الطلب والـ Principal -> 403
    with pytest.raises(ReportAuthorizationError) as exc_tenant:
        svc4.create_and_store_report(_sample_report_state("tenant-b"), principal=owner)
    assert exc_tenant.value.status_code == 403


def test_phase3_expiry_ttl_and_purge_behavior():
    from app.services.reports import (
        InMemoryReportRepository,
        ReportNotFoundError,
        ReportService,
    )

    clock_box = [datetime(2026, 12, 15, 20, 0, 0, tzinfo=timezone.utc)]
    repo = InMemoryReportRepository()
    service = ReportService(
        repository=repo,
        ttl_seconds=3600,
        clock=lambda: clock_box[0],
    )
    owner = _make_principal(user_id="usr-a1", tenant_id="tenant-a", roles=("analyst",))
    artifact = service.create_and_store_report(
        _sample_report_state("tenant-a"), principal=owner
    )

    # قبل الانتهاء -> صالح
    assert service.get_authorized_report(principal=owner, report_id=artifact.report_id)

    # بعد انتهاء TTL -> 404 غير قابل للتنزيل ويحذفه purge_expired_reports
    clock_box[0] = clock_box[0] + timedelta(seconds=3601)
    with pytest.raises(ReportNotFoundError):
        service.get_authorized_report(principal=owner, report_id=artifact.report_id)
    assert service.purge_expired_reports() == 1
    assert repo._records == {}


def test_phase3_http_download_rbac_isolation_and_security_headers():
    from app.services.reports import (
        DOCX_MIME_TYPE,
        InMemoryReportRepository,
        ReportService,
    )

    clock_box = [datetime(2026, 12, 15, 21, 0, 0, tzinfo=timezone.utc)]
    repo = InMemoryReportRepository()
    service = ReportService(repository=repo, ttl_seconds=3600, clock=lambda: clock_box[0])

    owner_a1 = _make_principal(
        user_id="usr-a1",
        tenant_id="tenant-a",
        roles=("analyst",),
        allowed_views=("v_student_profile",),
    )
    owner_a2 = _make_principal(
        user_id="usr-a2",
        tenant_id="tenant-a",
        roles=("owner",),
    )
    viewer_a = _make_principal(user_id="usr-v1", tenant_id="tenant-a", roles=("viewer",))
    owner_b = _make_principal(user_id="usr-b1", tenant_id="tenant-b", roles=("owner",))

    artifact = service.create_and_store_report(
        _sample_report_state("tenant-a", conv_id="conv-legit"),
        principal=owner_a1,
    )

    # 1) بدون مصادقة -> 401
    with _build_api_client_for_principal(None, service) as anon_client:
        r_anon = anon_client.get(artifact.download_url)
        assert r_anon.status_code == 401

    # 2) viewer بدون conversations.export -> 403
    with _build_api_client_for_principal(viewer_a, service) as viewer_client:
        r_viewer = viewer_client.get(artifact.download_url)
        assert r_viewer.status_code == 403

    # 3) مستأجر B -> 404 دون كشف وجود التقرير
    with _build_api_client_for_principal(owner_b, service) as client_b:
        r_b = client_b.get(artifact.download_url)
        assert r_b.status_code == 404
        assert "tenant-a" not in r_b.text

    # 4) مستخدم آخر داخل المؤسسة نفسها (حتى لو owner) -> 404 (ملكية المنشئ فقط افتراضياً)
    with _build_api_client_for_principal(owner_a2, service) as client_a2:
        r_a2 = client_a2.get(artifact.download_url)
        assert r_a2.status_code == 404

    # 5) تزوير conversation_id عبر مستخدم آخر في المؤسسة لا يمنح ملكية التقرير
    with _build_api_client_for_principal(owner_a2, service) as client_a2_forge:
        r_forge = client_a2_forge.get(
            f"{artifact.download_url}?conversation_id=conv-legit&user_id=usr-a1"
        )
        assert r_forge.status_code == 404

    # 6) المنشئ المخول -> 200 مع MIME والترويسات الأمنية
    with _build_api_client_for_principal(owner_a1, service) as client_a1:
        r_ok = client_a1.get(artifact.download_url)
        assert r_ok.status_code == 200
        assert r_ok.headers["content-type"].startswith(DOCX_MIME_TYPE)
        assert r_ok.headers["content-disposition"].startswith("attachment;")
        assert r_ok.headers["cache-control"] == "private, no-store"
        assert r_ok.headers["x-content-type-options"] == "nosniff"
        assert r_ok.content[:2] == b"PK"

        # 7) معرف غير صالح أو محاولة Path Traversal -> 404
        assert client_a1.get("/api/v1/reports/not-a-uuid/download").status_code == 404
        assert client_a1.get("/api/v1/reports/..%2F..%2Fetc%2Fpasswd/download").status_code == 404

    # 8) تغير صلاحيات المستخدم بعد الإنشاء (فقدان التصدير -> 403؛ تضييق المشاهد -> 404)
    demoted = _make_principal(user_id="usr-a1", tenant_id="tenant-a", roles=("viewer",))
    with _build_api_client_for_principal(demoted, service) as demoted_client:
        assert demoted_client.get(artifact.download_url).status_code == 403

    narrowed = _make_principal(
        user_id="usr-a1",
        tenant_id="tenant-a",
        roles=("analyst",),
        allowed_views=("v_other_view",),
    )
    with _build_api_client_for_principal(narrowed, service) as narrowed_client:
        assert narrowed_client.get(artifact.download_url).status_code == 404

    # 9) انتهاء الصلاحية عبر HTTP -> 404
    clock_box[0] = clock_box[0] + timedelta(seconds=3601)
    with _build_api_client_for_principal(owner_a1, service) as expired_client:
        assert expired_client.get(artifact.download_url).status_code == 404


def test_phase3_unsafe_filename_sanitization_and_postgres_contract_parity():
    from app.services.reports import (
        DOCX_MIME_TYPE,
        InMemoryReportRepository,
        PostgresReportRepository,
        StoredReportMetadata,
        sanitize_download_filename,
    )

    # 1) تطهير اسم الملف من Path Traversal وCR/LF
    unsafe = "../../secret\r\nX-Evil: 1/report<name>.txt"
    safe = sanitize_download_filename(unsafe, fallback_id="85ea7acd")
    assert "/" not in safe and "\\" not in safe and ".." not in safe
    assert "\r" not in safe and "\n" not in safe
    assert safe.endswith(".docx")

    # 2) فحص استعلامات PostgresReportRepository بمعاملات SQL وعزل tenant + expires_at
    executed_queries: list[tuple[str, tuple]] = []
    now = datetime(2026, 12, 15, 22, 0, 0, tzinfo=timezone.utc)
    meta = StoredReportMetadata(
        report_id="85ea7acd-0c73-4d64-b30d-b97334c13c6b",
        tenant_id="tenant-pg",
        owner_user_id="usr-pg",
        conversation_id="conv-pg",
        title="تقرير اختباري",
        filename="report-85ea7acd.docx",
        format="docx",
        content_type=DOCX_MIME_TYPE,
        content_size=4,
        created_at=now,
        expires_at=now + timedelta(hours=1),
        access_scope=("v_program_stats",),
    )

    class _FakeCursor:
        def __init__(self):
            self.rowcount = 1
            self._last_row = None

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, sql, params=()):
            executed_queries.append((str(sql), tuple(params)))
            if "SELECT report_id" in sql:
                self._last_row = (
                    meta.report_id,
                    meta.tenant_id,
                    meta.owner_user_id,
                    meta.conversation_id,
                    meta.title,
                    meta.filename,
                    meta.format,
                    meta.content_type,
                    meta.content_size,
                    ["v_program_stats"],
                    meta.created_at,
                    meta.expires_at,
                    b"PK\x03\x04",
                )

        def fetchone(self):
            return self._last_row

    class _FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def cursor(self):
            return _FakeCursor()

        def commit(self):
            pass

    pg_repo = PostgresReportRepository(
        database_url="postgresql://bayan:bayan@localhost:5432/bayan",
        connect_fn=lambda dsn: _FakeConn(),
    )
    mem_repo = InMemoryReportRepository()

    pg_repo.save_report(metadata=meta, content=b"PK\x03\x04")
    mem_repo.save_report(metadata=meta, content=b"PK\x03\x04")

    pg_got = pg_repo.get_report(tenant_id="tenant-pg", report_id=meta.report_id, now=now)
    mem_got = mem_repo.get_report(tenant_id="tenant-pg", report_id=meta.report_id, now=now)
    assert pg_got is not None and mem_got is not None
    assert pg_got.metadata == mem_got.metadata
    assert pg_got.content == mem_got.content
    assert any(
        "WHERE report_id = %s AND tenant_id = %s AND expires_at > %s" in q
        for q, _ in executed_queries
    )

    assert pg_repo.purge_expired(now=now + timedelta(hours=2)) == 1
    assert mem_repo.purge_expired(now=now + timedelta(hours=2)) == 1


def test_phase3_concurrent_requests_isolation():
    from concurrent.futures import ThreadPoolExecutor

    from app.services.reports import InMemoryReportRepository, ReportService

    repo = InMemoryReportRepository()
    service = ReportService(repository=repo)

    def _run_user(idx: int) -> tuple[str, str]:
        tenant = f"tenant-{idx % 3}"
        user = f"usr-{idx}"
        principal = _make_principal(user_id=user, tenant_id=tenant, roles=("analyst",))
        artifact = service.create_and_store_report(
            _sample_report_state(tenant, conv_id=f"conv-{idx}"), principal=principal
        )
        stored = service.get_authorized_report(
            principal=principal, report_id=artifact.report_id
        )
        assert stored.metadata.owner_user_id == user
        assert stored.metadata.tenant_id == tenant
        return artifact.report_id, user

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_run_user, range(12)))
    assert len({rid for rid, _ in results}) == 12


# ---------------------------------------------------------------------------
# 6) المرحلة الرابعة — دمج reporter_agent ومساري REST وSSE
# ---------------------------------------------------------------------------


def test_phase4_reporter_agent_preserves_normal_answers_and_fails_closed_without_principal(
    monkeypatch,
):
    from app.agents import reporter_agent
    from app.services.reports import InMemoryReportRepository, ReportService

    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setattr(
        reporter_agent,
        "get_report_service",
        lambda: ReportService(repository=InMemoryReportRepository()),
    )

    # 1) سؤال عادي -> يحافظ على إجابة Sprint 2 ولا يولّد report
    normal_out = reporter_agent.reporter_agent_node(
        {
            "question": "كم عدد الطلاب في الكلية؟",
            "tenant_id": "tenant-a",
            "query_results": [{"college": "الهندسة", "count": 120}],
            "answer": "يبلغ عدد الطلاب 120 طالباً.",
        }
    )
    assert "report" not in normal_out
    assert "120" in normal_out["answer"]
    assert normal_out["agent_trace"][0]["status"] == "done"

    # 2) نفي صريح -> لا يولّد report
    neg_out = reporter_agent.reporter_agent_node(
        {
            "question": "لا تنشئ تقريراً رسمياً، اعرض النتيجة فقط",
            "tenant_id": "tenant-a",
            "query_results": [{"college": "الهندسة", "count": 120}],
        }
    )
    assert "report" not in neg_out

    # 3) طلب تقرير رسمي دون ربط Principal -> رفض آمن Fail-Closed
    no_principal_out = reporter_agent.reporter_agent_node(
        {
            "question": "أعد تقريراً رسمياً بصيغة Word عن الطلاب",
            "tenant_id": "tenant-a",
            "query_results": [{"college": "الهندسة", "count": 120}],
        }
    )
    assert "report" not in no_principal_out
    assert no_principal_out["agent_trace"][0]["status"] == "failed"


def test_phase4_reporter_agent_mock_and_live_constrained_preamble(monkeypatch):
    from types import SimpleNamespace

    from app.agents import reporter_agent
    from app.core.config import Settings
    from app.schemas.chat import ReportArtifact
    from app.services.reports import (
        InMemoryReportRepository,
        ReportService,
        bind_report_principal,
    )

    repo = InMemoryReportRepository()
    svc = ReportService(repository=repo)
    monkeypatch.setattr(reporter_agent, "get_report_service", lambda: svc)

    principal = _make_principal(user_id="usr-rep-1", tenant_id="tenant-a", roles=("analyst",))
    state = {
        "question": "أعد تقريراً رسمياً بصيغة Word عن الطلاب",
        "tenant_id": "tenant-a",
        "conversation_id": "conv-rep-1",
        "query_results": [{"college": "الهندسة", "count": 120}],
    }

    # 1) وضع mock حتمي لا يتصل بـ LLM
    monkeypatch.setattr(
        reporter_agent,
        "get_settings",
        lambda: Settings(llm_provider="mock", _env_file=None),
    )
    monkeypatch.setattr(
        reporter_agent,
        "get_llm",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("mock must not call LLM")),
    )
    with bind_report_principal(principal):
        mock_out = reporter_agent.reporter_agent_node(state)
    artifact = ReportArtifact.model_validate(mock_out["report"])
    assert artifact.format == "docx"
    assert mock_out["agent_trace"][0]["status"] == "done"

    # 2) وضع live: يتحقق من استدعاء get_llm("reporter") لا "reporter_agent"
    #    وأن الديباجة مقيدة بالقائمة المعتمدة دون إرسال صفوف بيانات للنموذج
    seen_roles: list[str] = []
    seen_prompts: list[str] = []

    class _FakeLLM:
        def __init__(self, reply: str):
            self._reply = reply

        def invoke(self, prompt: str):
            seen_prompts.append(prompt)
            return SimpleNamespace(content=self._reply)

    def _fake_get_llm(role: str):
        seen_roles.append(role)
        return _FakeLLM("1")

    monkeypatch.setattr(
        reporter_agent,
        "get_settings",
        lambda: Settings(llm_provider="openai", _env_file=None),
    )
    monkeypatch.setattr(reporter_agent, "get_llm", _fake_get_llm)

    with bind_report_principal(principal):
        live_out = reporter_agent.reporter_agent_node(state)
    assert seen_roles == ["reporter"]
    assert "120" not in seen_prompts[0]
    assert "report" in live_out

    # 3) ارتداد آمن عند محاولة النموذج إرجاع نص خارج القائمة المعتمدة
    monkeypatch.setattr(
        reporter_agent,
        "get_llm",
        lambda role: _FakeLLM("يوجد 999999 طالب مختلق!"),
    )
    with bind_report_principal(principal):
        fallback_out = reporter_agent.reporter_agent_node(state)
    assert "999999" not in fallback_out["answer"]
    assert "report" in fallback_out


def test_phase4_rest_and_sse_with_real_graph_and_bounded_sql_boundary(monkeypatch):
    import json
    from io import BytesIO

    from docx import Document

    from app.agents import reporter_agent, sql_agent
    from app.agents.graph import bayan_graph
    from app.api.v1.endpoints import chat as chat_ep
    from app.api.v1.endpoints import stream as stream_ep
    from app.services.reports import (
        InMemoryReportRepository,
        ReportService,
    )

    monkeypatch.setenv("LLM_PROVIDER", "mock")
    # بوابة الوكلاء (AgentAccess) تعمل على كتالوج static_v1 لمستأجر الاختبار —
    # بلاها يرفض configured_source كل استعلام لأن tenant-a ليس مستأجر النشر.
    monkeypatch.setenv("CATALOG_SOURCE", "static_v1")
    monkeypatch.setenv("CATALOG_TENANT_ID", "tenant-a")
    from app.core.config import get_settings

    get_settings.cache_clear()
    repo = InMemoryReportRepository()
    svc = ReportService(repository=repo)
    monkeypatch.setattr(reporter_agent, "get_report_service", lambda: svc)

    # استبدال حد تنفيذ SQL الخارجي فقط مع إبقاء المخطط الحقيقي bayan_graph وreporter_agent.
    # بوابة الوكلاء (QueryGateway) تقرأ عبر gateway._read لا عبر execute_readonly،
    # لذا نستبدل نقطة القراءة الفعلية داخل البوابة بنتائج حتمية بلا قاعدة بيانات.
    from app.services.auth.security import gateway as _gateway

    monkeypatch.setattr(
        sql_agent,
        "execute_readonly",
        lambda sql: ([{"program": "علوم الحاسوب", "students_count": 42}], 0.01),
    )

    def _fake_read(source, plan):
        return _gateway.ReleasedQuery(
            rows=[{"program": "علوم الحاسوب", "students_count": 42}],
            truncated=False,
            preview=getattr(plan, "sql", "") or "",
            report_scope=None,
        )

    monkeypatch.setattr(_gateway, "_read", _fake_read)

    principal = _make_principal(
        user_id="usr-e2e",
        tenant_id="tenant-a",
        roles=("analyst",),
        allowed_views=("v_student_profile",),
    )

    # محاكاة تمرير Principal الموثقة عبر LangGraph RunnableConfig عند حدود REST/SSE
    class _PrincipalBoundGraph:
        def _with_principal(self, config):
            cfg = dict(config or {})
            configurable = dict(cfg.get("configurable") or {})
            configurable["report_principal"] = principal
            cfg["configurable"] = configurable
            return cfg

        def invoke(self, initial_state, config=None):
            return bayan_graph.invoke(initial_state, config=self._with_principal(config))

        def stream(self, initial_state, config=None):
            yield from bayan_graph.stream(
                initial_state, config=self._with_principal(config)
            )

    monkeypatch.setattr(chat_ep, "bayan_graph", _PrincipalBoundGraph())
    monkeypatch.setattr(stream_ep, "bayan_graph", _PrincipalBoundGraph())

    with _build_api_client_for_principal(principal, svc) as client:
        # 1) REST /api/v1/chat
        rest_resp = client.post(
            "/api/v1/chat",
            json={"question": "أعد تقريراً رسمياً بصيغة Word عن أعداد الطلاب"},
        )
        assert rest_resp.status_code == 200
        rest_body = rest_resp.json()
        assert rest_body["report"] is not None
        dl_url = rest_body["report"]["download_url"]
        dl_resp = client.get(dl_url)
        assert dl_resp.status_code == 200
        doc = Document(BytesIO(dl_resp.content))
        assert any("42" in c.text for t in doc.tables for r in t.rows for c in r.cells)

        # 2) SSE /api/v1/chat/stream
        with client.stream(
            "POST",
            "/api/v1/chat/stream",
            json={"question": "أعد تقريراً رسمياً بصيغة Word عن أعداد الطلاب"},
        ) as sse_resp:
            assert sse_resp.status_code == 200
            raw = "".join(sse_resp.iter_text())

        frames = []
        for block in raw.split("\n\n"):
            block = block.strip()
            if not block:
                continue
            ev, payload = None, {}
            for line in block.split("\n"):
                if line.startswith("event: "):
                    ev = line[7:].strip()
                elif line.startswith("data: "):
                    payload = json.loads(line[6:])
            if ev:
                frames.append((ev, payload))

        assert frames[0][0] == "meta"
        assert frames[-1][0] == "final"
        final_report = frames[-1][1]["report"]
        assert final_report is not None
        assert client.get(final_report["download_url"]).status_code == 200





def test_phase5_multi_format_xlsx_and_printable_html_export():
    from io import BytesIO

    from openpyxl import load_workbook

    from app.services.reports import (
        InMemoryReportRepository,
        ReportService,
    )
    from app.services.reports.exporters import XLSX_MIME_TYPE

    principal = _make_principal(user_id="usr-exp-1", tenant_id="tenant-a", roles=("analyst",))
    service = ReportService(repository=InMemoryReportRepository())
    artifact = service.create_and_store_report(
        {
            "question": "أعد تقريراً رسمياً عن عدد الطلاب",
            "tenant_id": "tenant-a",
            "query_results": [{"البرنامج": "علوم الحاسوب", "العدد": 42}],
            "sql_query": "SELECT program, count FROM stats",
            "agent_trace": [
                {
                    "agent": "sql_agent",
                    "status": "done",
                    "sql": "SELECT program, count FROM stats",
                    "rows_count": 1,
                }
            ],
        },
        principal=principal,
    )

    with _build_api_client_for_principal(principal, service) as client:
        pdf_resp = client.get(f"{artifact.download_url}?format=pdf")
        assert pdf_resp.status_code == 200
        assert "application/pdf" in pdf_resp.headers["content-type"]
        assert ".pdf" in pdf_resp.headers["content-disposition"]
        assert "attachment" in pdf_resp.headers["content-disposition"]
        assert pdf_resp.content.startswith(b"%PDF-")

        xlsx_resp = client.get(f"{artifact.download_url}?format=xlsx")
        assert xlsx_resp.status_code == 200
        assert XLSX_MIME_TYPE in xlsx_resp.headers["content-type"]
        assert ".xlsx" in xlsx_resp.headers["content-disposition"]
        wb = load_workbook(BytesIO(xlsx_resp.content))
        assert wb.active.views.sheetView[0].rightToLeft is True
        all_values = []
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            assert ws.views.sheetView[0].rightToLeft is True
            all_values.extend(
                cell.value
                for row in ws.iter_rows()
                for cell in row
                if cell.value is not None
            )
        assert "علوم الحاسوب" in all_values
        assert 42 in all_values

        html_resp = client.get(f"{artifact.download_url}?format=html")
        assert html_resp.status_code == 200
        assert "text/html" in html_resp.headers["content-type"]
        assert "default-src 'none'" in html_resp.headers["content-security-policy"]
        body = html_resp.text
        assert 'dir="rtl"' in body
        assert "علوم الحاسوب" in body
        assert "42" in body
        assert "<script" not in body.lower()

        bad_resp = client.get(f"{artifact.download_url}?format=csv")
        assert bad_resp.status_code == 400
        assert bad_resp.json()["detail"]["code"] == "unsupported_format"
