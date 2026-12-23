"""بناء سياق التقرير الرسمي الموثق من AgentState الحالي دون اختلاق أو إعادة حساب.

المسؤولية:
  - التحقق من صحة الحقول الواردة في `AgentState` دون تعديل المدخلات في مكانها.
  - إنتاج `ReportContext` غير قابل للتعديل كلياً (حقول ومجموعات مجمدة بالكامل).
  - استهلاك `query_results` الخام مباشرة (لا `TablePayload` المقصوص عند 50 صفاً
    والذي يحوّل `Decimal` إلى `float`).
  - توحيد أعمدة الصفوف غير المتجانسة بترتيب ظهور ثابت دون إسقاط أي عمود أو خلية.
  - التمييز الصريح بين: خطأ الوكلاء، الاستعلام غير المنفذ، وغياب الأدلة،
    واستعلام SQL ناجح أعاد صفراً من الصفوف.
  - عدم تسريب الحقول الداخلية (`sql_query`, `history`, `allowed_views`, `tenant_id`)
    إلى متن التقرير المنشور.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from pydantic import ValidationError

from app.schemas.chat import AnalysisPayload, ChartPayload, CitationItem, OutlierItem
from app.services.reports.formatting import (
    INVALID_NUMBER_DISPLAY,
    MISSING_DISPLAY,
    format_score,
    format_value_checked,
    sanitize_text_checked,
)

DEFAULT_REPORT_MAX_ROWS = 1000
_MAX_TITLE_LEN = 120
_BLOCKED_ROUTES = frozenset({"refusal", "supervisor"})

# إزالة بادئات الأمر الشائعة عند اشتقاق عنوان التقرير المحافظ من السؤال
_TITLE_COMMAND_PREFIX_RE = re.compile(
    r"^\s*(?:من\s+فضلك|لو\s+سمحت|فضلاً|أرجو|نرجو)?\s*"
    r"(?:أنشئ|انشئ|أعد|اعد|جهّز|جهز|اكتب|صدّر|صدر|أصدر|اصدر)\s+"
    r"(?:لي\s+)?(?:تقريراً?\s+رسمياً?|تقرير\s+رسمي|تقريراً?|تقرير|مستنداً?\s+رسمياً?|"
    r"مستنداً?\s+إدارياً?|ملف\s+word|ملف\s+وورد)\s*"
    r"(?:بصيغة\s+(?:word|وورد|docx)\s*)?(?:عن|حول|بشأن|لـ)?\s*",
    re.IGNORECASE,
)


class ReportContextError(RuntimeError):
    """خطأ منضبط عند تعذر تجهيز سياق صالح للتقرير الرسمي."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class ReportDataInsufficientError(ReportContextError):
    """خطأ منضبط عند غياب الأدلة الكافية أو فشل المسار قبل التقرير."""


@dataclass(frozen=True)
class ReportTable:
    """جدول بيانات التقرير المستخرج من `query_results` الخام."""

    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    row_count: int
    truncated: bool


@dataclass(frozen=True)
class ReportOutlier:
    """عنصر قيمة شاذة محفوظة كما وردت من وكيل المحلل."""

    row_label: str
    column: str
    value: str
    score: str | None
    reason: str


@dataclass(frozen=True)
class ReportAnalysis:
    """مخرجات التحليل الموثقة كما وردت دون إعادة حساب."""

    summary: str
    metrics: tuple[tuple[str, str], ...]
    outliers: tuple[ReportOutlier, ...]
    trend: str | None


@dataclass(frozen=True)
class ReportChart:
    """مواصفة الرسم البياني المحفوظة بترتيبها الأصلي."""

    chart_type: str
    title: str
    x_label: str
    y_label: str
    labels: tuple[str, ...]
    values: tuple[str, ...]
    series_name: str


@dataclass(frozen=True)
class ReportCitation:
    """مرجع لائحي موثق كما ورد من وكيل الاسترجاع."""

    doc_id: str
    doc_title: str
    section: str | None
    page: int | None
    excerpt: str
    score: str | None


@dataclass(frozen=True)
class ReportContext:
    """السياق النهائي المصادق وغير القابل للتعديل لبناء مستند التقرير الرسمي."""

    title: str
    question: str
    tenant_id: str
    conversation_id: str
    allowed_views: tuple[str, ...] | None
    executive_summary_seed: str
    table: ReportTable | None
    has_zero_row_query_result: bool
    rows_truncated: bool
    truncation_notice: str | None
    partial_error_notice: str | None
    sanitization_notice: str | None
    analysis: ReportAnalysis | None
    chart: ReportChart | None
    citations: tuple[ReportCitation, ...]
    policy_context: str
    route: str
    route_plan: tuple[str, ...]


