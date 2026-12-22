"""Report planning and structured document composition from released evidence."""

from types import SimpleNamespace

from app.agents.reporter_agent import reporter_agent_node
from app.services.auth import AuthService, InMemoryAuthRepository, hash_password
from app.services.auth.security.agent_access import AgentAccess
from app.services.reporting.composer import compose_report_document
from app.services.reporting.planner import build_report_plan


STATE = {
    "question": "أنشئ تقريرًا عن عدد الطلاب حسب البرنامج خلال الفصل الأول 2026",
    "answer": "تم استخراج 2 نتيجة مطابقة من قاعدة البيانات.",
    "scene_id": "scene-programs",
    "scene_name": "البرامج والطلاب",
    "query_results": [
        {"program_name": "الهندسة", "student_count": 70},
        {"program_name": "الطب", "student_count": 50},
    ],
    "analysis": {
        "summary": "بلغ عدد الطلاب 120 طالبًا موزعين على برنامجين.",
        "metric_labels": {"student_count": "عدد الطلاب"},
        "metrics": {
            "row_count": 2,
            "student_count.sum": 120,
            "student_count.mean": 60.0,
        },
        "trend": None,
        "outliers": [],
        "partial": False,
    },
    "chart": {
        "chart_type": "bar",
        "title": "عدد الطلاب حسب البرنامج",
        "x_label": "البرنامج",
        "y_label": "عدد الطلاب",
        "labels": ["الهندسة", "الطب"],
        "values": [70, 50],
    },
    "rows_truncated": False,
    "citations": [],
}


def test_planner_builds_arabic_title_intent_period_and_sections():
    plan = build_report_plan(STATE)

    assert plan.title == "تقرير عن عدد الطلاب حسب البرنامج خلال الفصل الأول 2026"
    assert plan.intent == "statistical"
    assert plan.period == "خلال الفصل الأول 2026"
    assert plan.sections == (
        "summary", "metrics", "charts", "table", "insights", "sources",
    )


def test_planner_detects_comparison_and_limits_notes_when_truncated():
    state = {
        **STATE,
        "question": "قارن عدد الطلاب بين البرامج",
        "rows_truncated": True,
        "chart": None,
    }
    plan = build_report_plan(state)

    assert plan.intent == "comparative"
    assert "notes" in plan.sections
    assert "charts" not in plan.sections


def test_composer_builds_structured_arabic_document_from_evidence_only():
    plan = build_report_plan(STATE)
    document = compose_report_document(STATE, plan, report_id="r-1")

    assert document.report_id == "r-1"
    assert document.title == plan.title
    assert document.language == "ar"
    assert document.direction == "rtl"
    assert document.status == "ready"
    assert document.summary == STATE["analysis"]["summary"]
    assert document.period == "خلال الفصل الأول 2026"
    assert [metric.label for metric in document.metrics] == [
        "عدد الصفوف", "المتوسط · عدد الطلاب", "المجموع · عدد الطلاب",
    ]
    assert document.metrics[0].formatted == "2"
    assert document.metrics[2].value == 120
    assert document.charts[0].title == "عدد الطلاب حسب البرنامج"
    assert document.tables[0].column_labels == ["البرنامج", "عدد الطلاب"]
    assert document.tables[0].rows == [["الهندسة", 70], ["الطب", 50]]
    assert any("الهندسة" in item and "70" in item for item in document.conclusions)
    assert any("الطب" in item and "50" in item for item in document.conclusions)
    assert document.sources[0].name == "البرامج والطلاب"
    assert [section.kind for section in document.sections] == list(plan.sections)


def test_composer_marks_truncated_report_partial_and_lists_limitations():
    state = {
        **STATE,
        "rows_truncated": True,
        "chart": None,
        "query_results": [
            {"program_name": "الهندسة", "student_count": 70, "note": "***"},
        ],
    }
    document = compose_report_document(state, build_report_plan(state))

    assert document.status == "partial"
    joined = " ".join(document.limitations)
    assert "مقتطعة" in joined
    assert "لم يُنشأ رسم بياني" in joined
    assert "مقنّعة" in joined
    assert "charts" not in [section.kind for section in document.sections]


def test_composer_reports_missing_evidence_without_inventing_content():
    state = {"question": "أنشئ تقريرًا عن الأداء", "answer": "", "query_results": []}
    document = compose_report_document(state, build_report_plan(state))

    assert document.summary == "لا تتوفر بيانات كافية لصياغة ملخص تنفيذي."
    assert document.metrics == []
    assert document.tables == []
    assert document.charts == []
    assert "لا توجد نتائج جدولية" in " ".join(document.limitations)


