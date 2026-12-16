"""Regression tests for deterministic analysis over released query results."""

from datetime import date

import pytest

from app.agents.analyst_agent import analyst_agent_node
from app.schemas.chat import AnalysisPayload, ChartPayload


def test_numeric_summary_outlier_and_contracts_without_changing_prior_answer():
    rows = [
        {"group": "A", "amount": amount, "day": date(2026, 1, day)}
        for day, amount in enumerate([10, 11, 12, 13, 100], start=1)
    ]
    result = analyst_agent_node({"query_results": rows, "answer": "SQL answer", "agent_trace": []})

    analysis = AnalysisPayload.model_validate(result["analysis"])
    chart = ChartPayload.model_validate(result["chart"])
    assert result.get("answer") is None
    assert analysis.metrics["row_count"] == 5
    assert analysis.metrics["amount.count"] == 5
    assert analysis.metrics["amount.sum"] == pytest.approx(146)
    assert analysis.metrics["amount.mean"] == pytest.approx(29.2)
    assert analysis.metrics["amount.median"] == pytest.approx(12)
    assert analysis.metrics["amount.min"] == pytest.approx(10)
    assert analysis.metrics["amount.max"] == pytest.approx(100)
    assert [item.row_label for item in analysis.outliers] == ["الصف 5"]
    assert analysis.outliers[0].reason and analysis.outliers[0].score > 0
    assert analysis.trend and "ارتفاع" in analysis.trend
    assert chart.chart_type == "line"
    assert chart.labels == [f"2026-01-{day:02}" for day in range(1, 6)]
    assert result["agent_trace"][0]["agent"] == "analyst_agent"


def test_categorical_chart_uses_counts_and_no_raw_row_identity():
    result = analyst_agent_node({"query_results": [{"status": "A"}, {"status": "B"}, {"status": "A"}]})
    analysis = AnalysisPayload.model_validate(result["analysis"])
    chart = ChartPayload.model_validate(result["chart"])
    assert analysis.metrics == {"row_count": 3}
    assert chart.chart_type == "pie"
    assert dict(zip(chart.labels, chart.values, strict=True)) == {"A": 2.0, "B": 1.0}


@pytest.mark.parametrize("rows", [[], [{"n": None}], [{"n": "masked"}], [{"n": 3}]])
def test_empty_missing_nonnumeric_and_small_results_are_valid(rows):
    result = analyst_agent_node({"query_results": rows})
    analysis = AnalysisPayload.model_validate(result["analysis"])
    assert analysis.metrics["row_count"] == len(rows)
    assert analysis.outliers == []
    assert "chart" not in result


def test_missing_values_and_nonfinite_numbers_are_excluded_from_numeric_statistics():
    result = analyst_agent_node({
        "query_results": [{"value": 2}, {"value": None}, {"value": float("nan")}, {"value": 4}],
    })
    analysis = AnalysisPayload.model_validate(result["analysis"])
    assert analysis.metrics["value.count"] == 2
    assert analysis.metrics["value.mean"] == pytest.approx(3)


def test_two_numeric_columns_select_scatter_with_actual_x_values():
    result = analyst_agent_node({
        "query_results": [{"x": 1, "y": 2}, {"x": 3, "y": 5}],
    })
    chart = ChartPayload.model_validate(result["chart"])
    assert chart.chart_type == "scatter"
    assert chart.labels == ["1.0", "3.0"]
    assert chart.values == [2, 5]


def test_only_released_state_rows_are_used_and_existing_state_is_not_overwritten():
    previous_answer = "إجابة SQL المفرج عنها"
    result = analyst_agent_node({"query_results": [{"score": 4}, {"score": 8}], "answer": previous_answer})
    assert "answer" not in result
    assert result["analysis"]["metrics"]["score.mean"] == 6