def derive_report_title(question: str) -> str:
    """اشتقاق عنوان عربي محافظ من سؤال المستخدم دون اختراع جهة أو أرقام."""
    clean, _ = sanitize_text_checked(question or "")
    clean = clean.strip()
    if not clean:
        return "تقرير رسمي"
    stripped = _TITLE_COMMAND_PREFIX_RE.sub("", clean).strip(" :؟?!.،")
    candidate = stripped if len(stripped) >= 4 else clean.strip(" :؟?!.،")
    if not candidate:
        return "تقرير رسمي"
    if len(candidate) > _MAX_TITLE_LEN:
        candidate = candidate[:_MAX_TITLE_LEN].rstrip() + "…"
    if not candidate.startswith("تقرير"):
        return f"تقرير: {candidate}"
    return candidate


def _build_table(
    raw_results: Any,
    *,
    rows_truncated: bool,
    max_rows: int,
) -> tuple[ReportTable | None, bool]:
    if raw_results is None:
        return None, False
    if not isinstance(raw_results, list):
        raise ReportContextError("invalid_query_results", "صيغة نتائج الاستعلام غير صالحة للتقرير.")
    if len(raw_results) == 0:
        return None, False
    if len(raw_results) > max_rows:
        raise ReportContextError(
            "row_limit_exceeded",
            f"عدد الصفوف ({len(raw_results)}) يتجاوز الحد الأقصى المسموح للتقرير ({max_rows}).",
        )

    sanitized_any = False
    ordered_columns: list[str] = []
    seen_columns: set[str] = set()
    validated_rows: list[Mapping[str, Any]] = []

    for row in raw_results:
        if not isinstance(row, Mapping):
            raise ReportContextError(
                "invalid_query_row", "أحد صفوف نتائج الاستعلام لا يطابق الصيغة الجدولية."
            )
        validated_rows.append(row)
        for key in row.keys():
            col_name, changed = sanitize_text_checked(key)
            sanitized_any = sanitized_any or changed
            if col_name not in seen_columns:
                seen_columns.add(col_name)
                ordered_columns.append(col_name)

    formatted_rows: list[tuple[str, ...]] = []
    for row in validated_rows:
        row_lookup: dict[str, Any] = {}
        for k, v in row.items():
            clean_key, changed = sanitize_text_checked(k)
            sanitized_any = sanitized_any or changed
            row_lookup[clean_key] = v
        cells: list[str] = []
        for col in ordered_columns:
            cell_text, cell_changed = format_value_checked(row_lookup.get(col))
            sanitized_any = sanitized_any or cell_changed
            cells.append(cell_text)
        formatted_rows.append(tuple(cells))

    return (
        ReportTable(
            columns=tuple(ordered_columns),
            rows=tuple(formatted_rows),
            row_count=len(formatted_rows),
            truncated=rows_truncated,
        ),
        sanitized_any,
    )


def _normalize_metrics_for_validation(
    raw_metrics: Any,
) -> tuple[dict[str, float | int | str], bool]:
    """تحويل القيم الخاصة قبل Pydantic لمنع تقريب Decimal أو إسقاط أي مؤشر."""
    if raw_metrics is None:
        return {}, False
    if not isinstance(raw_metrics, Mapping):
        raise ReportContextError("invalid_analysis", "صيغة مؤشرات التحليل غير صالحة.")

    sanitized_any = False
    normalized: dict[str, float | int | str] = {}
    for key, val in raw_metrics.items():
        clean_key, key_changed = sanitize_text_checked(key)
        sanitized_any = sanitized_any or key_changed
        if val is None:
            normalized[clean_key] = MISSING_DISPLAY
        elif isinstance(val, Decimal):
            normalized[clean_key] = (
                format(val, "f") if val.is_finite() else INVALID_NUMBER_DISPLAY
            )
        elif isinstance(val, bool):
            normalized[clean_key] = "نعم" if val else "لا"
        elif isinstance(val, float) and not math.isfinite(val):
            normalized[clean_key] = INVALID_NUMBER_DISPLAY
        elif isinstance(val, str):
            clean_val, val_changed = sanitize_text_checked(val)
            sanitized_any = sanitized_any or val_changed
            normalized[clean_key] = clean_val
        else:
            normalized[clean_key] = val
    return normalized, sanitized_any


