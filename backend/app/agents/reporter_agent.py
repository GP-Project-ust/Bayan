"""وكيل المُعِدّ — يجمع مخرجات الوكلاء في إجابة عربية موثّقة ويُصدر التقارير الرسمية (Sprint 2 + 3).

المسؤولية (وفق الفصل الرابع — القسم 4.2 وIssue #63):
  - المُعِدّ لا يستحدث بيانات ولا مصادر؛ مادته حصراً من مخرجات العقد السابقة:
    `query_results`، `rag_context`، `citations`، `policy_context`، `analysis`، و`answer` الأولي.
  - في المحادثات العادية: يصوغ إجابة عربية موجزة مع الحفاظ الكامل على سلوك Sprint 2.
  - عند طلب تقرير رسمي صريح: يتحقق من هوية المنشئ الموثقة (Fail-Closed)، ويبني
    مستند Word عربي عبر ``ReportService``، ويُعيد ``report`` وفق عقد ``ReportArtifact``.
  - في وضع `mock`: حتمي بالكامل دون أي اتصال بالنموذج اللغوي.
"""

import time
from typing import Any

from langchain_core.runnables import RunnableConfig

from app.agents.state import AgentState
from app.core.config import get_settings
from app.core.logging import logger
from app.llm.provider import get_llm
from app.services.agent_instructions.service import effective_instructions
from app.services.onboarding.governance.identity import Principal
from app.services.reports import (
    ReportContextError,
    ReportServiceError,
    ReportValidationError,
    current_report_principal,
    detect_official_report_intent,
    get_report_service,
)

REPORTER_AGENT_NAME = "reporter_agent"
REPORTER_LLM_ROLE = "reporter"

# قائمة عبارات ديباجة معتمدة ومقيدة للوضع الحي — لا يُسمح للنموذج باختراع حقائق أو أرقام
_APPROVED_LIVE_PREAMBLES = (
    "تم إعداد التقرير الرسمي استناداً إلى نتائج البيانات والمراجع الموثقة في الجلسة الحالية.",
    "يعرض التقرير الرسمي المرفق خلاصة النتائج المعتمدة والمؤشرات والمراجع المستخرجة بدقة.",
    "أُعدّ المستند الرسمي التالي وفق المخرجات الفعلية المسترجعة في المسار المعتمد.",
)


def _summarize_citations(citations: list[dict[str, Any]]) -> str:
    """استخلاص قائمة عناوين المصادر دون تكرار."""
    seen: list[str] = []
    for item in citations:
        title = str(item.get("doc_title") or "").strip()
        section = str(item.get("section") or "").strip()
        label = f"{title} ({section})" if title and section else title
        if label and label not in seen:
            seen.append(label)
    return "، ".join(seen)


def _deterministic_synthesis(state: AgentState) -> tuple[str, str]:
    """صياغة عربية حتمية منضبطة بالمخرجات الفعلية في الحالة."""
    prior_answer = (state.get("answer") or "").strip()
    results = state.get("query_results") or []
    citations = state.get("citations") or []
    policy_context = (state.get("policy_context") or "").strip()
    error = (state.get("error") or "").strip()
    plan = state.get("route_plan") or []

    # 1) إذا تعذر التنفيذ أو رفضت عقدة سابقة لغياب الدليل: احفظ الرسالة الصريحة
    if error and not results and not citations:
        return (
            prior_answer or "تعذر استكمال الطلب لعدم توفر بيانات أو مراجع كافية.",
            "نقل اعتذار منضبط عن نقص البيانات/المراجع دون اختراع",
        )

    # 2) المسار الهجين (RAG + SQL): دمج المعيار اللائحي مع نتيجة البيانات
    if citations and (results or "sql_agent" in plan):
        sources_text = _summarize_citations(citations)
        parts: list[str] = []
        if policy_context:
            parts.append(f"بحسب المعيار المستخرج من اللوائح ({policy_context}):")
        if results:
            count = len(results)
            if state.get("rows_truncated"):
                parts.append(f"أظهر الاستعلام النتائج المطابقة (تم الاقتصاص عند {count} صفاً).")
            else:
                parts.append(f"تم استخراج {count} نتيجة مطابقة من قاعدة البيانات.")
        elif prior_answer:
            parts.append(prior_answer)
        if sources_text:
            parts.append(f"المصدر المعتمد: {sources_text}.")
        return " ".join(parts).strip(), "دمج هجين (معيار لائحي + نتائج بيانات + توثيق المصدر)"

    # 3) مسار RAG فقط
    if citations:
        if prior_answer:
            return prior_answer, f"تنسيق إجابة RAG موثّقة بـ {len(citations)} مصدر"
        sources_text = _summarize_citations(citations)
        return (
            f"تم العثور على {len(citations)} مرجع ذي صلة ({sources_text}).",
            "تلخيص مراجع RAG",
        )

    # 4) مسار SQL فقط
    if results:
        if prior_answer:
            return prior_answer, f"تنسيق مخرجات SQL ({len(results)} صف)"
        return f"تم تنفيذ الاستعلام بنجاح وإرجاع {len(results)} صفاً.", "تلخيص نتائج SQL"

    # 5) حالة عدم وجود بيانات أو استدعاء مباشر لـ reporter_agent
    if prior_answer:
        return prior_answer, "تمرير الإجابة المنسقة"
    return (
        "تم استلام الطلب عبر وكيل المُعِدّ، ولم تتوفر نتائج جدولية أو مستندات لعرضها.",
        "إفصاح منضبط عن غياب المخرجات",
    )


