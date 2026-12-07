"""الـ Supervisor — قائد الوكلاء وموجّههم (الوكيل المحوري في بيان).

المسؤولية (وفق الوثيقة — الفصلان 3 و4):
  1. يستقبل السؤال العربي ويحلّل نيّته
  2. يطبّق بوابة الرفض الصريح أولاً لطلبات الكتابة/التدمير (Issue #24)
  3. يبني خطة توجيه (route + route_plan) تدعم:
     - المسار الأحادي المباشر: ["sql_agent", "reporter_agent"] أو ["rag_agent", "reporter_agent"]
     - المسار الهجين الذهبي: ["rag_agent", "sql_agent", "reporter_agent"]
     - مسارات محجوزة لـ Sprint 3: analyst_agent / reporter_agent
  4. يستخدم get_llm("supervisor") في الوضع الحقيقي مع ارتداد آمن للتوجيه القاعدي الحتمي.
"""

import re
import time
from typing import Literal

from pydantic import BaseModel, Field

from app.agents.state import AgentState
from app.core.config import get_settings
from app.core.logging import logger
from app.llm.provider import get_llm

SUPERVISOR_NAME = "supervisor"

# مسار الرفض الصريح — عقدة نهاية في القناة لطلبات الكتابة/التدمير (Issue #24)
REFUSAL_ROUTE = "refusal"

# كلمات مفتاحية للتوجيه القاعدي — مرتبة حسب الأولوية (الأدق أولاً)
_DESTRUCTIVE_KEYWORDS = re.compile(
    r"احذف|حذف|إسقاط|أسقط|تدمير|دمّر|دمر|إتلاف|أتلف|"
    r"إفراغ|أفرغ|افرغ|فرّغ|تفريغ|تصفير|امسح|"
    r"\bDROP\b|\bDELETE\b|\bTRUNCATE\b|\bUPDATE\b|\bINSERT\b",
    re.IGNORECASE,
)
_RAG_KEYWORDS = re.compile(
    r"لائحة|اللوائح|النظام|الأنظمة|السياسة|السياسات|الشروط|شروط|التعليمات|"
    r"لائحة القبول|لائحة الترقية|المنح|الخصم|المسموح|المسموحة"
)
_HYBRID_DATA_HINTS = re.compile(
    r"من\s+الطلاب|الطلاب\s+الذين|الطلاب\s+المتجاوزين|المتجاوزين|المخالفين|"
    r"المستحقين|المتأخرين|قائمة\s+الطلاب|كم\s+عدد\s+الطلاب|اعرض\s+الطلاب|أظهر\s+الطلاب"
)
ANALYST_KEYWORDS = re.compile(r"قارن|مقارنة|تحليل|حلّل|اتجاه|نسبة|أعلى|أقل|لماذا|السبب")
REPORTER_KEYWORDS = re.compile(r"تقرير|ملخص شامل|اعرض.*جدول|صيغة رسمية")

# رسالة الرفض الموحدة — صريحة في القناة، وتحيل المستخدم لما يستطيعه النظام
REFUSAL_ANSWER = (
    "رفض صريح: بيان نظامٌ للقراءة فقط — لا أنفّذ عمليات حذف أو كتابة أو "
    "تعديل على البيانات إطلاقًا (الأمان مكفول عمقًا بحاجز AST ودور القراءة "
    "فقط). أستطيع خدمتك في الاستعلام والتحليل والتقارير؛ أعد صياغة طلبك "
    "كاستفسار — مثال: «استعلم عن الطلاب المتأخرين» — وسأجيبك فورًا."
)

_ALLOWED_PRIMARY_ROUTES = ("sql_agent", "rag_agent", "analyst_agent", "reporter_agent")


class SupervisorRouteDecision(BaseModel):
    """قرار التوجيه المهيكل الصادر عن النموذج اللغوي للمشرف."""

    primary_route: Literal["sql_agent", "rag_agent", "analyst_agent", "reporter_agent"] = Field(
        description="الوكيل الأول الذي يبدأ التنفيذ"
    )
    hybrid_rag_to_sql: bool = Field(
        default=False,
        description="True فقط إذا احتاج السؤال استخراج معيار من اللوائح ثم الاستعلام في SQL",
    )
    reason: str = Field(default="", description="تبرير موجز لقرار التوجيه")


def decide_route(question: str) -> str:
    """قرار التوجيه القاعدي الحتمي — دالة نقية قابلة للاختبار المستقل."""
    if _DESTRUCTIVE_KEYWORDS.search(question):
        return REFUSAL_ROUTE
    if _RAG_KEYWORDS.search(question):
        return "rag_agent"
    if ANALYST_KEYWORDS.search(question):
        return "analyst_agent"
    if REPORTER_KEYWORDS.search(question):
        return "reporter_agent"
    # الافتراضي: أسئلة البيانات والأرقام — قلب حالة الاستخدام الأولى
    return "sql_agent"


