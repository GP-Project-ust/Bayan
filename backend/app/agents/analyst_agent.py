"""Deterministic, privacy-preserving analysis of released SQL result rows."""

from __future__ import annotations

import math
import statistics
import time
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.agents.state import AgentState

ANALYST_AGENT_NAME = "analyst_agent"
_MAX_CHART_POINTS = 50
_MAX_OUTLIERS = 100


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


def _chart(rows: list[dict[str, Any]], numeric: list[str], categorical: list[str], temporal: list[str]) -> dict[str, Any] | None:
    if len(rows) < 2:
        return None
    if temporal and numeric:
        time_column, value_column = temporal[0], numeric[0]
        points = sorted(
            (
                parsed,
                _finite_number(row.get(value_column)),
            )
            for row in rows
            if (parsed := _as_date(row.get(time_column))) is not None
            and _finite_number(row.get(value_column)) is not None
        )
        if len(points) >= 2:
            return {
                "chart_type": "line", "title": f"{value_column} حسب {time_column}",
                "x_label": time_column, "y_label": value_column,
                "labels": [item.isoformat() for item, _ in points[:_MAX_CHART_POINTS]],
                "values": [value for _, value in points[:_MAX_CHART_POINTS]],
                "series_name": value_column,
            }
    if len(numeric) >= 2:
        points = [
            (x, y) for row in rows
            if (x := _finite_number(row.get(numeric[0]))) is not None
            and (y := _finite_number(row.get(numeric[1]))) is not None
        ][:_MAX_CHART_POINTS]
        if len(points) >= 2:
            return {
                "chart_type": "scatter", "title": f"العلاقة بين {numeric[0]} و{numeric[1]}",
                "x_label": numeric[0], "y_label": numeric[1],
                "labels": [str(x) for x, _ in points],
                "values": [y for _, y in points], "series_name": numeric[1],
            }
    if categorical:
        category = categorical[0]
        if numeric:
            measure = numeric[0]
            groups: dict[str, list[float]] = {}
            for row in rows:
                value = _finite_number(row.get(measure))
                label = row.get(category)
                if value is not None and label is not None:
                    groups.setdefault(str(label), []).append(value)
            if groups:
                entries = list(groups.items())[:_MAX_CHART_POINTS]
                return {
                    "chart_type": "bar", "title": f"متوسط {measure} حسب {category}",
                    "x_label": category, "y_label": f"متوسط {measure}",
                    "labels": [label for label, _ in entries],
                    "values": [statistics.fmean(values) for _, values in entries],
                    "series_name": measure,
                }
        counts: dict[str, int] = {}
        for row in rows:
            value = row.get(category)
            if value is not None:
                label = str(value)
                counts[label] = counts.get(label, 0) + 1
        if 1 < len(counts) <= 8:
            entries = list(counts.items())
            return {
                "chart_type": "pie", "title": f"توزيع {category}",
                "x_label": category, "y_label": "العدد",
                "labels": [label for label, _ in entries],
                "values": [float(count) for _, count in entries],
                "series_name": "العدد",
            }
        if counts:
            entries = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:_MAX_CHART_POINTS]
            return {
                "chart_type": "bar", "title": f"عدد السجلات حسب {category}",
                "x_label": category, "y_label": "العدد",
                "labels": [label for label, _ in entries],
                "values": [float(count) for _, count in entries],
                "series_name": "العدد",
            }
    if numeric:
        values = _numeric_values(rows, numeric[0])
        if len(values) >= 2:
            return {
                "chart_type": "bar", "title": f"قيم {numeric[0]}",
                "x_label": "رقم الصف", "y_label": numeric[0],
                "labels": [str(index + 1) for index in range(min(len(values), _MAX_CHART_POINTS))],
                "values": values[:_MAX_CHART_POINTS], "series_name": numeric[0],
            }
    return None


def _analysis(rows: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any] | None]:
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
            trend = f"{direction} في {numeric[0]} بين {ordered[0][0].isoformat()} و{ordered[-1][0].isoformat()}، اعتمادًا على متوسط كل تاريخ."
            metrics["trend.period_count"] = len(ordered)
            descriptions.append(trend)

    if not rows:
        descriptions = ["لا توجد صفوف متاحة للتحليل."]
    elif not numeric:
        descriptions.append("لا توجد أعمدة رقمية كافية لحساب مؤشرات عددية.")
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
    return payload, _chart(rows, numeric, categorical, temporal)


def analyst_agent_node(state: AgentState) -> dict:
    """Analyze only SQL rows already released into state; do not call a model or data source."""
    started = time.perf_counter()
    rows = state.get("query_results") or []
    # Reject malformed rows rather than interpreting arbitrary values as data.
    safe_rows = [row for row in rows if isinstance(row, dict)]
    analysis, chart = _analysis(safe_rows)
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
