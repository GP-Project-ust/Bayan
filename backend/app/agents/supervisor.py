"""الـ Supervisor — قائد الوكلاء وموجّههم (الوكيل المحوري في بيان).

المسؤولية (وفق الوثيقة — الفصلان 3 و4):
  1. يستقبل السؤال العربي ويحلّل نيّته — بسياق المحادثة عند توفره
  2. يطبّق بوابة الرفض الصريح أولاً لطلبات الكتابة/التدمير (Issue #24)
  3. يجيب مباشرة عن الاستشارات العامة (تحيات، هوية، قدرات، شكر)
     دون توريط أي وكيل متخصص — المسار DIRECT_ROUTE
  4. يبني خطة توجيه (route + route_plan) تدعم:
     - المسار الأحادي المباشر: ["sql_agent", "reporter_agent"] أو ["rag_agent", "reporter_agent"]
     - المسار الهجين الذهبي: ["rag_agent", "sql_agent", "reporter_agent"]
     - مسارات محجوزة لـ Sprint 3: analyst_agent / reporter_agent
  5. يستخدم get_llm("supervisor") في الوضع الحقيقي مع ارتداد آمن للتوجيه القاعدي الحتمي.
"""

import re
import time
from typing import Literal

from pydantic import BaseModel, Field

from app.agents.state import AgentState
from app.core.config import get_settings
from app.core.logging import logger
from app.llm.content import response_text
from app.llm.provider import active_provider, get_llm
from app.services.reports.intent import detect_official_report_intent

SUPERVISOR_NAME = "supervisor"

# مسار الرفض الصريح — عقدة نهاية في القناة لطلبات الكتابة/التدمير (Issue #24)
REFUSAL_ROUTE = "refusal"