def _build_analysis(raw_analysis: Any) -> tuple[ReportAnalysis | None, bool]:
    if not raw_analysis:
        return None, False
    if not isinstance(raw_analysis, Mapping):
        raise ReportContextError("invalid_analysis", "صيغة مخرجات التحليل غير صالحة.")

    raw_metrics = raw_analysis.get("metrics") or {}
    raw_outliers = raw_analysis.get("outliers") or []
    normalized_metrics, sanitized_any = _normalize_metrics_for_validation(raw_metrics)

    validation_copy = {
        "summary": raw_analysis.get("summary", ""),
        "metrics": normalized_metrics,
        "outliers": list(raw_outliers),
        "trend": raw_analysis.get("trend"),
    }
    try:
        validated = AnalysisPayload.model_validate(validation_copy)
    except ValidationError as exc:
        raise ReportContextError(
            "invalid_analysis", "مخرجات التحليل لا تطابق العقد المعتمد."
        ) from exc

    formatted_metrics_list: list[tuple[str, str]] = []
    if isinstance(raw_metrics, Mapping):
        for k, v in raw_metrics.items():
            clean_k, k_changed = sanitize_text_checked(k)
            formatted_v, v_changed = format_value_checked(v)
            sanitized_any = sanitized_any or k_changed or v_changed
            formatted_metrics_list.append((clean_k, formatted_v))

    formatted_outliers: list[ReportOutlier] = []
    for idx, validated_item in enumerate(validated.outliers):
        raw_item = raw_outliers[idx] if idx < len(raw_outliers) else {}
        if isinstance(raw_item, OutlierItem):
            raw_value = raw_item.value
            raw_score = raw_item.score
        elif isinstance(raw_item, Mapping):
            raw_value = raw_item.get("value", validated_item.value)
            raw_score = raw_item.get("score", validated_item.score)
        else:
            raw_value = validated_item.value
            raw_score = validated_item.score

        lbl, c1 = sanitize_text_checked(validated_item.row_label)
        col, c2 = sanitize_text_checked(validated_item.column)
        val_txt, c3 = format_value_checked(raw_value)
        rsn, c4 = sanitize_text_checked(validated_item.reason)
        sanitized_any = sanitized_any or c1 or c2 or c3 or c4

        formatted_outliers.append(
            ReportOutlier(
                row_label=lbl,
                column=col,
                value=val_txt,
                score=format_score(raw_score),
                reason=rsn,
            )
        )

    summary_txt, s_changed = sanitize_text_checked(validated.summary)
    trend_txt = None
    if validated.trend:
        cleaned_trend, t_changed = sanitize_text_checked(validated.trend)
        sanitized_any = sanitized_any or t_changed
        trend_txt = cleaned_trend.strip() or None
    sanitized_any = sanitized_any or s_changed

    return (
        ReportAnalysis(
            summary=summary_txt.strip(),
            metrics=tuple(formatted_metrics_list),
            outliers=tuple(formatted_outliers),
            trend=trend_txt,
        ),
        sanitized_any,
    )


def _build_chart(raw_chart: Any) -> tuple[ReportChart | None, bool]:
    if not raw_chart:
        return None, False
    # محلل Sprint 3 قد يمرر ChartPayload (نموذج pydantic) لا قاموساً خاماً —
    # نطبّعه عند حدود المحرك كي يقبل العقد المجمد شكليه معاً.
    if hasattr(raw_chart, "model_dump") and not isinstance(raw_chart, Mapping):
        raw_chart = raw_chart.model_dump()
    if not isinstance(raw_chart, Mapping):
        raise ReportContextError("invalid_chart", "صيغة الرسم البياني غير صالحة.")

    raw_values = list(raw_chart.get("values") or [])
    try:
        validated = ChartPayload.model_validate(raw_chart)
    except ValidationError as exc:
        raise ReportContextError(
            "invalid_chart", "مواصفة الرسم البياني لا تطابق العقد المعتمد."
        ) from exc

    if len(validated.labels) != len(validated.values):
        raise ReportContextError(
            "invalid_chart", "عدم تطابق بين عدد تسميات الرسم البياني وعدد قيمه."
        )

    sanitized_any = False
    clean_title, c1 = sanitize_text_checked(validated.title)
    clean_x, c2 = sanitize_text_checked(validated.x_label)
    clean_y, c3 = sanitize_text_checked(validated.y_label)
    clean_series, c4 = sanitize_text_checked(validated.series_name)
    sanitized_any = c1 or c2 or c3 or c4

    clean_labels: list[str] = []
    for label in validated.labels:
        lbl, lc = sanitize_text_checked(label)
        sanitized_any = sanitized_any or lc
        clean_labels.append(lbl)

    formatted_values: list[str] = []
    for i, v in enumerate(validated.values):
        raw_v = raw_values[i] if i < len(raw_values) else v
        val_txt, vc = format_value_checked(raw_v)
        sanitized_any = sanitized_any or vc
        formatted_values.append(val_txt)

    return (
        ReportChart(
            chart_type=validated.chart_type,
            title=clean_title.strip(),
            x_label=clean_x.strip(),
            y_label=clean_y.strip(),
            labels=tuple(clean_labels),
            values=tuple(formatted_values),
            series_name=clean_series.strip(),
        ),
        sanitized_any,
    )


