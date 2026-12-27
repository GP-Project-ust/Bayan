"""Deterministic, privacy-preserving analysis of released SQL result rows."""

from __future__ import annotations

import json
import math
import re
import statistics
import time
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.agents.state import AgentState
from app.llm.content import response_text
from app.llm.provider import get_llm
from app.services.agent_instructions.service import effective_instructions
from app.services.analytics.chart_builder import build_chart
from app.services.analytics.semantics import additive, excluded, label, prioritize
from app.services.auth.security.masking import redact_text

ANALYST_AGENT_NAME = "analyst_agent"
_MAX_OUTLIERS = 100
_INTERPRETATION_INTENT = re.compile(
    r"(?:فسر|فسّر|اشرح|حلل|حلّل|قارن|مقارن(?:ة|ات)?|دلال(?:ة|ات)|ماذا تعني|ما الذي|لماذا|"
    r"interpret|explain|analy[sz]e|meaning)",
    re.IGNORECASE,
)
_UNSUPPORTED_EXPLANATION = re.compile(
    r"(?:بسبب|نتيجةً? ل|نتيجة إلى|لأن|مما أدى|أدى إلى|يؤدي إلى|ناجم عن|"
    r"because|due to|caused by)",
    re.IGNORECASE,
)
_DIGITS = re.compile(r"[0-9٠-٩۰-۹]")