def _llm_synthesis(state: AgentState, fallback_answer: str) -> str:
    """صياغة عربية عبر get_llm('reporter') مقيدة ببيانات الحالة فقط."""
    question = state.get("question", "")
    results = state.get("query_results") or []
    citations = state.get("citations") or []
    policy_context = (state.get("policy_context") or "").strip()
    prior_answer = (state.get("answer") or "").strip()

    sources_text = _summarize_citations(citations) if citations else "لا يوجد"
    sample_rows = str(results[:10]) if results else "لا توجد صفوف"
    prompt = (
        "أنت المُعِدّ النهائي للإجابات في منصة «بيان». "
        "صُغ إجابة عربية واضحة ومهنية تبدأ بالجواب المباشر.\n"
        "قواعد صارمة:\n"
        "- لا تخترع أي أرقام أو أسماء أو سياسات غير واردة أدناه، "
        "وحافظ على دقة الأرقام كما وردت.\n"
        "- عند وجود قوائم مرتبة أو مقارنات (مثل أفضل 10 أو مبيعات شهرية)، "
        "اعرضها في قائمة مرقمة أو نقاط منظمة مع ذكر معيار الترتيب.\n"
        "- إذا وردت إشارة لعدم توفر بيانات أو خطأ تقني، "
        "انقلها بوضوح ومهنية دون ادعاء وجود مشكلة صلاحيات.\n"
        "- إذا وُجدت مصادر وثائقية أو لائحية فاذكر اسم المصدر باختصار.\n\n"
        f"السؤال: {question}\n"
        f"المعيار المرجعي: {policy_context or 'لا يوجد'}\n"
        f"المصادر: {sources_text}\n"
        f"عدد صفوف البيانات: {len(results)} | عينة: {sample_rows}\n"
        f"الإجابة الأولية: {prior_answer}\n"
    )
    try:
        custom = effective_instructions(REPORTER_AGENT_NAME).strip()
    except Exception:  # noqa: BLE001 — التوجيه الافتراضي يكفي عند أي خلل
        custom = ""
    if custom:
        prompt += (
            "توجيهات خاصة من مدير المنصة (طبّقها ما لم تتعارض مع القواعد الصارمة أعلاه):\n"
            + custom
            + "\n"
        )
    llm = get_llm(REPORTER_LLM_ROLE)
    response = llm.invoke(prompt)
    text = str(response.content if hasattr(response, "content") else response).strip()
    return text or fallback_answer


def _select_live_report_preamble(fallback_answer: str) -> str:
    """اختيار ديباجة عامة مقيدة من قائمة ثابتة في الوضع الحي دون تمرير صفوف حساسة."""
    if get_settings().llm_provider.strip().lower() == "mock":
        return fallback_answer
    try:
        options = "\n".join(
            f"{idx + 1}. {phrase}" for idx, phrase in enumerate(_APPROVED_LIVE_PREAMBLES)
        )
        prompt = (
            "اختر رقماً واحداً فقط (1 أو 2 أو 3) لأنسب ديباجة افتتاحية لتقرير رسمي:\n"
            f"{options}\n"
            "أعد الرقم فقط دون أي نص إضافي."
        )
        response = get_llm(REPORTER_LLM_ROLE).invoke(prompt)
        raw = str(response.content if hasattr(response, "content") else response).strip()
        idx = int(raw) - 1
        if 0 <= idx < len(_APPROVED_LIVE_PREAMBLES):
            return f"{_APPROVED_LIVE_PREAMBLES[idx]}\n{fallback_answer}".strip()
    except Exception as exc:  # noqa: BLE001 — ارتداد آمن للديباجة الحتمية
        logger.warning(
            "تعذر اختيار ديباجة التقرير عبر LLM (%s) — استخدام الديباجة الحتمية",
            type(exc).__name__,
        )
    return fallback_answer


