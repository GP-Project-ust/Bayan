"""اختبارات جاهزية المستودع وعقود Sprint 2 المجمّدة (PR #0).

تضمن هذه الاختبارات عدم حدوث انحراف (drift) بين:
  1) نسخ ملف العروض الذكية المكررة (database/ مقابل backend/database/ لنشر Vercel)
  2) عقد CitationItem في الخلفية (Pydantic) والواجهة الأمامية (TypeScript)
  3) الحقول الدستورية لـ AgentState المطلوبة لتنفيذ Sprint 2 بالتوازي
"""

import re
from pathlib import Path
from typing import get_type_hints

import pydantic
import pytest

from app.agents.state import AgentState
from app.core.events import FinalPayload, sse_event
from app.schemas.chat import ChatResponse, CitationItem

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_duplicate_04_views_sql_stays_in_sync():
    """نسختا 04_views.sql (الجذر ونسخة Vercel) يجب أن تبقيا متطابقتين حرفياً."""
    root_views = REPO_ROOT / "database" / "university_demo" / "04_views.sql"
    backend_views = REPO_ROOT / "backend" / "database" / "university_demo" / "04_views.sql"
    assert root_views.exists(), "الملف المرجعي database/university_demo/04_views.sql مفقود"
    assert backend_views.exists(), "نسخة النشر backend/database/university_demo/04_views.sql مفقودة"
    assert root_views.read_text(encoding="utf-8") == backend_views.read_text(encoding="utf-8"), (
        "اختلفت نسختا 04_views.sql — حدّث النسختين معاً لمنع انحراف بيئة النشر"
    )


def test_citation_item_contract_validation():
    """التحقق من قيود نموذج CitationItem الدستوري."""
    item = CitationItem(
        doc_id="reg-01",
        doc_title="لائحة القبول والتسجيل",
        section="المادة 12",
        page=4,
        excerpt="لا يجوز تجاوز نسبة الغياب 25% من مجموع الساعات.",
        score=0.92,
    )
    assert item.doc_title == "لائحة القبول والتسجيل"
    assert item.score == pytest.approx(0.92)

    with pytest.raises(pydantic.ValidationError):
        CitationItem(doc_id="x", doc_title="y", excerpt="z", score=1.5)

    with pytest.raises(pydantic.ValidationError):
        CitationItem(doc_id="x", doc_title="y", excerpt="z", page=0)


def test_citation_item_matches_frontend_typescript_interface():
    """حقول CitationItem في بايثون يجب أن تطابق واجهة TypeScript في frontend/src/types/index.ts."""
    ts_file = REPO_ROOT / "frontend" / "src" / "types" / "index.ts"
    content = ts_file.read_text(encoding="utf-8")
    match = re.search(r"export interface CitationItem\s*\{([^}]+)\}", content)
    assert match, "واجهة CitationItem مفقودة في frontend/src/types/index.ts"
    ts_fields = set(re.findall(r"^\s*([a-zA-Z_][a-zA-Z0-9_]*)\??\s*:", match.group(1), re.M))
    py_fields = set(CitationItem.model_fields.keys())
    assert ts_fields == py_fields, f"عدم تطابق حقول CitationItem: TS={ts_fields} vs PY={py_fields}"


def test_final_payload_and_chat_response_serialize_citations():
    """الحدث الختامي واستجابة المحادثة يدعمان citations اختيارياً وبالتوافق الخلفي."""
    citation = CitationItem(
        doc_id="03_exams_grades",
        doc_title="لائحة الاختبارات والدرجات",
        section="المادة 5",
        page=2,
        excerpt="الحد الأدنى للنجاح هو 50%.",
        score=0.88,
    )
    frame = sse_event(
        "final",
        FinalPayload(
            conversation_id="c-rag-1",
            answer="الحد الأدنى للنجاح 50%.",
            route="rag_agent",
            agents=["supervisor", "rag_agent"],
            citations=[citation],
        ),
    )
    assert "لائحة الاختبارات والدرجات" in frame
    assert '"citations": [' in frame

    resp = ChatResponse(
        conversation_id="c-rag-1",
        question="ما الحد الأدنى للنجاح؟",
        answer="50%",
        citations=[citation],
    )
    assert len(resp.citations) == 1
    assert resp.citations[0].doc_id == "03_exams_grades"


def test_agent_state_exposes_sprint2_frozen_keys():
    """AgentState يحتوي على كل الحقول الدستورية اللازمة للعمل المتوازي في Sprint 2."""
    hints = get_type_hints(AgentState, include_extras=True)
    required_keys = {
        "question",
        "conversation_id",
        "tenant_id",
        "route",
        "route_plan",
        "citations",
        "policy_context",
        "rag_context",
        "agent_trace",
    }
    assert required_keys.issubset(hints.keys())