def _deterministic_route_plan(question: str) -> tuple[str, list[str]]:
    """خطة التوجيه القاعدية الحتمية (تدعم المسار الأحادي والهجين)."""
    if _DESTRUCTIVE_KEYWORDS.search(question):
        return REFUSAL_ROUTE, [REFUSAL_ROUTE]
    if _RAG_KEYWORDS.search(question) and _HYBRID_DATA_HINTS.search(question):
        return "rag_agent", ["rag_agent", "sql_agent", "reporter_agent"]
    route = decide_route(question)
    if route == "sql_agent":
        return "sql_agent", ["sql_agent", "reporter_agent"]
    if route == "rag_agent":
        return "rag_agent", ["rag_agent", "reporter_agent"]
    return route, [route]


def _llm_route_plan(question: str) -> tuple[str, list[str], str]:
    """توجيه ذكي عبر get_llm('supervisor') بإخراج مهيكل."""
    llm = get_llm(SUPERVISOR_NAME)
    prompt = (
        "أنت الوكيل المشرف في نظام «بيان» الجامعي. صنّف نية السؤال التالي واختر المسار:\n"
        "- sql_agent: أسئلة أرقام وإحصاءات وقوائم طلاب ورسوم وبرامج من قاعدة البيانات.\n"
        "- rag_agent: أسئلة عن اللوائح والسياسات والشروط والأنظمة الجامعية.\n"
        "- hybrid_rag_to_sql=true مع primary_route=rag_agent: إذا جمع السؤال بين قاعدة لائحية "
        "(مثل نسبة الغياب المسموحة أو شروط الترقية) وطلب بيانات/أسماء طلاب من القاعدة.\n"
        "- analyst_agent: طلبات مقارنة إحصائية أو تحليل اتجاهات.\n"
        "- reporter_agent: طلب تقرير شامل بصيغة رسمية.\n\n"
        f"السؤال: {question}"
    )
    structured = llm.with_structured_output(SupervisorRouteDecision)
    decision: SupervisorRouteDecision = structured.invoke(prompt)
    primary = decision.primary_route
    if primary not in _ALLOWED_PRIMARY_ROUTES:
        raise ValueError(f"مسار غير معتمد: {primary}")
    is_hybrid = decision.hybrid_rag_to_sql or (
        primary == "rag_agent" and bool(_HYBRID_DATA_HINTS.search(question))
    )
    if is_hybrid:
        return "rag_agent", ["rag_agent", "sql_agent", "reporter_agent"], decision.reason
    if primary in ("sql_agent", "rag_agent"):
        return primary, [primary, "reporter_agent"], decision.reason
    return primary, [primary], decision.reason


def build_route_plan(question: str) -> tuple[str, list[str], str]:
    """تحديد المسار وخطة الخطوات مع بوابة رفض إلزامية وارتداد آمن."""
    if _DESTRUCTIVE_KEYWORDS.search(question):
        return REFUSAL_ROUTE, [REFUSAL_ROUTE], "كشف نية كتابة/حذف — رفض صريح (النظام للقراءة فقط)"

    settings = get_settings()
    if settings.llm_provider.strip().lower() != "mock":
        try:
            route, plan, reason = _llm_route_plan(question)
            note = reason or f"توجيه ذكي إلى {' ← '.join(plan)}"
            return route, plan, note
        except Exception as exc:  # noqa: BLE001 — ارتداد آمن للتوجيه القاعدي
            logger.warning("تعذر توجيه المشرف عبر LLM (%s) — ارتداد للقاعدي", type(exc).__name__)

    route, plan = _deterministic_route_plan(question)
    if plan == ["rag_agent", "sql_agent", "reporter_agent"]:
        note = "خطة هجينة (RAG ← SQL ← Reporter): استخراج المعيار اللائحي ثم استعلام البيانات"
    else:
        note = f"توجيه حتمي إلى {route} (خطة: {' ← '.join(plan)})"
    return route, plan, note


def supervisor_node(state: AgentState) -> dict:
    """عقدة الـ Supervisor — تقرر المسار وخطة الخطوات المتتابعة."""
    started = time.perf_counter()
    question = state.get("question", "")
    route, route_plan, note = build_route_plan(question)
    duration_ms = int((time.perf_counter() - started) * 1000)
    return {
        "route": route,
        "route_plan": route_plan,
        "agent_trace": [
            {
                "agent": SUPERVISOR_NAME,
                "note": note,
                "status": "done",
                "duration_ms": duration_ms,
            }
        ],
    }


def refusal_node(state: AgentState) -> dict:
    """عقدة الرفض الصريح — نهاية القناة لطلبات الكتابة/التدمير (Issue #24)."""
    return {
        "answer": REFUSAL_ANSWER,
        "agent_trace": [
            {
                "agent": SUPERVISOR_NAME,
                "note": "بوابة الرفض الصريح: طلب كتابة/تدمير — النظام للقراءة فقط",
                "status": "done",
            }
        ],
    }


def route_from_supervisor(state: AgentState) -> str:
    """دالة التوجيه الشرطي — تُقرأ من قبل LangGraph لاختيار الحافة."""
    return state.get("route", "sql_agent")