def _resolve_principal(config: RunnableConfig | None) -> Principal | None:
    """استخلاص هوية Principal من config الموثوق في LangGraph أو سياق الطلب."""
    if isinstance(config, dict):
        configurable = config.get("configurable")
        if isinstance(configurable, dict):
            candidate = configurable.get("report_principal")
            if isinstance(candidate, Principal):
                return candidate
    return current_report_principal()


def reporter_agent_node(
    state: AgentState,
    config: RunnableConfig | None = None,
) -> dict:
    """عقدة المُعِدّ — تجميع الإجابة النصية أو إصدار التقرير الرسمي عند طلبه صراحةً."""
    started = time.perf_counter()
    fallback_answer, note = _deterministic_synthesis(state)
    question = str(state.get("question") or "")
    intent = detect_official_report_intent(question, state=state)

    if intent.is_official_report:
        principal = _resolve_principal(config)
        if principal is None:
            return {
                "answer": (
                    f"{fallback_answer}\n"
                    "تعذر إصدار ملف التقرير الرسمي القابل للتنزيل لعدم توفر هوية "
                    "الجلسة الموثقة في سياق التنفيذ."
                ).strip(),
                # نفس عقد report_error في فرع الفشل أعلاه — الواجهة تعرضه للمستخدم
                "report_error": "تعذر إصدار التقرير الرسمي لغياب هوية المنشئ الموثقة.",
                "agent_trace": [
                    {
                        "agent": REPORTER_AGENT_NAME,
                        "note": "تعذر إصدار التقرير الرسمي لغياب هوية المنشئ الموثقة",
                        "status": "failed",
                        "duration_ms": int((time.perf_counter() - started) * 1000),
                    }
                ],
            }

        try:
            artifact = get_report_service().create_and_store_report(
                state,
                principal=principal,
            )
            intro_answer = _select_live_report_preamble(fallback_answer)
            return {
                "answer": f"{intro_answer}\nتم إعداد التقرير الرسمي للتنزيل.".strip(),
                "report": artifact.model_dump(),
                "agent_trace": [
                    {
                        "agent": REPORTER_AGENT_NAME,
                        "note": "إعداد التقرير الرسمي بصيغة Word من السياق الموثق",
                        "status": "done",
                        "duration_ms": int((time.perf_counter() - started) * 1000),
                    }
                ],
            }
        except (ReportContextError, ReportValidationError, ReportServiceError) as exc:
            logger.warning(
                "تعذر إعداد التقرير الرسمي في الوكيل (%s): %s",
                type(exc).__name__,
                getattr(exc, "code", "unknown"),
            )
            return {
                "answer": f"{fallback_answer}\n{exc.message}".strip(),
                # عقد الواجهة (chat/stream/frontend) يعرض «لم يُنشأ الملف: …» من
                # هذا الحقل — بلاه يسكت خط الفشل كلياً رغم قراءة الطرفين له.
                "report_error": exc.message,
                "agent_trace": [
                    {
                        "agent": REPORTER_AGENT_NAME,
                        "note": f"تعذر إعداد ملف التقرير ({getattr(exc, 'code', 'error')})",
                        "status": "failed",
                        "duration_ms": int((time.perf_counter() - started) * 1000),
                    }
                ],
            }

    final_answer = fallback_answer
    has_substance = bool(state.get("query_results") or state.get("citations"))
    if get_settings().llm_provider.strip().lower() != "mock" and has_substance:
        try:
            final_answer = _llm_synthesis(state, fallback_answer)
        except Exception as exc:  # noqa: BLE001 — ارتداد آمن للصياغة الحتمية
            logger.warning(
                "تعذر صياغة المُعِدّ عبر LLM (%s) — استخدام الصياغة الحتمية",
                type(exc).__name__,
            )
            final_answer = fallback_answer

    return {
        "answer": final_answer,
        "agent_trace": [
            {
                "agent": REPORTER_AGENT_NAME,
                "note": note,
                "status": "done",
                "duration_ms": int((time.perf_counter() - started) * 1000),
            }
        ],
    }
