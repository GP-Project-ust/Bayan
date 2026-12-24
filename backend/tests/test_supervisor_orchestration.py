"""اختبارات تنسيق المشرف والمخطط الهجين ووكيل المُعِدّ وربط /api/v1/documents (Issue #52)."""

import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.agents.graph import bayan_graph
from app.agents.reporter_agent import reporter_agent_node
from app.agents.supervisor import (
    REFUSAL_ROUTE,
    SupervisorRouteDecision,
    build_route_plan,
)
from app.main import app


def _parse_sse_frames(text: str) -> list[tuple[str, dict]]:
    frames = []
    for block in text.split("\n\n"):
        block = block.strip()
        if not block:
            continue
        event, data = None, None
        for line in block.split("\n"):
            if line.startswith("event: "):
                event = line[7:].strip()
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if event:
            frames.append((event, data or {}))
    return frames


def test_documents_router_is_mounted_and_protected():
    """نقاط /api/v1/documents مربوطة في التطبيق وترفض الطلب غير المصادق بـ 401."""
    client = TestClient(app)
    resp = client.get("/api/v1/documents")
    assert resp.status_code == 401


def test_supervisor_builds_hybrid_plan_for_policy_plus_data_question():
    """سؤال يجمع اللائحة وبيانات الطلاب ينتج خطة هجينة RAG -> SQL -> Reporter."""
    route, plan, _ = build_route_plan("من الطلاب المتجاوزين لنسبة الغياب المسموحة في اللائحة؟")
    assert route == "rag_agent"
    assert plan == ["rag_agent", "sql_agent", "reporter_agent"]


def test_supervisor_builds_analytical_chain_for_uc03_questions():
    """سؤال تحليلي أو تقريري ينتج السلسلة المعتمدة في UC-03: SQL -> Analyst -> Reporter."""
    route, plan, _ = build_route_plan("قارن أعداد الطلاب بين البرامج وحلل الاتجاه")
    assert route == "sql_agent"
    assert plan == ["sql_agent", "analyst_agent", "reporter_agent"]


def test_chart_request_always_includes_analyst_agent():
    """طلب رسم بياني يجب أن يمر عبر analyst_agent وإلا لن يُنتج الرسم."""
    route, plan, _ = build_route_plan("ارسم رسم بياني لعدد الطلاب حسب البرنامج")
    assert route == "sql_agent"
    assert "analyst_agent" in plan
    assert plan == ["sql_agent", "analyst_agent", "reporter_agent"]


def test_llm_cannot_drop_analyst_from_chart_request(monkeypatch):
    fake_settings = SimpleNamespace(llm_provider="ollama")
    monkeypatch.setattr("app.agents.supervisor.get_settings", lambda: fake_settings)

    class _FakeStructured:
        def invoke(self, _prompt):
            return SupervisorRouteDecision(
                primary_route="sql_agent",
                hybrid_rag_to_sql=False,
                reason="سؤال بيانات",
            )

    class _FakeLLM:
        def with_structured_output(self, _schema):
            return _FakeStructured()

    monkeypatch.setattr("app.agents.supervisor.get_llm", lambda _role: _FakeLLM())
    route, plan, _ = build_route_plan("أعطني مخطط أعمدة لعدد الطلاب في كل برنامج")
    assert route == "sql_agent"
    assert plan == ["sql_agent", "analyst_agent", "reporter_agent"]


def test_reporter_llm_uses_valid_reporter_role(monkeypatch):
    from app.agents.reporter_agent import _llm_synthesis

    roles: list[str] = []

    class _Response:
        content = "إجابة منسقة"

    class _FakeLLM:
        def invoke(self, _prompt):
            return _Response()

    def fake_get_llm(role):
        roles.append(role)
        return _FakeLLM()

    monkeypatch.setattr("app.agents.reporter_agent.get_llm", fake_get_llm)
    monkeypatch.setattr(
        "app.agents.reporter_agent.effective_instructions", lambda _agent: "",
    )
    answer = _llm_synthesis(
        {"question": "كم عدد الطلاب؟", "query_results": [{"student_count": 5}]},
        "إجابة احتياطية",
    )
    assert roles == ["reporter"]
    assert answer == "إجابة منسقة"