def _viewer_access() -> AgentAccess:
    repo = InMemoryAuthRepository()
    user = repo.create_user(
        email="viewer@example.test",
        password_hash=hash_password("Test1234", iterations=1000),
        display_name="viewer",
        tenant_id="tenant-a",
    )
    repo._memberships[user["user_id"]].update(
        roles=["viewer"], allowed_views=["v_program_stats"],
    )
    auth = AuthService(repository=repo)
    login = auth.login(email=user["email"], password="Test1234")
    return AgentAccess(login["principal"], auth.restricted_grants())


def test_reporter_returns_structured_document_with_artifact(monkeypatch):
    artifact = {
        "report_id": "r-9", "title": "تقرير", "filename": "bayan-report.pdf",
        "format": "pdf", "download_url": "/api/v1/reports/r-9/download",
    }
    monkeypatch.setattr(
        "app.agents.reporter_agent.create_reports", lambda _state: [artifact],
    )
    graph = SimpleNamespace(invoke=reporter_agent_node)
    result = _viewer_access().invoke(graph, {**STATE, "report_scope": "scope", "agent_trace": []})

    document = result["report_document"]
    assert document["report_id"] == "r-9"
    assert document["title"] == "تقرير"
    assert document["direction"] == "rtl"
    assert document["tables"][0]["column_labels"] == ["البرنامج", "عدد الطلاب"]
    assert "report_error" not in result


def test_reporter_keeps_preview_document_when_export_fails(monkeypatch):
    def denied(_state):
        raise ValueError("لا توجد نتائج موثقة كافية لإنشاء التقرير.")

    monkeypatch.setattr("app.agents.reporter_agent.create_reports", denied)
    graph = SimpleNamespace(invoke=reporter_agent_node)
    result = _viewer_access().invoke(graph, {**STATE, "report_scope": "scope", "agent_trace": []})

    assert "report_error" in result
    document = result["report_document"]
    assert document["tables"][0]["rows"][0] == ["الهندسة", 70]
    assert any("تعذر إنشاء ملفات التصدير" in item for item in document["limitations"])


def test_final_event_contract_carries_structured_report_document():
    from app.core.events import FinalPayload, sse_event

    document = compose_report_document(STATE, build_report_plan(STATE), report_id="r-1")
    payload = FinalPayload(
        conversation_id="c-1",
        answer="إجابة",
        route="sql_agent",
        agents=["supervisor", "sql_agent", "analyst_agent", "reporter_agent"],
        report_document=document,
    )
    event = sse_event("final", payload)

    assert "event: final" in event
    assert '"report_document"' in event
    assert "تقرير عن عدد الطلاب حسب البرنامج" in event
    assert "الهندسة" in event


def test_reporter_extracts_gemini_text_blocks_without_leaking_metadata(monkeypatch):
    from app.agents import reporter_agent as module

    class _GeminiResponse:
        content = [
            {
                "type": "text",
                "text": "عدد الطلاب 120 طالبًا موزعين على برنامجين.",
                "extras": {"signature": "EqQBCqEBAVjVB3s0"},
            },
        ]

    class _FakeLLM:
        def invoke(self, _prompt):
            return _GeminiResponse()

    monkeypatch.setattr(module, "get_llm", lambda _role: _FakeLLM())
    monkeypatch.setattr(module, "active_provider", lambda _settings: "gemini")
    graph = SimpleNamespace(invoke=reporter_agent_node)
    result = _viewer_access().invoke(graph, {
        "question": "كم عدد الطلاب؟",
        "answer": "إجابة أولية",
        "query_results": [{"program_name": "الهندسة", "student_count": 70}],
        "report_scope": "scope",
        "agent_trace": [],
    })

    assert result["answer"] == "عدد الطلاب 120 طالبًا موزعين على برنامجين."
    assert "signature" not in result["answer"]
    assert "'type'" not in result["answer"]


def test_arabic_aliased_columns_read_naturally_in_report_labels():
    state = {
        "question": "أنشئ تقريرًا عن عدد الطلاب",
        "answer": "عدد الطلاب 500",
        "query_results": [
            {"البرنامج": "الهندسة", "عدد_الطلاب": 70},
            {"البرنامج": "الطب", "عدد_الطلاب": 50},
        ],
        "analysis": {
            "summary": "عدد الطلاب 500",
            "metric_labels": {"عدد_الطلاب": "عدد الطلاب"},
            "metrics": {"عدد_الطلاب.sum": 120},
        },
    }
    document = compose_report_document(state, build_report_plan(state))

    assert document.tables[0].column_labels == ["البرنامج", "عدد الطلاب"]
    assert document.metrics[0].label == "المجموع · عدد الطلاب"