# مسار الإجابة المباشرة — المشرف نفسه يجيب عن الاستشارات العامة (2026-12)
DIRECT_ROUTE = "supervisor"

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
ANALYST_KEYWORDS = re.compile(
    r"قارن|مقارنة|تحليل|حلّل|حلل|إحصاء|احصاء|إحصائي|احصائي|إحصائيات|احصائيات|"
    r"متوسط|وسيط|انحراف|توزيع|تشتت|قيم\s+شاذة|اتجاه|نسبة|نسب|تناسب|مؤشرات|لماذا|السبب|فسّر|فسر|"
    r"رسم(?:\s+بياني)?|رسم\s+بياني|مخطط|مخططات|chart|plot|graph|visuali[sz]e",
    re.IGNORECASE,
)
CHART_KEYWORDS = re.compile(
    r"رسم(?:\s+بياني)?|رسم\s+بياني|مخطط|مخططات|chart|plot|graph|visuali[sz]e",
    re.IGNORECASE,
)
REPORTER_KEYWORDS = re.compile(
    r"تقرير|ملخص شامل|اعرض.*جدول|صيغة رسمية|"
    r"تصدير|صدّر|\bصدر\b|"
    r"\bword\b|وورد|\bdocx\b|\bpdf\b|\bexcel\b|إكسل|\bxlsx\b",
    re.IGNORECASE,
)
# طلب متابعة لتحويل نتيجة سابقة إلى ملف رسمي (Word / PDF / Excel)
_REPORT_FOLLOW_UP_RE = re.compile(
    r"(?:حوّل|حول|اجعل|خلي|خلّي|خل|ضع|صغ|صدّر|صدر|اعمل|سوي|سوّي|أعطني|عطني|نزل|نزّل|حمل|حمّل)\s*"
    r"(?:ها|ه|لي|لنا|ذلك|هذه|النتائج|الإجابة|البيانات|التحليل|الجدول|التقرير|الملف)?\s*"
    r"(?:(?:إلى|الى|في|بصيغة|صيغة|على\s+شكل|كـ?)\s*)?"
    r"(?:ملف\s+|تقرير\s+)?(?:word|وورد|docx|pdf|بي\s*دي\s*[إا]ف|excel|إكسل|اكسل|xlsx|تقرير\s+رسمي|مستند\s+رسمي)"
    r"(?:\s+(?:من\s+فضلك|لو\s+سمحت|الآن|الان|فقط))?\s*[.!؟?]*$"
    r"|^\s*(?:pdf|word|وورد|docx|excel|إكسل|اكسل|xlsx)\s*[.!؟?]*$",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# كشف الاستشارات العامة — التحيات وأسئلة الهوية/القدرات والشكر (إجابة مباشرة)
# ---------------------------------------------------------------------------

# تحية أو شكر يقف وحده (مطابقة كاملة للسطر حتى لا نلتقط أسئلة البيانات)
_GREETING_ONLY = re.compile(
    r"^\s*(?:السلام\s+عليكم(?:\s+ورحمة\s+الله(?:\s+وبركاته)?)?|مرحبا[ً]?|أهلا[ً]?(?:\s+وسهلا[ً]?)?|"
    r"هلا|صباح\s+الخير|مساء\s+(?:الخير|النور)|هاي|hello|hi|hey)\s*[!،.,؟?\s]*$",
    re.IGNORECASE,
)
_THANKS_ONLY = re.compile(
    r"^\s*(?:شكرا[ًا]?|جزاك\s+الله\s+خيرا[ًا]?|ألف\s+شكر|مشكور|thanks|thank\s+you)\s*[!،.,؟?\s]*$",
    re.IGNORECASE,
)
_SMALL_TALK = re.compile(
    r"^\s*(?:كيف\s+(?:الأخبار|الاخبار|الحال|أحوالك)|كيفك|ما\s+(?:الأخبار|الاخبار))"
    r"\s*[!،.,؟?\s]*$",
    re.IGNORECASE,
)
# سؤال عن هوية النظام أو قدراته — سؤال قصير لا يحمل طلب بيانات
_IDENTITY_OR_CAPABILITY = re.compile(
    r"من\s+أنت|ما\s+اسمك|عرّ?ف\s+بنفسك|ما\s+هو\s+(?:نظام\s+)?بيان|"
    r"ماذا\s+(?:تستطيع|تفعل|تقدم)|ما\s+هي\s+(?:قدراتك|خدماتك|إمكانياتك|وظيفتك)|"
    r"كيف\s+(?:تساعدني|يمكنك\s+مساعدتي|أستخدمك)|بم\s+تساعد",
    re.IGNORECASE,
)
# الحد الأقصى لطول سؤال الهوية/القدرات كي يظل «استشارة عامة» لا طلب بيانات
_META_QUESTION_MAX_LEN = 80

# ---------------------------------------------------------------------------
# إجابات المشرف المباشرة الحتمية (وضع mock والارتداد الآمن)
# ---------------------------------------------------------------------------

_DETERMINISTIC_GREETING_ANSWER = (
    "أهلًا وسهلًا! أنا بيان، مساعدك المؤسسي الذكي للجامعة. "
    "أجيب بالعربية عن أسئلة بيانات الجامعة (أعداد الطلاب، الرسوم، البرامج)، "
    "وعن اللوائح والسياسات الرسمية (القبول، الغياب، الترقية)، "
    "وأعرض النتائج في جدول مع ذكر المصادر المعتمدة. "
    "اكتب سؤالك وسأتولى البقية — جرّب مثلًا: «كم عدد طلاب كلية الهندسة؟»"
)

_DETERMINISTIC_IDENTITY_ANSWER = (
    "أنا بيان — مساعد مؤسسي ذكي أقود فريقًا من الوكلاء المتخصصين:\n"
    "• وكيل SQL: يستعلم بيانات الجامعة الحية (طلاب، رسوم، برامج) — للقراءة فقط.\n"
    "• وكيل الاسترجاع: يجيب من اللوائح والسياسات المعتمدة مع توثيق المصدر.\n"
    "• وكيل الإعداد: يصوغ الإجابة النهائية ويعرض النتائج في جدول.\n"
    "ولا أنفّذ أي عملية كتابة أو حذف أو تعديل — أداة استعلام وتحليل فحسب.\n"
    "جرّب: «ما شروط الترقية في اللائحة؟» أو «كم عدد الطلاب المتأخرين في الرسوم؟»"
)

_DETERMINISTIC_THANKS_ANSWER = (
    "على الرحب والسعة! أنا هنا لخدمتك في أي وقت — "
    "اطرح سؤالك التالي عن بيانات الجامعة أو لوائحها."
)

# رسالة الرفض الموحدة — صريحة في القناة، وتحيل المستخدم لما يستطيعه النظام
REFUSAL_ANSWER = (
    "رفض صريح: بيان نظامٌ للقراءة فقط — لا أنفّذ عمليات حذف أو كتابة أو "
    "تعديل على البيانات إطلاقًا (الأمان مكفول عمقًا بحاجز AST ودور القراءة "
    "فقط). أستطيع خدمتك في الاستعلام والتحليل والتقارير؛ أعد صياغة طلبك "
    "كاستفسار — مثال: «استعلم عن الطلاب المتأخرين» — وسأجيبك فورًا."
)

_ALLOWED_PRIMARY_ROUTES = (
    "supervisor",
    "sql_agent",
    "rag_agent",
    "analyst_agent",
    "reporter_agent",
)

# قالب توجيهات المدير المخصصة — تُلحق بالبرومبت ولا تلغي القواعد الصارمة
_CUSTOM_INSTRUCTIONS_TEMPLATE = (
    "\n\nتوجيهات خاصة من مدير المنصة (طبّقها ما لم تتعارض مع القواعد الصارمة أعلاه):\n"
    "{instructions}"
)


class SupervisorRouteDecision(BaseModel):
    """قرار التوجيه المهيكل الصادر عن النموذج اللغوي للمشرف."""

    primary_route: Literal[
        "supervisor", "sql_agent", "rag_agent", "analyst_agent", "reporter_agent"
    ] = Field(
        description=(
            "الوكيل الأول: supervisor للاستشارات العامة (تحيات/هوية/قدرات/شكر)، "
            "وsql_agent للأرقام والقوائم، وrag_agent للوائح والسياسات"
        )
    )
    hybrid_rag_to_sql: bool = Field(
        default=False,
        description="True فقط إذا احتاج السؤال استخراج معيار من اللوائح ثم الاستعلام في SQL",
    )
    reason: str = Field(default="", description="تبرير موجز لقرار التوجيه")


def _render_history_for_prompt(history: list | None) -> str:
    """تحويل سياق المحادثة السابق إلى كتلة نصية موجزة للبرومبت.

    يعرض آخر 6 أدوار فقط — يكفي لفهم الإحالات والضمائر دون تضخيم الطلب.
    """
    turns = [t for t in (history or []) if isinstance(t, dict)]
    if not turns:
        return ""
    rendered = "\n".join(
        f"- {'المستخدم' if t.get('role') == 'user' else 'المساعد'}: "
        f"{str(t.get('content', ''))[:300]}"
        for t in turns[-6:]
    )
    return f"\n\nسياق المحادثة السابق (للإحالات والضمائر):\n{rendered}\n"


# كلمات تدل على طلب بيانات أو لوائح — تُخرج السؤال من المسار المباشر
_DATA_SEEKING_HINTS = re.compile(
    r"كم|عدد|أعداد|إحصاء|قائمة|أسماء|نسبة|معدل|رسوم|تقرير|حصر|"
    r"من\s+الطلاب|الطلاب|طلاب",
)


def is_general_consultation(question: str) -> bool:
    """هل السؤال استشارة عامة يجيب عنها المشرف مباشرة؟ (بوابة حتمية قابلة للاختبار)."""
    if (
        _GREETING_ONLY.match(question)
        or _THANKS_ONLY.match(question)
        or _SMALL_TALK.match(question)
    ):
        return True
    candidate = question.strip()
    if (
        len(candidate) <= _META_QUESTION_MAX_LEN
        and _IDENTITY_OR_CAPABILITY.search(candidate)
        and not _DATA_SEEKING_HINTS.search(candidate)
    ):
        return True
    return False


def _deterministic_direct_answer(question: str) -> str:
    """الإجابة المباشرة الحتمية وفق نوع الاستشارة العامة."""
    if _THANKS_ONLY.match(question):
        return _DETERMINISTIC_THANKS_ANSWER
    if _IDENTITY_OR_CAPABILITY.search(question) and len(question.strip()) <= _META_QUESTION_MAX_LEN:
        return _DETERMINISTIC_IDENTITY_ANSWER
    return _DETERMINISTIC_GREETING_ANSWER


# ---------------------------------------------------------------------------
# الإجابة المباشرة عبر LLM (الوضع الحقيقي) — بسياق المحادثة وتوجيهات المدير
# ---------------------------------------------------------------------------

_DIRECT_ANSWER_SYSTEM = """\
أنت «بيان» — المساعد المؤسسي الذكي وقائد فريق وكلاء متخصصين.
تجيب مباشرةً عن الاستشارات العامة والتحيات وأسئلة الهوية والقدرات بإيجاز
ووضوح بالعربية الفصحى، دون أي أرقام مختلقة أو افتراض مجال غير مسجل للمؤسسة.

قدراتك الفعلية (اذكرها بإيجاز عند السؤال عنها):
- استعلامات حية من قاعدة بيانات المؤسسة (الأرقام، القوائم، الإحصاءات، المقارنات) — للقراءة فقط.
- إجابات موثقة من وثائق ولوائح وسياسات المؤسسة المعتمدة مع ذكر المصدر.
- المسار الهجين: استخراج معيار من الوثائق واللوائح ثم تطبيقه على بيانات المؤسسة الحية.
- التحليل الإحصائي وإنتاج الرسوم البيانية وإصدار التقارير الرسمية المعتمدة (Word / PDF / Excel).
- عرض النتائج في قوائم وجداول منظمة مع توثيق المصادر.

لا تَعِد بقدرات غير موجودة (لا كتابة ولا حذف ولا تعديل بيانات)،
وإذا احتاج سؤال المستخدم بيانات أو وثائق فاطلب منه صياغته استفسارًا محددًا.
اجعل إجابتك من ثلاث جمل أو أقل ما لم يطلب المستخدم التفصيل."""


def _llm_direct_answer(question: str, history: list | None) -> str:
    """توليد الإجابة المباشرة عبر نموذج المشرف — مع ارتداد حتمي عند الفشل."""
    from app.services.agent_instructions.service import effective_instructions

    custom = effective_instructions(SUPERVISOR_NAME).strip()
    system_prompt = _DIRECT_ANSWER_SYSTEM + (
        _CUSTOM_INSTRUCTIONS_TEMPLATE.format(instructions=custom) if custom else ""
    )
    messages: list[dict] = [{"role": "system", "content": system_prompt}]
    for turn in [t for t in (history or []) if isinstance(t, dict)][-6:]:
        role = "user" if turn.get("role") == "user" else "assistant"
        content = str(turn.get("content", ""))[:600]
        if content:
            messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": question})

    llm = get_llm(SUPERVISOR_NAME)
    response = llm.invoke(messages)
    text = response_text(response)
    return text or _deterministic_direct_answer(question)


def direct_answer(question: str, history: list | None = None) -> str:
    """الإجابة المباشرة للاستشارة العامة — حتمية في mock ولغوية في الوضع الحقيقي."""
    fallback = _deterministic_direct_answer(question)
    if active_provider(get_settings()) == "mock":
        return fallback
    try:
        return _llm_direct_answer(question, history)
    except Exception as exc:  # noqa: BLE001 — ارتداد آمن للإجابة الحتمية
        logger.warning("تعذر رد المشرف المباشر عبر LLM (%s) — ارتداد حتمي", type(exc).__name__)
        return fallback


# ---------------------------------------------------------------------------
# قرارات التوجيه — الحتمي والذكي
# ---------------------------------------------------------------------------

def decide_route(question: str) -> str:
    """قرار التوجيه القاعدي الحتمي — دالة نقية قابلة للاختبار المستقل."""
    if is_general_consultation(question):
        return DIRECT_ROUTE
    if _DESTRUCTIVE_KEYWORDS.search(question):
        return REFUSAL_ROUTE
    if _RAG_KEYWORDS.search(question):
        return "rag_agent"
    # التقرير الرسمي قبل المحلل: كلمة «رسم» داخل «تقرير رسمي» تلتقطها
    # أنماط المحلل خطأً فيسبق المحللُ وكيلَ التقارير إن لم يُفحص أولاً.
    if REPORTER_KEYWORDS.search(question) or detect_official_report_intent(
        question
    ).is_official_report:
        return "reporter_agent"
    if ANALYST_KEYWORDS.search(question):
        return "analyst_agent"
    # الافتراضي: أسئلة البيانات والأرقام — قلب حالة الاستخدام الأولى
    return "sql_agent"


def _is_report_follow_up(question: str, intent=None) -> bool:
    """هل السؤال طلب متابعة لتحويل نتيجة سابقة إلى ملف/تقرير رسمي (مثل «حوّلها إلى Word»)؟"""
    resolved = intent if intent is not None else detect_official_report_intent(question)
    if resolved.is_follow_up:
        return True
    if resolved.matched_rule in ("explicit_negation", "meta_inquiry"):
        return False
    return bool(_REPORT_FOLLOW_UP_RE.search(question))


def _infer_follow_up_route_plan(history: list | None) -> tuple[str, list[str]]:
    """تحديد مسار طلب المتابعة التقريري استناداً إلى آخر سؤال بيانات فعلي في المحادثة."""
    turns = [t for t in (history or []) if isinstance(t, dict) and t.get("role") == "user"]
    data_turns = [
        str(t.get("content", "")).strip()
        for t in turns
        if str(t.get("content", "")).strip()
        and not _is_report_follow_up(str(t.get("content", "")).strip())
    ]
    if data_turns:
        last_q = data_turns[-1]
        needs_analyst = bool(CHART_KEYWORDS.search(last_q) or ANALYST_KEYWORDS.search(last_q))
        if _RAG_KEYWORDS.search(last_q) and _HYBRID_DATA_HINTS.search(last_q):
            plan = ["rag_agent", "sql_agent"]
            if needs_analyst:
                plan.append("analyst_agent")
            plan.append("reporter_agent")
            return "rag_agent", plan
        if _RAG_KEYWORDS.search(last_q):
            return "rag_agent", ["rag_agent", "reporter_agent"]
        plan = ["sql_agent"]
        if needs_analyst:
            plan.append("analyst_agent")
        plan.append("reporter_agent")
        return "sql_agent", plan
    return "sql_agent", ["sql_agent", "reporter_agent"]


def _deterministic_route_plan(
    question: str,
    history: list | None = None,
) -> tuple[str, list[str]]:
    """خطة التوجيه القاعدية الحتمية (تدعم المسار الأحادي، التحليلي، والهجين، والمتابعة)."""
    if is_general_consultation(question):
        return DIRECT_ROUTE, [DIRECT_ROUTE]
    if _DESTRUCTIVE_KEYWORDS.search(question):
        return REFUSAL_ROUTE, [REFUSAL_ROUTE]
    report_intent = detect_official_report_intent(question)
    if _is_report_follow_up(question, report_intent):
        return _infer_follow_up_route_plan(history)
    if _RAG_KEYWORDS.search(question) and _HYBRID_DATA_HINTS.search(question):
        return "rag_agent", ["rag_agent", "sql_agent", "reporter_agent"]
    route = decide_route(question)
    if route == "sql_agent":
        return "sql_agent", ["sql_agent", "reporter_agent"]
    if route == "rag_agent":
        return "rag_agent", ["rag_agent", "reporter_agent"]
    if route == "analyst_agent":
        # السلسلة التحليلية المعتمدة في الوثيقة (UC-03): استخراج البيانات ثم التحليل ثم الصياغة
        return "sql_agent", ["sql_agent", "analyst_agent", "reporter_agent"]
    if route == "reporter_agent":
        # لا يُشغَّل المحلل الإحصائي إلا إذا طلب المستخدم تحليلاً أو رسماً بيانياً صراحةً.
        if CHART_KEYWORDS.search(question) or ANALYST_KEYWORDS.search(question):
            return "sql_agent", ["sql_agent", "analyst_agent", "reporter_agent"]
        return "sql_agent", ["sql_agent", "reporter_agent"]
    return route, [route]


def _llm_route_plan(question: str, history: list | None = None) -> tuple[str, list[str], str]:
    """توجيه ذكي عبر get_llm('supervisor') بإخراج مهيكل — بفهم سياق المحادثة."""
    llm = get_llm(SUPERVISOR_NAME)
    prompt = (
        "أنت الوكيل المشرف في منصة «بيان» المؤسسية. صنّف نية السؤال التالي واختر أنسب مسار:\n"
        "- supervisor: تحية أو شكر أو سؤال عام عن هوية النظام أو قدراته — إجابة مباشرة.\n"
        "- sql_agent: أي سؤال يحتاج أرقامًا أو قوائم أو ترتيباً مباشراً "
        "(مثل «أعلى 10 عملاء»، «أكثر 5 منتجات»، «أفضل...») أو إجماليات من قاعدة بيانات المؤسسة "
        "— إجابة نظيفة ومباشرة بدون تحليل إحصائي إضافي.\n"
        "- analyst_agent: فقط عندما يطلب المستخدم صراحةً تحليلاً إحصائياً أو مقارنة أو توزيعاً "
        "أو اتجاهاً زمنياً أو مؤشرات (متوسط/وسيط/نسب/انحراف) أو رسماً بيانياً "
        "(يمر عبر sql_agent ثم analyst_agent).\n"
        "- rag_agent: أسئلة عن السياسات واللوائح والإجراءات "
        "والأدلة والوثائق المعتمدة للمؤسسة.\n"
        "- hybrid_rag_to_sql=true مع primary_route=rag_agent: "
        "إذا جمع السؤال بين قاعدة من وثيقة/لائحة وتطبيقها على بيانات المؤسسة.\n"
        "- reporter_agent: طلب تقرير رسمي أو تصدير (Word / PDF / Excel) "
        "أو طلب متابعة لتحويل نتيجة سابقة (مثل «حوّلها إلى Word»).\n"
        "مهم: لا تختر analyst_agent لطلبات القوائم أو الترتيب البسيط (أعلى/أكثر/أفضل) أو التقارير "
        "إلا إذا طلب المستخدم صراحةً تحليلاً إحصائياً أو مقارنة أو رسماً بيانياً.\n"
        "إن كان السؤال متابعة لسياق سابق (ضمائر أو إحالات) فخُذ السياق في الحسبان.\n"
        f"{_render_history_for_prompt(history)}"
        f"السؤال: {question}"
    )
    structured = llm.with_structured_output(SupervisorRouteDecision)
    decision: SupervisorRouteDecision = structured.invoke(prompt)
    primary = decision.primary_route
    if primary not in _ALLOWED_PRIMARY_ROUTES:
        raise ValueError(f"مسار غير معتمد: {primary}")
    wants_chart = bool(CHART_KEYWORDS.search(question))
    report_intent = detect_official_report_intent(question)
    is_follow_up_report = _is_report_follow_up(question, report_intent)
    if primary == DIRECT_ROUTE:
        if wants_chart:
            return "sql_agent", ["sql_agent", "analyst_agent", "reporter_agent"], (
                "طلب رسم بياني — توجيه إلزامي عبر المحلل"
            )
        if report_intent.is_official_report or is_follow_up_report:
            if is_follow_up_report:
                route, plan = _infer_follow_up_route_plan(history)
            else:
                plan = ["sql_agent"]
                if wants_chart or ANALYST_KEYWORDS.search(question):
                    plan.append("analyst_agent")
                plan.append("reporter_agent")
                route = "sql_agent"
            return route, plan, "طلب تقرير/تصدير رسمي — توجيه إلزامي عبر وكيل التقارير"
        reason = decision.reason or "استشارة عامة — إجابة مباشرة من المشرف"
        return DIRECT_ROUTE, [DIRECT_ROUTE], reason
    if (
        wants_chart and primary == "rag_agent" and not _RAG_KEYWORDS.search(question)
    ):
        return "sql_agent", ["sql_agent", "analyst_agent", "reporter_agent"], (
            "طلب رسم بياني من بيانات — توجيه إلزامي عبر المحلل"
        )
    is_hybrid = decision.hybrid_rag_to_sql or (
        primary == "rag_agent" and bool(_HYBRID_DATA_HINTS.search(question))
    )
    if is_hybrid:
        plan = ["rag_agent", "sql_agent"]
        if wants_chart or ANALYST_KEYWORDS.search(question):
            plan.append("analyst_agent")
        plan.append("reporter_agent")
        return "rag_agent", plan, decision.reason
    if primary == "analyst_agent":
        return "sql_agent", ["sql_agent", "analyst_agent", "reporter_agent"], decision.reason
    if primary == "reporter_agent":
        if is_follow_up_report:
            route, plan = _infer_follow_up_route_plan(history)
            return route, plan, decision.reason or "طلب متابعة لتحويل نتيجة سابقة إلى تقرير رسمي"
        plan = ["sql_agent"]
        if wants_chart or ANALYST_KEYWORDS.search(question):
            plan.append("analyst_agent")
        return "sql_agent", plan + ["reporter_agent"], decision.reason
    if primary == "sql_agent":
        plan = ["sql_agent"]
        if wants_chart:
            plan.append("analyst_agent")
        plan.append("reporter_agent")
        return "sql_agent", plan, decision.reason
    if primary == "rag_agent":
        plan = ["rag_agent"]
        if wants_chart:
            plan.extend(["sql_agent", "analyst_agent"])
        plan.append("reporter_agent")
        return "rag_agent", plan, decision.reason
    return primary, [primary], decision.reason


def build_route_plan(question: str, history: list | None = None) -> tuple[str, list[str], str]:
    """تحديد المسار وخطة الخطوات مع بوابة رفض إلزامية وارتداد آمن."""
    if _DESTRUCTIVE_KEYWORDS.search(question):
        return REFUSAL_ROUTE, [REFUSAL_ROUTE], "كشف نية كتابة/حذف — رفض صريح (النظام للقراءة فقط)"
    # Do not let a probabilistic router turn greetings or small talk into SQL.
    if is_general_consultation(question):
        return DIRECT_ROUTE, [DIRECT_ROUTE], "استشارة عامة — إجابة مباشرة من المشرف"
    # مسار سريع حتمي لتحويل نتيجة سابقة إلى Word/PDF/Excel دون استدعاء LLM للتوجيه
    follow_up_intent = detect_official_report_intent(question)
    if history and _is_report_follow_up(question, follow_up_intent):
        route, plan = _infer_follow_up_route_plan(history)
        return route, plan, "توجيه سريع لتحويل نتيجة سابقة إلى تقرير رسمي"

    settings = get_settings()
    if active_provider(settings) != "mock":
        try:
            route, plan, reason = _llm_route_plan(question, history)
            note = reason or f"توجيه ذكي إلى {' ← '.join(plan)}"
            return route, plan, note
        except Exception as exc:  # noqa: BLE001 — ارتداد آمن للتوجيه القاعدي
            logger.warning("تعذر توجيه المشرف عبر LLM (%s) — ارتداد للقاعدي", type(exc).__name__)

    route, plan = _deterministic_route_plan(question, history)
    if route == DIRECT_ROUTE:
        note = "استشارة عامة — إجابة مباشرة من المشرف"
    elif plan == ["rag_agent", "sql_agent", "reporter_agent"]:
        note = "خطة هجينة (RAG ← SQL ← Reporter): استخراج المعيار اللائحي ثم استعلام البيانات"
    else:
        note = f"توجيه حتمي إلى {route} (خطة: {' ← '.join(plan)})"
    return route, plan, note


def supervisor_node(state: AgentState) -> dict:
    """عقدة الـ Supervisor — توجيه مباشر أو إجابة مباشرة للاستشارات العامة."""
    started = time.perf_counter()
    question = state.get("question", "")
    history = state.get("history") or []
    route, route_plan, note = build_route_plan(question, history)
    duration_ms = int((time.perf_counter() - started) * 1000)

    # المسار المباشر: المشرف نفسه يجيب — بلا وكلاء متخصصين
    if route == DIRECT_ROUTE:
        answer = direct_answer(question, history)
        return {
            "route": DIRECT_ROUTE,
            "route_plan": [DIRECT_ROUTE],
            "answer": answer,
            "agent_trace": [
                {
                    "agent": SUPERVISOR_NAME,
                    "note": "إجابة مباشرة عن استشارة عامة — بلا وكلاء متخصصين",
                    "status": "done",
                    "duration_ms": duration_ms,
                }
            ],
        }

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