def test_supervisor_llm_structured_routing_and_safe_fallback(monkeypatch):
    """التوجيه الذكي عبر LLM يعمل في الوضع الحقيقي ويرتد بأمان عند التعطل."""
    fake_settings = SimpleNamespace(llm_provider="ollama")
    monkeypatch.setattr("app.agents.supervisor.get_settings", lambda: fake_settings)

    class _FakeStructured:
        def invoke(self, _prompt):
            return SupervisorRouteDecision(
                primary_route="rag_agent",
                hybrid_rag_to_sql=True,
                reason="يتطلب استخراج نسبة من اللائحة ثم استعلام الطلاب",
            )

    class _FakeLLM:
        def with_structured_output(self, _schema):
            return _FakeStructured()

    monkeypatch.setattr("app.agents.supervisor.get_llm", lambda _role: _FakeLLM())
    route, plan, note = build_route_plan("اعرض الطلاب المخالفين")
    assert route == "rag_agent"
    assert plan == ["rag_agent", "sql_agent", "reporter_agent"]
    assert "نسبة" in note

    # عند فشل LLM: ارتداد آمن للتوجيه القاعدي دون إسقاط الطلب
    def _boom(_role):
        raise RuntimeError("llm down")

    monkeypatch.setattr("app.agents.supervisor.get_llm", _boom)
    route2, plan2, _ = build_route_plan("كم عدد الطلاب؟")
    assert route2 == "sql_agent"
    assert plan2 == ["sql_agent", "reporter_agent"]

    # بوابة الرفض الصريح تسبق أي استدعاء للـ LLM
    route3, plan3, _ = build_route_plan("احذف جدول الطلاب")
    assert route3 == REFUSAL_ROUTE
    assert plan3 == [REFUSAL_ROUTE]


def test_golden_hybrid_flow_passes_policy_context_and_streams_both_outputs(monkeypatch, client):
    """المسار الهجين الذهبي: RAG -> SQL -> Reporter يبث citations وtable معاً في SSE."""
    captured_sql_inputs: list[dict] = []

    def _fake_rag(state):
        return {
            "rag_context": ["[لائحة الحضور — المادة 7] الحد الأقصى للغياب المسموح 25%."],
            "citations": [
                {
                    "doc_id": "doc-att-1",
                    "doc_title": "لائحة الحضور والغياب",
                    "section": "المادة 7",
                    "page": 3,
                    "excerpt": "الحد الأقصى للغياب المسموح 25% من مجموع الساعات.",
                    "score": 0.94,
                }
            ],
            "policy_context": "الحد الأقصى للغياب المسموح 25%",
            "answer": "الحد الأقصى للغياب المسموح 25%.",
            "agent_trace": [{"agent": "rag_agent", "note": "استرجاع معيار 25%", "status": "done"}],
        }

    def _fake_sql(state):
        captured_sql_inputs.append(
            {"question": state.get("question"), "policy_context": state.get("policy_context")}
        )
        return {
            "sql_query": "SELECT student_no, student_name FROM v_student_profile LIMIT 1000",
            "query_results": [
                {"student_no": "2024001", "student_name": "أحمد علي"},
                {"student_no": "2024002", "student_name": "سارة محمد"},
            ],
            "rows_truncated": False,
            "answer": "تم استخراج 2 طالب.",
            "agent_trace": [
                {
                    "agent": "sql_agent",
                    "note": "تنفيذ قراءة فقط (2 صف)",
                    "status": "done",
                    "sql": "SELECT student_no, student_name FROM v_student_profile LIMIT 1000",
                    "rows_count": 2,
                }
            ],
        }

    monkeypatch.setattr("app.agents.graph.rag_agent_node", _fake_rag)
    monkeypatch.setattr("app.agents.graph.sql_agent_node", _fake_sql)

    # إعادة بناء المخطط مع العقد المحقونة للاختبار
    from langgraph.graph import END, START, StateGraph

    from app.agents.analyst_agent import analyst_agent_node
    from app.agents.graph import route_after_rag, route_after_sql
    from app.agents.state import AgentState
    from app.agents.supervisor import refusal_node, route_from_supervisor, supervisor_node

    g = StateGraph(AgentState)
    g.add_node("supervisor", supervisor_node)
    g.add_node("refusal", refusal_node)
    g.add_node("sql_agent", _fake_sql)
    g.add_node("rag_agent", _fake_rag)
    g.add_node("analyst_agent", analyst_agent_node)
    g.add_node("reporter_agent", reporter_agent_node)
    g.add_edge(START, "supervisor")
    g.add_conditional_edges(
        "supervisor",
        route_from_supervisor,
        {
            REFUSAL_ROUTE: "refusal",
            "sql_agent": "sql_agent",
            "rag_agent": "rag_agent",
            "analyst_agent": "analyst_agent",
            "reporter_agent": "reporter_agent",
        },
    )
    g.add_conditional_edges(
        "rag_agent",
        route_after_rag,
        {"sql_agent": "sql_agent", "reporter_agent": "reporter_agent", END: END},
    )
    g.add_conditional_edges(
        "sql_agent",
        route_after_sql,
        {"reporter_agent": "reporter_agent", END: END},
    )
    g.add_edge("refusal", END)
    g.add_edge("analyst_agent", END)
    g.add_edge("reporter_agent", END)
    compiled = g.compile()

    monkeypatch.setattr("app.api.v1.endpoints.stream.bayan_graph", compiled)

    # client: عميل conftest المصادق مسبقاً — المحادثة محمية (ADR-009)
    with client.stream(
        "POST",
        "/api/v1/chat/stream",
        json={
            "question": "من الطلاب المتجاوزين لنسبة الغياب المسموحة في اللائحة؟",
            "scene_id": "v_student_profile",
        },
    ) as resp:
        assert resp.status_code == 200
        frames = _parse_sse_frames("".join(resp.iter_text()))

    final = [d for e, d in frames if e == "final"][0]
    assert final["agents"] == ["supervisor", "rag_agent", "sql_agent", "reporter_agent"]
    assert final["table"] is not None
    assert len(final["table"]["rows"]) == 2
    assert len(final["citations"]) == 1
    assert final["citations"][0]["doc_title"] == "لائحة الحضور والغياب"
    assert "25%" in final["answer"]
    assert captured_sql_inputs[0]["policy_context"] == "الحد الأقصى للغياب المسموح 25%"