def _build_citations(raw_citations: Any) -> tuple[tuple[ReportCitation, ...], bool]:
    if not raw_citations:
        return (), False
    if not isinstance(raw_citations, list):
        raise ReportContextError("invalid_citations", "صيغة قائمة المراجع غير صالحة.")

    sanitized_any = False
    items: list[ReportCitation] = []
    seen_keys: set[tuple[str, str, str | None, int | None, str]] = set()
    for raw in raw_citations:
        if isinstance(raw, CitationItem):
            validated = raw
            raw_score = raw.score
        elif isinstance(raw, Mapping):
            try:
                validated = CitationItem.model_validate(raw)
            except ValidationError as exc:
                raise ReportContextError(
                    "invalid_citations", "أحد المراجع المرفقة لا يطابق عقد CitationItem."
                ) from exc
            raw_score = raw.get("score", validated.score)
        else:
            raise ReportContextError("invalid_citations", "عنصر مرجع غير صالح.")

        section = None
        if validated.section:
            clean_sec, c_sec = sanitize_text_checked(validated.section)
            sanitized_any = sanitized_any or c_sec
            section = clean_sec.strip() or None

        doc_title, c_title = sanitize_text_checked(validated.doc_title)
        doc_id, c_id = sanitize_text_checked(validated.doc_id)
        excerpt, c_exc = sanitize_text_checked(validated.excerpt)
        sanitized_any = sanitized_any or c_title or c_id or c_exc

        doc_title = doc_title.strip()
        doc_id = doc_id.strip()
        excerpt = excerpt.strip()

        dedup_key = (doc_id, doc_title, section, validated.page, excerpt)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        items.append(
            ReportCitation(
                doc_id=doc_id,
                doc_title=doc_title,
                section=section,
                page=validated.page,
                excerpt=excerpt,
                score=format_score(raw_score),
            )
        )
    return tuple(items), sanitized_any


def _sql_query_executed(state: Mapping[str, Any], sql_query: str) -> bool:
    """اقبل النتيجة الفارغة فقط مع أثر تنفيذ SQL ناجح ومتطابق."""
    raw_results = state.get("query_results")
    if not isinstance(raw_results, list):
        return False

    sql_query = str(sql_query or "").strip()
    if not sql_query:
        return False

    trace = state.get("agent_trace")
    if not isinstance(trace, (list, tuple)):
        return False
    for entry in trace:
        if not isinstance(entry, Mapping):
            continue
        if (
            entry.get("agent") == "sql_agent"
            and entry.get("status") == "done"
            and str(entry.get("sql") or "").strip() == sql_query
            and isinstance(entry.get("rows_count"), int)
            and not isinstance(entry.get("rows_count"), bool)
            and entry.get("rows_count") == len(raw_results)
        ):
            return True
    return False


