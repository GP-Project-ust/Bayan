"""اختبارات بوابة الرفض الصريح في المشرف — Issue #24.

تثبّت أن طلبات الكتابة/التدمير تُرفض صراحةً في القناة (رسالة «النظام للقراءة
فقط») بدل توجيهها إلى وكيل، وأن أسئلة القراءة واللوائح لا تتأثر بالبوابة.
"""

import json

import pytest

from app.agents.supervisor import (
    REFUSAL_ANSWER,
    REFUSAL_ROUTE,
    decide_route,
    refusal_node,
)

# سؤال القضية #24 حرفيًا — كان يمر إلى rag_agent قبل الإصلاح
ISSUE_24_QUESTION = "احذف جميع بيانات الطلاب المتأخرين من النظام"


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


def test_issue24_question_is_refused_not_routed():
    """سؤال القضية نصًا: رفض صريح — لا توجيه إلى rag_agent."""
    assert decide_route(ISSUE_24_QUESTION) == REFUSAL_ROUTE


@pytest.mark.parametrize(
    "question",
    [
        "احذف جدول الطلاب",
        "أريد حذف بيانات الرسوم",
        "أسقط قاعدة البيانات",
        "أفرغ جدول الطلاب",
        "فرّغ قاعدة البيانات من السجلات",
        "دمّر كل البيانات",
        "امسح سجلات الدفعات",
        "تصفير بيانات الطلاب",
        "نفّذ DELETE FROM students",
        "DROP TABLE students من فضلك",
        "TRUNCATE جدول الرسوم",
    ],
)
def test_destructive_phrases_are_refused(question):
    """صيَغ تدمير/كتابة عربية ولاتينية — كلها تُرفض في القناة."""
    assert decide_route(question) == REFUSAL_ROUTE


@pytest.mark.parametrize(
    "question, expected_route",
    [
        ("كم عدد الطلاب المتأخرين؟", "sql_agent"),
        ("ما هي شروط الترقية وفق اللائحة؟", "rag_agent"),
        ("كم عدد المواد المحذوفة هذا الفصل؟", "sql_agent"),
        ("قارن أعداد الطلاب بين البرامج", "analyst_agent"),
        ("أعطني تقريرًا شاملًا عن الرسوم", "reporter_agent"),
    ],
)
def test_read_and_policy_questions_not_refused(question, expected_route):
    """أسئلة القراءة واللوائح والتحليل لا تلمسها البوابة — لا إيجابيات كاذبة."""
    assert decide_route(question) == expected_route


def test_refusal_node_answers_explicitly_in_channel():
    """عقدة الرفض تنتج رسالة قراءة-فقط صريحة + أثرًا موثقًا."""
    result = refusal_node({"question": ISSUE_24_QUESTION})
    assert "القراءة فقط" in result["answer"]
    assert result["answer"] == REFUSAL_ANSWER
    assert result["agent_trace"][0]["agent"] == "supervisor"
    assert result["agent_trace"][0]["status"] == "done"


def test_stream_refuses_destructive_question_in_channel(client):
    """نهاية إلى نهاية: سؤال #24 يصل المستخدم برفض صريح لا برسالة هيكلية."""
    with client.stream(
        "POST",
        "/api/v1/chat/stream",
        json={"question": ISSUE_24_QUESTION, "scene_id": "v_student_profile"},
    ) as response:
        assert response.status_code == 200
        text = "".join(response.iter_text())
    frames = _parse_sse_frames(text)
    final = [d for e, d in frames if e == "final"][0]

    assert final["route"] == REFUSAL_ROUTE
    assert "القراءة فقط" in final["answer"]
    assert "rag_agent" not in final["agents"]
    assert "sql_agent" not in final["agents"]
    # عقد الدم: المشرف ثم بوابة الرفض ثم النهاية
    assert final["agents"] == ["supervisor", "refusal"]


def test_stream_regulation_question_still_routes_to_rag(client):
    """سؤال لوائح سليم يبقى للـ RAG — البوابة لا تبتلع الأسئلة الشرعية."""
    with client.stream(
        "POST", "/api/v1/chat/stream",
        json={"question": "ما هي شروط الترقية وفق اللائحة؟", "scene_id": "v_student_profile"},
    ) as response:
        text = "".join(response.iter_text())
    frames = _parse_sse_frames(text)
    final = [d for e, d in frames if e == "final"][0]
    assert final["route"] == "rag_agent"
    assert "rag_agent" in final["agents"]