def test_compiled_bayan_graph_routes_sql_through_reporter():
    """التحقق من أن المخطط الفعلي bayan_graph يمرر مسار SQL إلى reporter_agent."""
    state = bayan_graph.invoke(
        {
            "question": "كم عدد الطلاب في كل كلية؟",
            "conversation_id": "test-orch-sql",
            "tenant_id": "university-demo",
            "agent_trace": [],
            "citations": [],
        }
    )
    agents = [step["agent"] for step in state["agent_trace"]]
    assert agents[0] == "supervisor"
    assert "sql_agent" in agents
    assert agents[-1] == "reporter_agent"


def test_reporter_keywords_match_export_formats_without_false_positive_on_masdar():
    """REPORTER_KEYWORDS تلتقط Word/PDF/Excel/تصدير ولا تنخدع بكلمة «مصدر»."""
    from app.agents.supervisor import _DIRECT_ANSWER_SYSTEM, REPORTER_KEYWORDS, decide_route

    for q in (
        "أعطني ملف Word بأعداد الطلاب",
        "تصدير البيانات بصيغة PDF",
        "جهز ملف Excel بالرسوم المتأخرة",
        "تصدير نتائج الطلاب",
    ):
        assert REPORTER_KEYWORDS.search(q), f"Expected match for: {q}"
        assert decide_route(q) == "reporter_agent"

    assert not REPORTER_KEYWORDS.search("اذكر المصدر المعتمد للنتائج")
    assert "ولا رسوم بيانية" not in _DIRECT_ANSWER_SYSTEM


def test_follow_up_convert_to_word_uses_history_route():
    """طلبات المتابعة مثل «حوّلها إلى Word» ترث المسار المناسب من آخر سؤال في المحادثة."""
    sql_history = [
        {"role": "user", "content": "كم عدد طلاب كلية الهندسة؟"},
        {"role": "assistant", "content": "يبلغ عدد طلاب كلية الهندسة 120 طالباً."},
    ]
    route, plan, _ = build_route_plan("حوّلها إلى Word", history=sql_history)
    assert route == "sql_agent"
    assert plan == ["sql_agent", "analyst_agent", "reporter_agent"]

    rag_history = [
        {"role": "user", "content": "ما شروط القبول في اللائحة؟"},
        {"role": "assistant", "content": "شروط القبول وفق اللائحة هي..."},
    ]
    route, plan, _ = build_route_plan("حوّلها إلى Word", history=rag_history)
    assert route == "rag_agent"
    assert plan == ["rag_agent", "reporter_agent"]

    hybrid_history = [
        {"role": "user", "content": "من الطلاب المتجاوزين لنسبة الغياب المسموحة في اللائحة؟"},
        {"role": "assistant", "content": "يوجد 5 طلاب متجاوزين."},
    ]
    route, plan, _ = build_route_plan("صدّرها بصيغة PDF", history=hybrid_history)
    assert route == "rag_agent"
    assert plan == ["rag_agent", "sql_agent", "analyst_agent", "reporter_agent"]


def test_llm_cannot_swallow_follow_up_word_request_into_direct_route(monkeypatch):
    """حتى لو صنّف النموذج طلب «حوّلها إلى Word» كـ supervisor، يُوجَّه إلزامياً للتقرير."""
    fake_settings = SimpleNamespace(llm_provider="ollama")
    monkeypatch.setattr("app.agents.supervisor.get_settings", lambda: fake_settings)

    class _FakeStructured:
        def invoke(self, _prompt):
            return SupervisorRouteDecision(
                primary_route="supervisor",
                hybrid_rag_to_sql=False,
                reason="محادثة عامة",
            )

    class _FakeLLM:
        def with_structured_output(self, _schema):
            return _FakeStructured()

    monkeypatch.setattr("app.agents.supervisor.get_llm", lambda _role: _FakeLLM())
    route, plan, _ = build_route_plan(
        "حوّلها إلى Word",
        history=[{"role": "user", "content": "كم عدد الطلاب في كل كلية؟"}],
    )
    assert route == "sql_agent"
    assert plan == ["sql_agent", "analyst_agent", "reporter_agent"]
