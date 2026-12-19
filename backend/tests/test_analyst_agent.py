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
    result = analyst_agent_node(
        {"query_results": [{"status": "A"}, {"status": "B"}, {"status": "A"}]}
    )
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
    result = analyst_agent_node(
        {"query_results": [{"score": 4}, {"score": 8}], "answer": previous_answer}
    )
    assert "answer" not in result
    assert result["analysis"]["metrics"]["score.mean"] == 6


def test_truncated_results_are_disclosed_and_do_not_produce_a_misleading_chart():
    result = analyst_agent_node(
        {
            "query_results": [{"group": "A", "value": 10}, {"group": "B", "value": 20}],
            "rows_truncated": True,
        }
    )

    assert "اقتُطعت نتائج الاستعلام" in result["analysis"]["summary"]
    assert "لا تمثل إجمالي المؤسسة" in result["analysis"]["summary"]
    assert "chart" not in result


def test_invalid_rows_are_ignored_and_disclosed():
    result = analyst_agent_node({"query_results": [{"value": 5}, None, "bad-row"]})

    assert result["analysis"]["metrics"]["row_count"] == 1
    assert "استُبعدت 2 صفوف غير صالحة" in result["analysis"]["summary"]


def test_explanation_uses_aggregate_evidence_only_and_cannot_change_metrics(monkeypatch):
    calls = []

    class Model:
        def invoke(self, prompt):
            calls.append(prompt)
            return type("Response", (), {"content": "يشير الاتجاه إلى تغير عبر الفترات."})()

    def make_model(role):
        calls.append(role)
        return Model()

    monkeypatch.setattr("app.agents.analyst_agent.get_llm", make_model)
    monkeypatch.setattr(
        "app.agents.analyst_agent.effective_instructions", lambda _agent: "التزم بالأدلة"
    )
    result = analyst_agent_node(
        {
            "question": "فسر النتائج",
            "query_results": [
                {"private_name": "سر خاص", "value": 2},
                {"private_name": "سر خاص", "value": 4},
            ],
        }
    )

    assert calls[0] == "analyst"
    assert "سر خاص" not in calls[1]
    assert "value.mean" in calls[1]
    assert "التفسير: يشير الاتجاه" in result["analysis"]["summary"]
    assert result["analysis"]["metrics"]["value.mean"] == 3


@pytest.mark.parametrize("generated", ["ارتفع المعدل إلى 99 بسبب السياسة.", ""])
def test_unverifiable_model_explanation_falls_back_to_deterministic_summary(
    monkeypatch, generated
):
    class Model:
        def invoke(self, _prompt):
            return type("Response", (), {"content": generated})()

    monkeypatch.setattr("app.agents.analyst_agent.get_llm", lambda _role: Model())
    monkeypatch.setattr("app.agents.analyst_agent.effective_instructions", lambda _agent: "")
    result = analyst_agent_node(
        {"question": "اشرح النتائج", "query_results": [{"value": 2}, {"value": 4}]}
    )

    assert "التفسير:" not in result["analysis"]["summary"]
    assert result["analysis"]["metrics"]["value.mean"] == 3


def test_model_is_not_called_for_a_direct_numeric_question(monkeypatch):
    def unexpected_call(_role):
        raise AssertionError("لا حاجة إلى تفسير لغوي لسؤال عددي مباشر")

    monkeypatch.setattr("app.agents.analyst_agent.get_llm", unexpected_call)
    result = analyst_agent_node(
        {"question": "كم المتوسط؟", "query_results": [{"value": 2}, {"value": 4}]}
    )

    assert result["analysis"]["metrics"]["value.mean"] == 3


def test_time_chart_aggregates_duplicate_dates_like_the_reported_trend():
    result = analyst_agent_node(
        {
            "query_results": [
                {"day": date(2026, 1, 1), "value": 2},
                {"day": date(2026, 1, 1), "value": 4},
                {"day": date(2026, 1, 2), "value": 8},
            ]
        }
    )

    chart = ChartPayload.model_validate(result["chart"])
    assert chart.labels == ["2026-01-01", "2026-01-02"]
    assert chart.values == [3, 8]