def _finite_number(value: Any) -> float | None:
    """Return finite numeric values only; booleans and numeric strings stay categorical."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    try:
        number = float(value)
    except (OverflowError, TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _is_numeric_type(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float, Decimal))


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and len(value) >= 7:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
        except ValueError:
            return None
    return None


def _median(values: list[float]) -> float:
    return float(statistics.median(values))


def _fmt(value: float) -> str:
    """Format a computed statistic for a concise Arabic summary."""
    if abs(value) >= 1000:
        return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.1f}"
    return f"{value:.2f}".rstrip("0").rstrip(".") or "0"


def _quartiles(values: list[float]) -> tuple[float, float]:
    first, _, third = statistics.quantiles(values, n=4, method="inclusive")
    return first, third


def _columns(rows: list[dict[str, Any]]) -> tuple[list[str], list[str], list[str]]:
    names = list(dict.fromkeys(str(key) for row in rows for key in row))
    numeric: list[str] = []
    temporal: list[str] = []
    categorical: list[str] = []
    for name in names:
        present = [row.get(name) for row in rows if row.get(name) is not None]
        if not present:
            categorical.append(name)
        elif all(_is_numeric_type(value) for value in present):
            numeric.append(name)
        elif all(_as_date(value) is not None for value in present):
            temporal.append(name)
        else:
            categorical.append(name)
    return numeric, categorical, temporal


def _numeric_values(rows: list[dict[str, Any]], column: str) -> list[float]:
    return [number for row in rows if (number := _finite_number(row.get(column))) is not None]


def _outliers(rows: list[dict[str, Any]], numeric: list[str]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for column in numeric:
        indexed = [
            (index, value)
            for index, row in enumerate(rows)
            if (value := _finite_number(row.get(column))) is not None
        ]
        values = [value for _, value in indexed]
        if len(values) < 4:
            continue
        q1, q3 = _quartiles(values)
        iqr = q3 - q1
        if iqr == 0:
            continue
        low, high = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        for index, value in indexed:
            if value < low or value > high:
                found.append({
                    "row_label": f"الصف {index + 1}",
                    "column": column,
                    "value": value,
                    "score": round((value - q3) / iqr if value > high else (q1 - value) / iqr, 4),
                    "reason": "تجاوز حدًا مقداره 1.5×IQR",
                })
                if len(found) >= _MAX_OUTLIERS:
                    return found
    return found




def _category_shares(
    rows: list[dict[str, Any]],
    categorical: list[str],
    numeric: list[str],
    column_metadata: dict[str, Any] | None,
) -> tuple[dict[str, float | int | str], list[str]]:
    """Compute deterministic percentage shares and top-N concentration for grouped SQL results."""
    if not categorical or not numeric or not (2 <= len(rows) <= 100):
        return {}, []
    cat_col = categorical[0]
    num_col = next((c for c in numeric if additive(c, column_metadata)), None)
    if num_col is None:
        return {}, []
    totals_by_cat: dict[str, float] = {}
    for row in rows:
        key = str(row.get(cat_col) or "").strip()
        val = _finite_number(row.get(num_col))
        if not key or key == "***" or val is None or val < 0:
            continue
        totals_by_cat[key] = totals_by_cat.get(key, 0.0) + val
    if len(totals_by_cat) < 2:
        return {}, []
    grand_total = math.fsum(totals_by_cat.values())
    if grand_total <= 0:
        return {}, []
    ranked = sorted(totals_by_cat.items(), key=lambda item: (-item[1], item[0]))
    top_name, top_val = ranked[0]
    top_pct = round((top_val / grand_total) * 100.0, 1)
    top3_sum = math.fsum(v for _, v in ranked[:3])
    top3_pct = round((top3_sum / grand_total) * 100.0, 1)
    extra_metrics: dict[str, float | int | str] = {
        f"{num_col}.top_category": top_name,
        f"{num_col}.top_share_pct": top_pct,
        f"{num_col}.top3_concentration_pct": top3_pct,
    }
    num_label = label(num_col, column_metadata)
    top_summary = "، ".join(
        f"{name} ({_fmt(val)} — {round((val / grand_total) * 100.0, 1)}%)"
        for name, val in ranked[:3]
    )
    desc = f"توزيع {num_label} حسب الفئات: الأعلى {top_summary}."
    if len(ranked) > 3:
        desc += f" (تمثّل أعلى 3 فئات {top3_pct}% من الإجمالي)."
    return extra_metrics, [desc]


def _analysis(
    rows: list[dict[str, Any]], *, rows_truncated: bool = False,
    invalid_row_count: int = 0, column_metadata: dict[str, Any] | None = None,
    question: str = "",
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    numeric, categorical, temporal = _columns(rows)
    ignored = [c for c in numeric if excluded(c, column_metadata)]
    numeric = prioritize([c for c in numeric if c not in ignored], question, column_metadata)
    metrics: dict[str, float | int | str] = {"row_count": len(rows)}
    descriptions: list[str] = [
        f"تم تحليل {len(rows)} صفوف من نتائج الاستعلام." if rows
        else "لا توجد صفوف متاحة للتحليل."
    ]
    for column in numeric:
        values = _numeric_values(rows, column)
        if not values:
            continue
        metrics[f"{column}.count"] = len(values)
        metrics[f"{column}.sum"] = math.fsum(values)
        metrics[f"{column}.mean"] = statistics.fmean(values)
        metrics[f"{column}.median"] = _median(values)
        metrics[f"{column}.min"] = min(values)
        metrics[f"{column}.max"] = max(values)
        if len(values) >= 2:
            metrics[f"{column}.stdev"] = statistics.stdev(values)
        parts = [
            f"المتوسط {_fmt(statistics.fmean(values))}",
            f"الوسيط {_fmt(_median(values))}",
            f"المدى من {_fmt(min(values))} إلى {_fmt(max(values))}",
        ]
        if additive(column, column_metadata):
            parts.append(f"المجموع {_fmt(math.fsum(values))}")
        descriptions.append(f"{label(column, column_metadata)}: " + "، ".join(parts) + ".")

    share_metrics, share_descs = _category_shares(rows, categorical, numeric, column_metadata)
    metrics.update(share_metrics)
    descriptions.extend(share_descs)

    trend = None
    if temporal and numeric:
        by_date: dict[date, list[float]] = {}
        for row in rows:
            parsed = _as_date(row.get(temporal[0]))
            value = _finite_number(row.get(numeric[0]))
            if parsed is not None and value is not None:
                by_date.setdefault(parsed, []).append(value)
        aggregate = math.fsum if additive(numeric[0], column_metadata) else statistics.fmean
        ordered = sorted((day, aggregate(values)) for day, values in by_date.items())
        if len(ordered) >= 2:
            start, end = ordered[0][1], ordered[-1][1]
            direction = "ارتفاع" if end > start else "انخفاض" if end < start else "ثبات"
            start_date = ordered[0][0].isoformat()
            end_date = ordered[-1][0].isoformat()
            trend = (
                f"{direction} في {label(numeric[0], column_metadata)} بين "
                f"{start_date} و{end_date}، "
                f"اعتمادًا على {'مجموع' if additive(numeric[0], column_metadata) else 'متوسط'} "
                "كل تاريخ."
            )
            metrics["trend.period_count"] = len(ordered)
            descriptions.append(trend)

    if not rows:
        descriptions = ["لا توجد صفوف متاحة للتحليل."]
    elif not numeric:
        descriptions.append("لا توجد أعمدة رقمية كافية لحساب مؤشرات عددية.")
    if rows and categorical and not numeric:
        top_counts: dict[str, int] = {}
        for row in rows:
            raw = row.get(categorical[0])
            if raw is not None:
                key = str(raw)
                top_counts[key] = top_counts.get(key, 0) + 1
        if 1 < len(top_counts) <= 6:
            ordered = sorted(top_counts.items(), key=lambda item: (-item[1], item[0]))
            distribution = "، ".join(f"{name} ({count})" for name, count in ordered)
            descriptions.append(
                f"التوزيع حسب {label(categorical[0], column_metadata)}: {distribution}."
            )
    if rows_truncated:
        descriptions.append(
            "تنبيه: اقتُطعت نتائج الاستعلام؛ المؤشرات تصف الصفوف المستلمة فقط "
            "ولا تمثل إجمالي المؤسسة."
        )
    if invalid_row_count:
        descriptions.append(
            f"تنبيه: استُبعدت {invalid_row_count} صفوف غير صالحة من التحليل."
        )
    if ignored:
        descriptions.append("لم تُعامل المعرّفات والرموز الرقمية كمقاييس إحصائية.")
    if categorical and len(categorical) > 1:
        descriptions.append(
            "الأعمدة الفئوية: " + "، ".join(label(c, column_metadata) for c in categorical) + "."
        )
    if temporal:
        descriptions.append(
            "الأعمدة الزمنية: " + "، ".join(label(c, column_metadata) for c in temporal) + "."
        )
    metric_labels = {"row_count": "عدد الصفوف"}
    metric_labels.update({
        key: label(key.rsplit(".", 1)[0], column_metadata)
        for key in metrics if "." in key
    })
    payload = {
        "summary": " ".join(descriptions),
        "metrics": metrics,
        "outliers": _outliers(rows, numeric),
        "trend": trend,
        "metric_labels": metric_labels,
        "partial": rows_truncated or bool(invalid_row_count),
    }
    # مخطط من عينة مبتورة قد يوحي بأنها توزيع كامل؛ نحتفظ بالمؤشرات مع الإفصاح
    # عن جزئيتها، لكن لا ننتج رسماً قد يُفهم على أنه شامل.
    chart = build_chart(
        rows,
        column_metadata=column_metadata,
        rows_truncated=rows_truncated,
        question=question,
    )
    return payload, chart


def _interpretation_requested(question: str) -> bool:
    return bool(_INTERPRETATION_INTENT.search(question or ""))


def _interpret_summary(
    *, question: str, analysis: dict[str, Any], fallback: str
) -> str:
    """Add an optional qualitative explanation grounded only in computed aggregates."""
    if not _interpretation_requested(question):
        return fallback

    # لا ترسل صفوف الأعمال أو SQL إلى النموذج؛ التفسير يتلقى المؤشرات المحسوبة فقط.
    evidence = {
        "metrics": analysis.get("metrics", {}),
        "trend": analysis.get("trend"),
        "outlier_count": len(analysis.get("outliers") or []),
    }
    prompt = (
        "أنت محلل بيانات مؤسسي في منصة «بيان». قدّم جملة تفسيرية عربية موجزة وعملية للسؤال، "
        "مستندة حصراً إلى المؤشرات المحسوبة أدناه. التزم بالقواعد التالية:\n"
        "- لا تذكر أرقاماً أو نسباً جديدة (الأرقام تُعرض من المؤشرات الحتمية فقط).\n"
        "- لا تستنتج أسباباً أو علاقات سببية غير مثبتة في البيانات (تجنب: بسبب/نتيجة لـ/لأن).\n"
        "- أبرز الدلالة العملية الأوضح (مثل التركز أو التفاوت أو الاتجاه العام).\n"
        "- إذا لم تكفِ المؤشرات للإجابة فأعد الجملة: لا تكفي النتائج المتاحة لتفسير ذلك.\n"
        f"السؤال: {question}\n"
        f"المؤشرات الموثوقة: {json.dumps(evidence, ensure_ascii=False, allow_nan=False)}\n"
    )
    try:
        instructions = effective_instructions(ANALYST_AGENT_NAME).strip()
    except Exception:  # noqa: BLE001 — التوجيه الافتراضي كافٍ عند تعذر التخزين
        instructions = ""
    if instructions:
        prompt += (
            "توجيهات المحلل الإضافية (لا تتجاوز قواعد الاستناد أعلاه):\n"
            f"{instructions}\n"
        )

    try:
        response = get_llm("analyst").invoke(redact_text(prompt))
        interpretation = response_text(response)
        # لا نسمح للنص المولّد بإضافة أرقام أو ادعاء سببي؛ الأرقام تبقى حصراً
        # في المؤشرات الحتمية التي تمر عبر العقد الرسمي.
        if (
            not interpretation
            or _DIGITS.search(interpretation)
            or _UNSUPPORTED_EXPLANATION.search(interpretation)
        ):
            return fallback
        return f"{fallback} التفسير: {interpretation}"
    except Exception:  # noqa: BLE001 — يحتفظ بالنتيجة الحسابية عند تعذر النموذج
        return fallback


def analyst_agent_node(state: AgentState) -> dict:
    """Analyze released SQL rows; optionally interpret aggregates without changing facts."""
    started = time.perf_counter()
    rows = state.get("query_results") or []
    # Reject malformed rows rather than interpreting arbitrary values as data.
    safe_rows = [row for row in rows if isinstance(row, dict)]
    analysis, chart = _analysis(
        safe_rows,
        rows_truncated=bool(state.get("rows_truncated")),
        invalid_row_count=len(rows) - len(safe_rows),
        column_metadata=state.get("column_metadata"),
        question=str(state.get("question") or ""),
    )
    analysis["summary"] = _interpret_summary(
        question=str(state.get("question") or ""),
        analysis=analysis,
        fallback=analysis["summary"],
    )
    output: dict[str, Any] = {
        "analysis": analysis,
        "agent_trace": [{
            "agent": ANALYST_AGENT_NAME,
            "status": "done",
            "note": "تحليل إحصائي حتمي للنتائج المفرج عنها فقط",
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }],
    }
    if chart is not None:
        output["chart"] = chart
    return output
