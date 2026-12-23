"""Acceptance tests for safe renderer-neutral chart specifications."""

from datetime import date, timedelta

import pytest

from app.schemas.chat import ChartPayload
from app.services.analytics.chart_builder import build_chart


def test_builds_bar_comparison_with_column_labels_and_units():
    chart = build_chart(
        [
            {"department": "القبول", "amount": 10},
            {"department": "القبول", "amount": 20},
            {"department": "المالية", "amount": 40},
        ],
        column_metadata={
            "department": {"label_ar": "الإدارة"},
            "amount": {"label_ar": "الرسوم", "unit_ar": "ريال"},
        },
    )

    assert isinstance(chart, ChartPayload)
    assert chart.chart_type == "bar"
    assert chart.x_label == "الإدارة"
    assert chart.y_label == "متوسط الرسوم (ريال)"
    assert chart.labels == ["القبول", "المالية"]
    assert chart.values == [15, 40]


def test_builds_pie_only_for_positive_category_parts():
    chart = build_chart(
        [{"status": "مكتمل"}] * 3 + [{"status": "قيد التنفيذ"}] * 2
    )

    assert chart is not None
    assert chart.chart_type == "pie"
    assert sum(chart.values) == 5
    assert all(value >= 0 for value in chart.values)


def test_groups_large_category_cardinality_without_dropping_counts():
    rows = [{"category": f"category-{index}"} for index in range(60)]
    rows += [{"category": "common"}] * 10

    chart = build_chart(rows)

    assert chart is not None
    assert chart.chart_type == "bar"
    assert len(chart.labels) == 50
    assert "أخرى (" in chart.labels[-1]
    assert sum(chart.values) == len(rows)


def test_time_series_is_sorted_and_aggregated_when_point_budget_is_exceeded():
    start = date(2026, 1, 1)
    rows = [
        {"day": start + timedelta(days=index), "value": index}
        for index in range(101)
    ]

    chart = build_chart(rows, max_points=10)

    assert chart is not None
    assert chart.chart_type == "line"
    assert len(chart.labels) <= 10
    assert chart.labels[0].startswith("2026-01-01")
    assert chart.labels[-1].endswith("2026-04-11")
    assert chart.values[0] == pytest.approx(5)
    assert chart.values[-1] == pytest.approx(99.5)


def test_scatter_chart_declines_when_it_would_need_to_drop_points():
    rows = [{"x": index, "y": index * 2} for index in range(11)]

    assert build_chart(rows, max_points=10) is None


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [{"amount": 1}, {"amount": 2}],  # no meaningful category or time axis
        [{"category": "one"}, {"category": "one"}],  # one pie sector
        [{"category": "one"}, {"category": "two"}, None],  # malformed row
    ],
)
def test_unsuitable_data_uses_existing_table_or_metric_fallback(rows):
    assert build_chart(rows) is None


def test_truncated_results_never_produce_a_chart():
    assert build_chart(
        [{"category": "A"}, {"category": "B"}], rows_truncated=True
    ) is None


def test_nonfinite_values_do_not_leak_into_chart_payload():
    chart = build_chart(
        [{"category": "A", "value": float("nan")}, {"category": "B", "value": 2}]
    )

    assert chart is None
