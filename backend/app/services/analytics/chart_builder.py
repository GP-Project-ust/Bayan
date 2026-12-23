"""Build validated, renderer-neutral chart specs from released SQL rows."""

from __future__ import annotations

import math
import statistics
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Mapping, Sequence

from app.schemas.chat import ChartPayload
from app.services.analytics.semantics import additive, excluded, prioritize
from app.services.analytics.semantics import label as column_label

DEFAULT_MAX_POINTS = 50
_PIE_MAX_SLICES = 8


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    try:
        result = float(value)
    except (OverflowError, TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _date(value: Any) -> date | None:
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


def _name(column: str, metadata: Mapping[str, Any] | None) -> str:
    item = metadata.get(column) if metadata else None
    if isinstance(item, Mapping):
        label = item.get("label_ar") or item.get("label")
        unit = item.get("unit_ar") or item.get("unit")
        if isinstance(label, str) and label.strip():
            if isinstance(unit, str) and unit.strip():
                return f"{label.strip()} ({unit.strip()})"
            return label.strip()
    return column_label(column, metadata)


def _column_kinds(rows: Sequence[Mapping[str, Any]]) -> tuple[list[str], list[str], list[str]]:
    columns = list(dict.fromkeys(str(key) for row in rows for key in row))
    numeric: list[str] = []
    temporal: list[str] = []
    categorical: list[str] = []
    for column in columns:
        values = [row.get(column) for row in rows if row.get(column) is not None]
        if values and all(
            not isinstance(value, bool) and isinstance(value, (int, float, Decimal))
            for value in values
        ):
            numeric.append(column)
        elif values and all(_date(value) is not None for value in values):
            temporal.append(column)
        else:
            categorical.append(column)
    return numeric, categorical, temporal


def _payload(
    *,
    chart_type: str,
    title: str,
    x_label: str,
    y_label: str,
    labels: list[str],
    values: list[float],
    series_name: str,
    max_points: int,
) -> ChartPayload | None:
    if (
        not labels
        or len(labels) != len(values)
        or len(labels) > max_points
        or any(not label for label in labels)
        or any(not math.isfinite(value) for value in values)
    ):
        return None
    if chart_type == "pie" and (any(value < 0 for value in values) or sum(values) <= 0):
        return None
    try:
        return ChartPayload(
            chart_type=chart_type,
            title=title,
            x_label=x_label,
            y_label=y_label,
            labels=labels,
            values=values,
            series_name=series_name,
        )
    except (TypeError, ValueError):
        return None


def _bounded_category_groups(
    groups: Mapping[str, list[float]], *, max_points: int
) -> list[tuple[str, list[float]]]:
    """Keep high-volume categories and aggregate the rest without dropping rows."""
    items = list(groups.items())
    if len(items) <= max_points:
        return items
    if max_points < 2:
        return []
    ordered = sorted(items, key=lambda item: (-len(item[1]), item[0]))
    visible = ordered[: max_points - 1]
    remainder = ordered[max_points - 1 :]
    other_values = [value for _, values in remainder for value in values]
    visible.append((f"أخرى ({len(remainder)} فئات)", other_values))
    return visible


def _bounded_counts(counts: Mapping[str, int], *, max_points: int) -> list[tuple[str, int]]:
    items = list(counts.items())
    if len(items) <= max_points:
        return items
    if max_points < 2:
        return []
    ordered = sorted(items, key=lambda item: (-item[1], item[0]))
    visible = ordered[: max_points - 1]
    remainder = ordered[max_points - 1 :]
    visible.append((f"أخرى ({len(remainder)} فئات)", sum(count for _, count in remainder)))
    return visible


def _time_points(
    rows: Sequence[Mapping[str, Any]], *, time_column: str, value_column: str,
    max_points: int, sum_values: bool = False,
) -> tuple[list[str], list[float]]:
    by_date: dict[date, list[float]] = {}
    for row in rows:
        day = _date(row.get(time_column))
        value = _number(row.get(value_column))
        if day is not None and value is not None:
            by_date.setdefault(day, []).append(value)
    ordered = sorted(by_date.items())
    aggregate = math.fsum if sum_values else statistics.fmean
    if len(ordered) < 2:
        return [], []
    if len(ordered) <= max_points:
        return (
            [day.isoformat() for day, _ in ordered],
            [aggregate(values) for _, values in ordered],
        )

    # Aggregate contiguous time buckets rather than silently discarding dates.
    labels: list[str] = []
    values: list[float] = []
    bucket_size = math.ceil(len(ordered) / max_points)
    for start in range(0, len(ordered), bucket_size):
        bucket = ordered[start : start + bucket_size]
        all_values = [value for _, values_for_day in bucket for value in values_for_day]
        if len(bucket) == 1:
            label = bucket[0][0].isoformat()
        else:
            label = f"{bucket[0][0].isoformat()} – {bucket[-1][0].isoformat()}"
        labels.append(label)
        values.append(aggregate(all_values))
    return labels, values


def build_chart(
    rows: Sequence[Mapping[str, Any]],
    *,
    column_metadata: Mapping[str, Any] | None = None,
    rows_truncated: bool = False,
    max_points: int = DEFAULT_MAX_POINTS,
    question: str = "",
) -> ChartPayload | None:
    """Return a valid chart spec or ``None`` so the caller can retain table/KPI output.

    The builder never executes queries or guesses chart JavaScript. It consumes only
    released rows. ``column_metadata`` may provide ``label_ar``/``label`` and
    ``unit_ar``/``unit`` for columns; unsupported or absent metadata is ignored.
    Truncated SQL results intentionally do not produce charts because the shared
    ChartPayload contract has no field to disclose partial coverage.
    """
    if rows_truncated or max_points < 2 or not rows:
        return None
    if any(not isinstance(row, Mapping) for row in rows):
        return None
    safe_rows = list(rows)
    numeric, categorical, temporal = _column_kinds(safe_rows)
    numeric = prioritize(
        [c for c in numeric if not excluded(c, column_metadata)], question, column_metadata,
    )
    categorical = [c for c in categorical if not excluded(c, column_metadata)]
    if any(
        row.get(column) is not None and _number(row.get(column)) is None
        for row in safe_rows
        for column in numeric
    ):
        return None
    metadata = column_metadata if isinstance(column_metadata, Mapping) else {}

    if temporal and numeric:
        time_column, value_column = temporal[0], numeric[0]
        labels, values = _time_points(
            safe_rows,
            time_column=time_column,
            value_column=value_column,
            max_points=max_points,
            sum_values=additive(value_column, metadata),
        )
        if len(labels) >= 2:
            time_name, value_name = _name(time_column, metadata), _name(value_column, metadata)
            return _payload(
                chart_type="line",
                title=f"{value_name} حسب {time_name}",
                x_label=time_name,
                y_label=value_name,
                labels=labels,
                values=values,
                series_name=value_name,
                max_points=max_points,
            )

    if categorical and numeric:
        category, measure = categorical[0], numeric[0]
        grouped: dict[str, list[float]] = {}
        for row in safe_rows:
            label = row.get(category)
            value = _number(row.get(measure))
            if label is not None and value is not None:
                grouped.setdefault(str(label), []).append(value)
        groups = _bounded_category_groups(grouped, max_points=max_points)
        if groups:
            category_name, measure_name = _name(category, metadata), _name(measure, metadata)
            labels = [label for label, _ in groups]
            unique = all(len(group_values) == 1 for _, group_values in groups)
            is_sum = additive(measure, metadata)
            aggregate = math.fsum if is_sum else statistics.fmean
            values = [aggregate(group_values) for _, group_values in groups]
            measure_title = (
                measure_name if unique
                else f"{'مجموع' if is_sum else 'متوسط'} {measure_name}"
            )
            return _payload(
                chart_type="bar",
                title=f"{measure_title} حسب {category_name}",
                x_label=category_name,
                y_label=measure_title,
                labels=labels,
                values=values,
                series_name=measure_name,
                max_points=max_points,
            )

    if len(numeric) >= 2:
        x_column, y_column = numeric[:2]
        points = [
            (_number(row.get(x_column)), _number(row.get(y_column))) for row in safe_rows
        ]
        points = [(x, y) for x, y in points if x is not None and y is not None]
        if 2 <= len(points) <= max_points:
            x_name, y_name = _name(x_column, metadata), _name(y_column, metadata)
            return _payload(
                chart_type="scatter",
                title=f"العلاقة بين {x_name} و{y_name}",
                x_label=x_name,
                y_label=y_name,
                labels=[str(x) for x, _ in points],
                values=[y for _, y in points],
                series_name=y_name,
                max_points=max_points,
            )

    if categorical:
        category = categorical[0]
        counts = Counter(str(row[category]) for row in safe_rows if row.get(category) is not None)
        if len(counts) < 2:
            return None
        category_name = _name(category, metadata)
        if len(counts) <= min(_PIE_MAX_SLICES, max_points):
            entries = list(counts.items())
            return _payload(
                chart_type="pie",
                title=f"توزيع {category_name}",
                x_label=category_name,
                y_label="عدد السجلات",
                labels=[label for label, _ in entries],
                values=[float(count) for _, count in entries],
                series_name="عدد السجلات",
                max_points=max_points,
            )
        groups = _bounded_counts(counts, max_points=max_points)
        labels = [label for label, _ in groups]
        values = [float(count) for _, count in groups]
        return _payload(
            chart_type="bar",
            title=f"عدد السجلات حسب {category_name}",
            x_label=category_name,
            y_label="عدد السجلات",
            labels=labels,
            values=values,
            series_name="عدد السجلات",
            max_points=max_points,
        )

    # One ungrouped numeric column is better shown as a table/KPI than arbitrary
    # row-number bars. The existing response contract already carries the table.
    return None