def build_report_context(
    state: Mapping[str, Any],
    *,
    max_rows: int = DEFAULT_REPORT_MAX_ROWS,
) -> ReportContext:
    """استخلاص سياق التقرير الرسمي والتحقق منه انطلاقاً من `AgentState` فقط."""
    if not isinstance(state, Mapping):
        raise ReportContextError("invalid_state", "حالة الوكلاء الممررة غير صالحة.")

    route, _ = sanitize_text_checked(state.get("route") or "")
    route = route.strip()
    if route.lower() in _BLOCKED_ROUTES:
        raise ReportDataInsufficientError(
            "blocked_route",
            "لا يمكن إعداد تقرير رسمي لمسار مرفوض أمنياً أو استشارة عامة.",
        )

    tenant_id, _ = sanitize_text_checked(state.get("tenant_id") or "")
    tenant_id = tenant_id.strip()
    if not tenant_id:
        raise ReportContextError("missing_tenant", "معرّف المؤسسة مطلوب لإعداد التقرير الرسمي.")

    question, q_changed = sanitize_text_checked(state.get("question") or "")
    question = question.strip()
    conversation_id, _ = sanitize_text_checked(state.get("conversation_id") or "")
    conversation_id = conversation_id.strip()
    raw_plan = state.get("route_plan") or []
    route_plan = tuple(
        sanitize_text_checked(step)[0].strip() for step in raw_plan if str(step).strip()
    )

    raw_allowed_views = state.get("allowed_views")
    allowed_views: tuple[str, ...] | None = None
    if raw_allowed_views is not None:
        allowed_views = tuple(
            sanitize_text_checked(v)[0].strip()
            for v in raw_allowed_views
            if str(v).strip()
        )

    error_text, _ = sanitize_text_checked(state.get("error") or "")
    error_text = error_text.strip()
    sql_query, _ = sanitize_text_checked(state.get("sql_query") or "")
    sql_query = sql_query.strip()
    rows_truncated = bool(state.get("rows_truncated"))
    policy_context, p_changed = sanitize_text_checked(state.get("policy_context") or "")
    policy_context = policy_context.strip()
    prior_answer, a_changed = sanitize_text_checked(state.get("answer") or "")
    prior_answer = prior_answer.strip()

    table, t_changed = _build_table(
        state.get("query_results"),
        rows_truncated=rows_truncated,
        max_rows=max_rows,
    )
    analysis, an_changed = _build_analysis(state.get("analysis"))
    chart, ch_changed = _build_chart(state.get("chart"))
    citations, ci_changed = _build_citations(state.get("citations"))

    sanitized_any = (
        q_changed
        or p_changed
        or a_changed
        or t_changed
        or an_changed
        or ch_changed
        or ci_changed
    )

    has_rows = table is not None and table.row_count > 0
    has_citations = len(citations) > 0
    has_analysis = analysis is not None
    sql_succeeded_zero_rows = (
        not error_text
        and not has_rows
        and _sql_query_executed(state, sql_query)
    )

    if error_text and not has_rows and not has_citations:
        raise ReportDataInsufficientError(
            "upstream_error",
            "تعذر إعداد التقرير الرسمي لوقوع خطأ أثناء استرجاع البيانات أو المراجع.",
        )

    if not has_rows and not has_citations and not has_analysis and not sql_succeeded_zero_rows:
        raise ReportDataInsufficientError(
            "insufficient_evidence",
            "لا تتوفر بيانات استعلام أو مراجع موثقة كافية في الجلسة الحالية لإعداد التقرير الرسمي.",
        )

    truncation_notice: str | None = None
    if rows_truncated and has_rows and table is not None:
        truncation_notice = (
            f"تنبيه: تم اقتصاص نتائج الاستعلام عند {table.row_count} صفاً وفق الحد الأقصى "
            "للتنفيذ؛ ولا تمثل هذه الصفوف بالضرورة العدد الإجمالي للسجلات."
        )

    partial_error_notice: str | None = None
    if error_text:
        partial_error_notice = (
            "تنبيه: رُصد عائق جزئي أثناء أحد مسارات الاسترجاع؛ يعرض هذا التقرير "
            "الأدلة المتاحة فقط دون افتراض اكتمال بقية المسارات."
        )

    sanitization_notice: str | None = None
    if sanitized_any:
        sanitization_notice = (
            "تنبيه: احتوت بعض النصوص الواردة على محارف تحكم غير صالحة في XML "
            "وتم استبدالها بعلامة الاستبدال () دون تعديل البيانات الصالحة."
        )

    if sql_succeeded_zero_rows and not has_citations:
        summary_seed = "نُفّذ الاستعلام بنجاح ولم تُرجع قاعدة البيانات أي صفوف مطابقة (0 صفوف)."
        if table is None:
            table = ReportTable(columns=(), rows=(), row_count=0, truncated=rows_truncated)
    elif analysis and analysis.summary:
        summary_seed = analysis.summary
    elif prior_answer:
        summary_seed = prior_answer
    elif has_rows and table is not None:
        summary_seed = f"يعرض التقرير {table.row_count} صفاً مستخرجاً من البيانات المعتمدة."
    else:
        summary_seed = f"يعرض التقرير {len(citations)} مرجعاً موثقاً من اللوائح المعتمدة."

    return ReportContext(
        title=derive_report_title(question),
        question=question,
        tenant_id=tenant_id,
        conversation_id=conversation_id,
        allowed_views=allowed_views,
        executive_summary_seed=summary_seed,
        table=table,
        has_zero_row_query_result=sql_succeeded_zero_rows,
        rows_truncated=rows_truncated,
        truncation_notice=truncation_notice,
        partial_error_notice=partial_error_notice,
        sanitization_notice=sanitization_notice,
        analysis=analysis,
        chart=chart,
        citations=citations,
        policy_context=policy_context,
        route=route,
        route_plan=route_plan,
    )
