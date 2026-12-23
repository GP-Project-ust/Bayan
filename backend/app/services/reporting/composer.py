"""Compose the Arabic structured report document from released evidence only."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Mapping

from app.schemas.chat import (
    ChartPayload,
    ReportDocument,
    ReportMetric,
    ReportSection,
    ReportSource,
    ReportTable,
    TablePayload,
)
from app.services.analytics.semantics import label as column_label
from app.services.reporting.planner import ReportPlan

_METRIC_NAMES = {
    "count": "عدد القيم",
    "sum": "المجموع",
    "mean": "المتوسط",
    "median": "الوسيط",
    "min": "الحد الأدنى",
    "max": "الحد الأعلى",
    "stdev": "الانحراف المعياري",
    "period_count": "عدد الفترات",
}
_METRIC_ORDER = {
    "row_count": 0, "mean": 1, "sum": 2, "median": 3,
    "min": 4, "max": 5, "count": 6, "stdev": 7, "period_count": 8,
}
_SECTION_TITLES = {
    "summary": "الملخص التنفيذي",
    "metrics": "المؤشرات الرئيسية",
    "charts": "التصورات البيانية",
    "table": "الجدول التفصيلي",
    "insights": "النتائج التحليلية",
    "notes": "الملاحظات والقيود",
    "sources": "مصادر البيانات",
}


def _number(value: Any) -> float | int | str:
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)) and math.isfinite(value):
        return value
    return str(value)


def _format_number(value: float | int | str) -> str:
    if isinstance(value, bool):
        return "نعم" if value else "لا"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        if not math.isfinite(value):
            return "—"
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    return value


def _metric_label(key: str, labels: Mapping[str, str]) -> str:
    if key == "row_count":
        return str(labels.get(key) or "عدد الصفوف")
    if "." not in key:
        return str(labels.get(key) or key)
    column, metric = key.rsplit(".", 1)
    base = labels.get(key) or labels.get(column) or column_label(column)
    return f"{_METRIC_NAMES.get(metric, metric)} · {base}"


def _metric_rank(key: str) -> int:
    if key == "row_count":
        return 0
    metric = key.rsplit(".", 1)[-1]
    return _METRIC_ORDER.get(metric, 9)


def _metrics(analysis: Mapping[str, Any]) -> list[ReportMetric]:
    metric_labels = analysis.get("metric_labels")
    labels = metric_labels if isinstance(metric_labels, Mapping) else {}
    raw = analysis.get("metrics") if isinstance(analysis.get("metrics"), Mapping) else {}
    ordered = sorted(raw.items(), key=lambda item: _metric_rank(str(item[0])))
    result: list[ReportMetric] = []
    for key, value in ordered[:8]:
        normalized = _number(value)
        result.append(ReportMetric(
            key=str(key),
            label=_metric_label(str(key), labels),
            value=normalized,
            formatted=_format_number(normalized),
        ))
    return result


def _table(rows: list[dict[str, Any]], truncated: bool) -> ReportTable | None:
    if not rows:
        return None
    payload = TablePayload.from_results(rows, truncated=truncated)
    if not payload.columns:
        return None
    return ReportTable(
        title="نتائج الاستعلام التفصيلية",
        columns=payload.columns,
        column_labels=[column_label(column) for column in payload.columns],
        rows=payload.rows,
        truncated=payload.truncated,
    )


def _chart(raw: Any) -> ChartPayload | None:
    if raw is None:
        return None
    if isinstance(raw, ChartPayload):
        return raw
    if isinstance(raw, Mapping):
        try:
            return ChartPayload.model_validate(raw)
        except (TypeError, ValueError):
            return None
    return None


def _conclusions(
    analysis: Mapping[str, Any], chart: ChartPayload | None, rows: list[dict[str, Any]],
) -> list[str]:
    conclusions: list[str] = []
    trend = analysis.get("trend")
    if isinstance(trend, str) and trend.strip():
        conclusions.append(trend.strip())
    if chart is not None and chart.labels and chart.values:
        pairs = list(zip(chart.labels, chart.values, strict=False))
        if pairs:
            top_label, top_value = max(pairs, key=lambda item: item[1])
            conclusions.append(
                f"أعلى قيمة في «{chart.title}» هي {top_label} ({_format_number(top_value)})."
            )
            if len(pairs) > 1:
                low_label, low_value = min(pairs, key=lambda item: item[1])
                conclusions.append(
                    f"أدنى قيمة هي {low_label} ({_format_number(low_value)})."
                )
    outliers = analysis.get("outliers") or []
    if outliers:
        conclusions.append(
            f"رُصدت {len(outliers)} قيمة لافتة إحصائيًا تستحق المراجعة في الجدول التفصيلي."
        )
    if not conclusions and rows:
        conclusions.append(
            f"يعرض التقرير {len(rows)} صفًا مستلمًا من نتائج الاستعلام المصرح بها."
        )
    return conclusions


def _limitations(
    state: Mapping[str, Any], analysis: Mapping[str, Any], rows: list[dict[str, Any]],
    chart: ChartPayload | None,
) -> list[str]:
    notes: list[str] = []
    if state.get("rows_truncated"):
        notes.append(
            "النتائج مقتطعة؛ التقرير يغطي الصفوف المستلمة فقط ولا يمثل كامل البيانات."
        )
    if analysis.get("partial") and not state.get("rows_truncated"):
        notes.append("بعض المؤشرات محسوبة على مجموعة جزئية من الصفوف.")
    if rows and chart is None:
        notes.append("لم يُنشأ رسم بياني لعدم ملاءمة البيانات أو لأن النتائج مقتطعة.")
    masked = any(
        isinstance(value, str) and "***" in value
        for row in rows[:50]
        for value in row.values()
    )
    if masked:
        notes.append("تظهر بعض القيم مقنّعة وفق سياسة حماية البيانات وصلاحيات المستخدم.")
    if not rows and not state.get("citations"):
        notes.append("لا توجد نتائج جدولية أو مراجع لائحية كافية لبناء تقرير مفصّل.")
    return notes


def _sources(state: Mapping[str, Any]) -> list[ReportSource]:
    sources: list[ReportSource] = []
    scene_name = str(state.get("scene_name") or "").strip()
    scene_id = str(state.get("scene_id") or "").strip()
    if scene_name or scene_id:
        sources.append(ReportSource(
            kind="scene",
            name=scene_name or scene_id,
            detail="المشهد المعتمد المستخدم في الاستعلام.",
        ))
    for citation in state.get("citations") or []:
        if not isinstance(citation, Mapping):
            continue
        title = str(citation.get("doc_title") or "").strip()
        section = str(citation.get("section") or "").strip()
        if title:
            sources.append(ReportSource(
                kind="document",
                name=title,
                detail=f"القسم: {section}" if section else "مرجع لائحي معتمد.",
            ))
    if not sources:
        sources.append(ReportSource(
            kind="data",
            name="بيانات المؤسسة المصرح بها",
            detail="نتائج استعلام بيان ضمن صلاحيات المستخدم.",
        ))
    return sources


def compose_report_document(
    state: Mapping[str, Any], plan: ReportPlan, *, report_id: str | None = None,
) -> ReportDocument:
    rows = [row for row in (state.get("query_results") or []) if isinstance(row, dict)]
    analysis = state.get("analysis") if isinstance(state.get("analysis"), Mapping) else {}
    chart = _chart(state.get("chart"))
    truncated = bool(state.get("rows_truncated"))
    metrics = _metrics(analysis)
    table = _table(rows, truncated)
    conclusions = _conclusions(analysis, chart, rows)
    limitations = _limitations(state, analysis, rows, chart)
    sources = _sources(state)
    summary = str(analysis.get("summary") or "").strip()
    if not summary:
        summary = str(state.get("answer") or "").strip()
    if not summary and rows:
        summary = f"يتضمن التقرير {len(rows)} صفًا من نتائج الاستعلام المصرح بها."
    if not summary:
        summary = "لا تتوفر بيانات كافية لصياغة ملخص تنفيذي."

    content = {
        "summary": bool(summary),
        "metrics": bool(metrics),
        "charts": chart is not None,
        "table": table is not None,
        "insights": bool(conclusions),
        "notes": bool(limitations),
        "sources": bool(sources),
    }
    sections = [
        ReportSection(
            id=section_id,
            title=_SECTION_TITLES.get(section_id, section_id),
            kind=section_id,
            text=summary if section_id == "summary" else "",
        )
        for section_id in plan.sections
        if content.get(section_id)
    ]
    return ReportDocument(
        report_id=report_id,
        title=plan.title,
        description=plan.description,
        language="ar",
        direction="rtl",
        status="partial" if truncated or analysis.get("partial") else "ready",
        generated_at=datetime.now(timezone.utc).isoformat(),
        period=plan.period,
        summary=summary,
        metrics=metrics,
        charts=[chart] if chart is not None else [],
        tables=[table] if table is not None else [],
        sections=sections,
        conclusions=conclusions,
        sources=sources,
        limitations=limitations,
    )
