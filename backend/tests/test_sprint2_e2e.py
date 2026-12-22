"""اختبارات تكامل Sprint 2 — تدفق البث SSE لمسار RAG والمسار الهجين بوضع mock."""

import json
from pathlib import Path

from app.api.v1.endpoints import stream as stream_endpoint


def _parse_sse_frames(text: str) -> list[tuple[str, dict]]:
    """تحليل إطارات SSE إلى قائمة (نوع الحدث، حمولة JSON)."""
    frames: list[tuple[str, dict]] = []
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


def _stream_sse(client, payload: dict) -> tuple[int, str, list[tuple[str, dict]]]:
    """استدعاء POST /api/v1/chat/stream وإرجاع الرمز ونوع المحتوى والإطارات."""
    payload = {"scene_id": "v_student_profile", **payload}
    with client.stream("POST", "/api/v1/chat/stream", json=payload) as response:
        content_type = response.headers.get("content-type", "")
        raw_text = "".join(response.iter_text())
        return response.status_code, content_type, _parse_sse_frames(raw_text)


def test_sprint2_stream_rag_policy_mock_flow(client, monkeypatch):
    """مسار RAG المباشر عبر /api/v1/chat/stream يلتزم بعقد SSE في وضع mock."""
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "mock")

    question = (
        "ما الحد الأدنى لمعدل القبول في كليتي الطب البشري والهندسة "
        "وفق لائحة القبول والتسجيل؟"
    )
    status, content_type, frames = _stream_sse(client, {"question": question})

    assert status == 200
    assert content_type.startswith("text/event-stream")
    assert frames[0][0] == "meta"
    assert frames[0][1]["mode"] == "mock"
    assert frames[-1][0] == "final"

    events = [event for event, _ in frames]
    assert "error" not in events

    final = frames[-1][1]
    assert final["route"] == "rag_agent"
    assert "supervisor" in final["agents"]
    assert "rag_agent" in final["agents"]
    assert isinstance(final["answer"], str) and final["answer"].strip()
    assert final.get("table") is None

    # التحقق من عقد CitationItem المجمد عند وجود استشهادات في FinalPayload
    if final.get("citations"):
        for citation in final["citations"]:
            assert isinstance(citation, dict)
            assert citation.get("doc_id")
            assert citation.get("doc_title")
            assert citation.get("excerpt")


def test_sprint2_stream_out_of_scope_trap_clean_sse(client, monkeypatch):
    """سؤال فخ الهلوسة يمر بتدفق SSE سليم دون انهيار أو تسريب جدول."""
    monkeypatch.setenv("LLM_PROVIDER", "mock")

    question = "ما مواعيد رحلات حافلات النقل الجامعي وأسعار تذاكرها وفق اللوائح المعتمدة؟"
    status, _, frames = _stream_sse(
        client,
        {"question": question, "conversation_id": "s2-trap-check"},
    )

    assert status == 200
    assert frames[0][0] == "meta"
    assert frames[0][1]["conversation_id"] == "s2-trap-check"
    assert frames[-1][0] == "final"
    assert frames[-1][1]["route"] == "rag_agent"
    assert frames[-1][1].get("table") is None
    assert all(event != "error" for event, _ in frames)


def test_sprint2_stream_hybrid_question_mock_flow(client, monkeypatch):
    """السؤال الهجين (لوائح + بيانات) يكمل تدفق SSE بنجاح في وضع mock."""
    monkeypatch.setenv("LLM_PROVIDER", "mock")

    question = (
        "وفق لائحة الرسوم الدراسية والسداد، ما نسبة المتأخرات الموجبة للحرمان "
        "ومن الطلاب المعرضون لها حاليًا؟"
    )
    status, _, frames = _stream_sse(client, {"question": question})

    assert status == 200
    assert frames[0][0] == "meta"
    assert frames[-1][0] == "final"
    assert all(event != "error" for event, _ in frames)

    final = frames[-1][1]
    assert final["route"] in {"hybrid", "rag_sql", "rag_agent", "sql_agent"}
    assert "supervisor" in final["agents"]
    assert isinstance(final["answer"], str) and final["answer"].strip()

    if final["route"] in {"hybrid", "rag_sql"}:
        assert "rag_agent" in final["agents"]
        assert "sql_agent" in final["agents"]


