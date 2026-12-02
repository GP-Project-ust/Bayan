"""الـ Supervisor — قائد الوكلاء وموجّههم (الوكيل المحوري في بيان).

المسؤولية (وفق الوثيقة):
  1. يستقبل السؤال العربي ويحلّل نيّته
  2. يقرر المسار: sql_agent / rag_agent / analyst_agent / reporter_agent
  3. للأسئلة المركّبة: ينسّق تنفيذاً متسلسلاً (Sprint 3)
  4. للأسئلة الغامضة: سؤال استيضاح بدل التخمين (Sprint 3)

بوابة الرفض الصريح (Issue #24): طلبات الكتابة/التدمير (حذف، إسقاط، إفراغ،
تصفير، أمثالها) تُرفض صراحةً في القناة عبر عقدة ``refusal_node`` — النظام
للقراءة فقط، والرفض الواضح أفضل تجربةً من تمريرها لوكيل يرد برسالة هيكلية.
(الأمان العميق مكفول أصلًا بحاجز AST ودور bayan_reader للقراءة فقط.)

الوضع الحالي (Sprint 0): توجيه قواعدي حتمي بكلمات مفتاحية —
  سريع ومجاني وقابل للتنبؤ، ويُختبر بلا أي نموذج. يستبدَل بقرار LLM
  حقيقي (مع الثقة والاستيضاح) في Sprint 3 وفق خطة المشروع في مستودع الوثائق.
"""

import re

from app.agents.state import AgentState

SUPERVISOR_NAME = "supervisor"

# مسار الرفض الصريح — عقدة نهاية في القناة لطلبات الكتابة/التدمير (Issue #24)
REFUSAL_ROUTE = "refusal"

# كلمات مفتاحية للتوجيه القاعدي — مرتبة حسب الأولوية (الأدق أولاً)
# بوابة الرفض أولًا: نوايا تدمير/كتابة صريحة (احذف بيانات الطلاب، DROP TABLE...)
_DESTRUCTIVE_KEYWORDS = re.compile(
    r"احذف|حذف|إسقاط|أسقط|تدمير|دمّر|دمر|إتلاف|أتلف|"
    r"إفراغ|أفرغ|افرغ|فرّغ|تفريغ|تصفير|امسح|"
    r"\bDROP\b|\bDELETE\b|\bTRUNCATE\b|\bUPDATE\b|\bINSERT\b",
    re.IGNORECASE,
)
_RAG_KEYWORDS = re.compile(
    r"لائحة|اللوائح|النظام|الأنظمة|السياسة|السياسات|الشروط|شروط|التعليمات|"
    r"لائحة القبول|لائحة الترقية|المنح|الخصم"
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


def supervisor_node(state: AgentState) -> dict:
    """عقدة الـ Supervisor — تقرر أي وكيل يعالج السؤال."""
    question = state.get("question", "")
    route = decide_route(question)
    if route == REFUSAL_ROUTE:
        note = "كشف نية كتابة/حذف — رفض صريح (النظام للقراءة فقط)"
    else:
        note = (
            f"توجيه قاعدي حتمي إلى {route} "
            "(التوجيه الذكي عبر LLM يُفعَّل في Sprint 3)"
        )
    return {
        "route": route,
        "agent_trace": [
            {
                "agent": SUPERVISOR_NAME,
                "note": note,
                "status": "done",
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
