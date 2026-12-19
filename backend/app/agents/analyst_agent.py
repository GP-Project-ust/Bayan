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
from app.llm.provider import get_llm
from app.services.agent_instructions.service import effective_instructions
from app.services.analytics.chart_builder import build_chart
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


def _analysis(
    rows: list[dict[str, Any]], *, rows_truncated: bool = False,
    invalid_row_count: int = 0, column_metadata: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    numeric, categorical, temporal = _columns(rows)
    metrics: dict[str, float | int | str] = {"row_count": len(rows)}
    descriptions: list[str] = [f"عدد الصفوف: {len(rows)}."]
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
        descriptions.append(
            f"{column}: عدد القيم {len(values)}، المتوسط {statistics.fmean(values):.4g}، "
            f"والمدى من {min(values):.4g} إلى {max(values):.4g}."
        )

    trend = None
    if temporal and numeric:
        by_date: dict[date, list[float]] = {}
        for row in rows:
            parsed = _as_date(row.get(temporal[0]))
            value = _finite_number(row.get(numeric[0]))
            if parsed is not None and value is not None:
                by_date.setdefault(parsed, []).append(value)
        ordered = sorted((day, statistics.fmean(values)) for day, values in by_date.items())
        if len(ordered) >= 2:
            start, end = ordered[0][1], ordered[-1][1]
            direction = "ارتفاع" if end > start else "انخفاض" if end < start else "ثبات"
            start_date = ordered[0][0].isoformat()
            end_date = ordered[-1][0].isoformat()
            trend = (
                f"{direction} في {numeric[0]} بين {start_date} و{end_date}، "
                "اعتمادًا على متوسط كل تاريخ."
            )
            metrics["trend.period_count"] = len(ordered)
            descriptions.append(trend)

    if not rows:
        descriptions = ["لا توجد صفوف متاحة للتحليل."]
    elif not numeric:
        descriptions.append("لا توجد أعمدة رقمية كافية لحساب مؤشرات عددية.")
    if rows_truncated:
        descriptions.append(
            "تنبيه: اقتُطعت نتائج الاستعلام؛ المؤشرات تصف الصفوف المستلمة فقط "
            "ولا تمثل إجمالي المؤسسة."
        )
    if invalid_row_count:
        descriptions.append(
            f"تنبيه: استُبعدت {invalid_row_count} صفوف غير صالحة من التحليل."
        )
    if categorical:
        descriptions.append(f"الأعمدة الفئوية: {', '.join(categorical)}.")
    if temporal:
        descriptions.append(f"الأعمدة الزمنية: {', '.join(temporal)}.")
    payload = {
        "summary": " ".join(descriptions),
        "metrics": metrics,
        "outliers": _outliers(rows, numeric),
        "trend": trend,
    }
    # مخطط من عينة مبتورة قد يوحي بأنها توزيع كامل؛ نحتفظ بالمؤشرات مع الإفصاح
    # عن جزئيتها، لكن لا ننتج رسماً قد يُفهم على أنه شامل.
    chart = build_chart(
        rows,
        column_metadata=column_metadata,
        rows_truncated=rows_truncated,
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
        "أنت وكيل المحلل في نظام بيان. قدّم جملة تفسيرية عربية موجزة للسؤال، "
        "مستندة حصراً إلى المؤشرات المحسوبة أدناه. لا تذكر أرقاماً أو نسباً، "
        "ولا تستنتج أسباباً أو علاقات سببية أو حقائق غير موجودة في المؤشرات. "
        "إذا لم تكفِ المؤشرات للإجابة فأعد الجملة: لا تكفي النتائج المتاحة لتفسير ذلك.\n"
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
        content = response.content if hasattr(response, "content") else response
        if isinstance(content, list):
            content = " ".join(
                str(block.get("text", "")) if isinstance(block, dict) else str(block)
                for block in content
            )
        interpretation = str(content or "").strip()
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