def test_sprint2_stream_hybrid_multi_agent_sse_contract(client, monkeypatch):
    """محاكاة مسار هجين كامل (rag_agent + sql_agent) للتحقق من تجميع FinalPayload والجدول."""

    class _FakeHybridGraph:
        def stream(self, initial_state: dict, config: dict | None = None):
            yield {
                "supervisor": {
                    "route": "hybrid",
                    "agent_trace": [
                        {
                            "agent": "supervisor",
                            "note": "توجيه هجين: لائحة + بيانات",
                            "status": "done",
                        }
                    ],
                }
            }
            yield {
                "rag_agent": {
                    "citations": [
                        {
                            "doc_id": "doc-fees-01",
                            "doc_title": "لائحة الرسوم الدراسية والسداد",
                            "section": "المادة 4",
                            "page": 1,
                            "excerpt": "المادة 4: الحرمان عند تجاوز المتأخرات 30%",
                            "score": 0.91,
                        }
                    ],
                    "rag_context": ["المادة 4: الحرمان عند تجاوز المتأخرات 30%"],
                    "agent_trace": [
                        {
                            "agent": "rag_agent",
                            "note": "استرجاع المادة 4 من لائحة الرسوم الدراسية والسداد",
                            "status": "done",
                        }
                    ],
                }
            }
            yield {
                "sql_agent": {
                    "query_results": [
                        {"roll_number": "YU230001", "student_name": "أحمد", "outstanding": 450.0}
                    ],
                    "rows_truncated": False,
                    "answer": "نسبة الحرمان 30% وفق المادة 4، ويوجد طالب واحد متجاوز لها.",
                    "agent_trace": [
                        {
                            "agent": "sql_agent",
                            "note": "استعلام فوق v_fees_summary",
                            "status": "done",
                            "sql": (
                                "SELECT roll_number, student_name, outstanding "
                                "FROM v_fees_summary;"
                            ),
                            "rows_count": 1,
                        }
                    ],
                }
            }

    monkeypatch.setattr(stream_endpoint, "bayan_graph", _FakeHybridGraph())

    status, _, frames = _stream_sse(
        client,
        {"question": "وفق لائحة الرسوم، من المعرضون للحرمان؟", "conversation_id": "hybrid-e2e"},
    )

    assert status == 200
    assert [e for e, _ in frames] == ["meta", "agent_end", "agent_end", "agent_end", "final"]

    agent_cards = [d for e, d in frames if e == "agent_end"]
    assert [card["agent"] for card in agent_cards] == ["supervisor", "rag_agent", "sql_agent"]
    assert agent_cards[2]["rows_count"] == 1

    final = frames[-1][1]
    assert final["conversation_id"] == "hybrid-e2e"
    assert final["route"] == "hybrid"
    assert final["agents"] == ["supervisor", "rag_agent", "sql_agent"]
    assert final["table"] is not None
    assert final["table"]["columns"] == ["roll_number", "student_name", "outstanding"]
    assert final["table"]["rows"] == [["YU230001", "أحمد", 450.0]]
    assert len(final["citations"]) == 1
    assert final["citations"][0]["doc_title"] == "لائحة الرسوم الدراسية والسداد"
    assert "30%" in final["citations"][0]["excerpt"]


def test_sprint2_golden_dataset_covers_25_rag_and_hybrid_cases():
    """التحقق من احتواء golden_dataset على 15 لوائح + 5 فخ هلوسة + 5 هجين."""
    repo_root = Path(__file__).resolve().parents[2]
    dataset_path = repo_root / "evaluation" / "golden_dataset" / "questions.json"
    data = json.loads(dataset_path.read_text(encoding="utf-8"))
    questions = data["questions"]

    s2_direct = [
        q
        for q in questions
        if q.get("sprint") == 2
        and q.get("category") == "rag_policy"
        and not q.get("out_of_scope")
    ]
    s2_traps = [
        q
        for q in questions
        if q.get("sprint") == 2
        and q.get("category") == "rag_policy"
        and q.get("out_of_scope")
    ]
    s2_hybrid = [
        q for q in questions
        if q.get("sprint") == 2 and q.get("category") == "multi_step"
    ]

    assert len(s2_direct) == 15
    assert len(s2_traps) == 5
    assert len(s2_hybrid) == 5

    for q in s2_direct:
        assert q.get("expected_doc")
        assert q.get("expected_keywords")
    for q in s2_hybrid:
        assert q.get("expected_doc")
        assert q.get("expected_sql")
        assert any(
            view in q["expected_sql"]
            for view in ("v_student_profile", "v_fees_summary", "v_program_stats")
        )
