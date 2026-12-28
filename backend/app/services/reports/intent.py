"""كشف نية طلب التقرير الرسمي بصورة محافظة داخل نطاق وكيل التقارير.

الملاحظة المعمارية:
  المشرف الحالي (`supervisor.py`) يرسل أسئلة التحليل وطلبات التقرير إلى الخطة نفسها
  (`["sql_agent", "analyst_agent", "reporter_agent"]` مع `route="sql_agent"`)،
  كما تصل كل أسئلة SQL وRAG العادية إلى `reporter_agent`. لذا لا يجوز الاعتماد
  على وجود `reporter_agent` في `route_plan` ولا على مجرد كلمة «تقرير» لإصدار ملف Word.

نقاط التنسيق الموثقة مع المهمة #65:
  1. تمييز نية التقرير الرسمي في المشرف صراحةً عند الطلبات التابعة («حوّلها إلى Word»).
  2. توجيه المسار الهجين (`rag_agent -> sql_agent -> reporter_agent`) ليشمل السياق التحليلي
     عند الحاجة دون تجاوز صامت.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

# نفي صريح لإصدار التقرير أو الملف (يُقيَّم أولاً لمنع التوليد الخاطئ)
_NEGATION_RE = re.compile(
    r"(?:لا\s+(?:تنشئ|تنشىء|تصدر|تصدّر|تعد|تُعد|تولّد|تولد|ترسل|تُصدر|تستخرج|تحول|تحوّل)|"
    r"لا\s+(?:أريد|اريد|نريد|أحتاج|احتاج)|"
    r"بدون|دون|من\s+غير|بلا|ليس|ليست|مش)\s+"
    r"(?:إصدار\s+|إنشاء\s+|إعداد\s+|توليد\s+|تصدير\s+|تحويل(?:ها|ه)?\s+(?:إلى|الى)\s+)?"
    r"(?:أي\s+)?"
    r"(?:تقرير(?:ا|اً)?(?:\s+رسمي(?:ا|اً)?)?|ملف(?:\s+(?:word|وورد|docx|pdf|excel|إكسل|اكسل|xlsx))?|"
    r"مستند(?:ا|اً)?(?:\s+رسمي(?:ا|اً)?)?|وثيقة|تصدير|word|وورد|docx|pdf|بي\s*دي\s*[إا]ف|excel|إكسل|اكسل|xlsx)"
    r"|(?:عرض|إجابة|نص|رد|تحليل)\s+فقط\s+(?:بدون|دون)\s+(?:ملف|تصدير|تقرير|word|وورد|pdf|excel|إكسل|اكسل)",
    re.IGNORECASE,
)

# استفسار عام / تعريفي / تعليمي أو حديث وصفي عن التقارير وليس طلباً لإصدار وثيقة
_META_INQUIRY_RE = re.compile(
    r"^(?:\s*)"
    r"(?:ما\s+(?:هو|هي|معنى|المقصود\s+بـ?|فائدة|الفرق\s+بين|صيغة|محتوى)|"
    r"ماذا\s+(?:يعني|تعني|يتضمن|يشمل)|"
    r"كيف\s+(?:أكتب|اكتب|أعد|اعد|أصمم|اصمم|يُكتب|يكتب|يُعد|يعد|يتم\s+إعداد|يعمل)|"
    r"اشرح\s+(?:لي\s+)?(?:طريقة|كيفية|معنى|مفهوم|عبارة)|"
    r"عرّف|عرف\s+لي)\s+",
    re.IGNORECASE,
)

# إشارة سؤال تعريفي لعبارة مقتبسة عن التقرير
_QUOTED_META_RE = re.compile(
    r"(?:معنى|تفسير|شرح|عبارة|مصطلح|خيار)\s*[\"«'].*(?:تقرير|word|وورد|docx).*[\"»']",
    re.IGNORECASE,
)

# طلب صريح لصيغة Word / DOCX أو PDF أو Excel
_WORD_FORMAT_RE = re.compile(
    r"(?:ملف|مستند|تقرير|بصيغة|صيغة|بتنسيق|تنسيق|نسخة)\s*(?:من\s+)?"
    r"(?:word|وورد|docx|pdf|بي\s*دي\s*[إا]ف|excel|إكسل|اكسل|xlsx)\b"
    r"|\.(?:docx|pdf|xlsx)\b"
    r"|\b(?:word|docx|pdf|excel|xlsx)\s+(?:report|file|document)\b",
    re.IGNORECASE,
)

# طلب صريح لتقرير رسمي أو مستند إداري / رسمي
_OFFICIAL_DOC_RE = re.compile(
    r"(?:تقرير(?:ا|اً)?\s+(?:رسمي(?:ا|اً)?|مؤسسي(?:ا|اً)?|إداري(?:ا|اً)?|مرو[ّ]?س(?:ا|اً)?|"
    r"قابل(?:ا|اً)?\s+(?:للتنزيل|للتحميل|للطباعة)|للتحميل|للتنزيل)|"
    r"التقرير\s+الرسمي|مستند(?:ا|اً)?\s+(?:رسمي(?:ا|اً)?|إداري(?:ا|اً)?)|"
    r"وثيقة\s+رسمية|official\s+report)",
    re.IGNORECASE,
)

# فعل تصدير أو إصدار صريح مقترن بتقرير/مستند
_EXPLICIT_EXPORT_RE = re.compile(
    r"(?:صدّر|صدر|تصدير|أصدر|اصدر|إصدار|اصدار|استخرج|تنزيل|تحميل)\s+"
    r"(?:لي\s+)?(?:هذا\s+)?(?:ال)?(?:تقرير(?:ا|اً)?|مستند(?:ا|اً)?|وثيقة)|"
    r"\bexport\s+(?:an?\s+|the\s+)?(?:official\s+)?report\b",
    re.IGNORECASE,
)

# طلب تابع لتحويل مخرجات المحادثة إلى Word / PDF / Excel أو تقرير رسمي
_FOLLOW_UP_CONVERT_RE = re.compile(
    r"(?:حوّل|حول|اجعل|خلي|خلّي|خل|ضع|صغ|صدّر|صدر|اعمل|سوي|سوّي|أعطني|عطني|نزل|نزّل|حمل|حمّل)\s*"
    r"(?:ها|ه|لي|لنا|ذلك|هذه|النتائج|الإجابة|البيانات|التحليل|الجدول|التقرير|الملف)?\s*"
    r"(?:(?:إلى|الى|في|بصيغة|صيغة|على\s+شكل|كـ?)\s*)?"
    r"(?:ملف\s+|تقرير\s+)?(?:word|وورد|docx|pdf|بي\s*دي\s*[إا]ف|excel|إكسل|اكسل|xlsx|تقرير\s+رسمي|مستند\s+رسمي)"
    r"(?:\s+(?:من\s+فضلك|لو\s+سمحت|الآن|الان|فقط))?\s*[.!؟?]*$"
    r"|^\s*(?:pdf|word|وورد|docx|excel|إكسل|اكسل|xlsx)\s*[.!؟?]*$",
    re.IGNORECASE,
)

# مجرد ذكر كلمة تقرير دون قرينة رسمية/تصدير/Word
_BARE_REPORT_WORD_RE = re.compile(r"تقرير|report", re.IGNORECASE)

# المسارات التي لا يصح إصدار وثيقة فيها أصلاً
_NON_REPORT_ROUTES = frozenset({"refusal", "supervisor"})


@dataclass(frozen=True)
class ReportIntentResult:
    """نتيجة فحص نية التقرير الرسمي مع تبرير واضح وقابل للاختبار."""

    is_official_report: bool
    reason: str
    matched_rule: str
    is_follow_up: bool = False
    needs_supervisor_coordination: bool = False


def detect_official_report_intent(
    question: str,
    *,
    state: Mapping[str, Any] | None = None,
) -> ReportIntentResult:
    """تحديد هل يطلب المستخدم إصدار ملف تقرير رسمي أم محادثة/تحليلاً عادياً.

    القواعد المحافظة:
      1. إذا كان المسار رفضاً أو استشارة عامة مباشرة من المشرف -> لا إصدار.
      2. النفي الصريح يوقف الإصدار فوراً.
      3. الأسئلة التعريفية والتعليمية («كيف أكتب تقريراً؟»، «ما هو التقرير الرسمي؟») -> لا إصدار.
      4. يُقبل فقط الطلب الصريح لوثيقة رسمية أو ملف Word أو تصدير تقرير أو تحويل تابع لـ Word.
      5. مجرد ورود كلمة «تقرير» («أعطني تقرير مختصر في الدردشة») لا يكفي وحده لإصدار DOCX.
    """
    if state is not None:
        route = str(state.get("route") or "").strip().lower()
        if route in _NON_REPORT_ROUTES:
            return ReportIntentResult(
                is_official_report=False,
                reason="المسار الحالي رفض أمني أو استشارة عامة مباشرة من المشرف.",
                matched_rule="blocked_route",
            )

    clean = str(question or "").strip()
    if not clean:
        return ReportIntentResult(
            is_official_report=False,
            reason="السؤال فارغ.",
            matched_rule="empty_question",
        )

    if _NEGATION_RE.search(clean):
        return ReportIntentResult(
            is_official_report=False,
            reason="تضمّن الطلب نفياً صريحاً لإصدار التقرير أو الملف.",
            matched_rule="explicit_negation",
        )

    if _META_INQUIRY_RE.search(clean) or _QUOTED_META_RE.search(clean):
        return ReportIntentResult(
            is_official_report=False,
            reason="السؤال استفسار تعريفي أو تعليمي عن التقارير وليس طلباً لإصدار مستند.",
            matched_rule="meta_inquiry",
        )

    if _FOLLOW_UP_CONVERT_RE.search(clean):
        return ReportIntentResult(
            is_official_report=True,
            reason="طلب تابع صريح لتحويل النتائج إلى ملف Word أو تقرير رسمي.",
            matched_rule="follow_up_convert",
            is_follow_up=True,
            needs_supervisor_coordination=True,
        )

    if _WORD_FORMAT_RE.search(clean):
        return ReportIntentResult(
            is_official_report=True,
            reason="طلب صريح لإخراج مستند بصيغة Word (.docx).",
            matched_rule="explicit_word_format",
        )

    if _OFFICIAL_DOC_RE.search(clean):
        return ReportIntentResult(
            is_official_report=True,
            reason="طلب صريح لتقرير رسمي أو مستند إداري.",
            matched_rule="explicit_official_document",
        )

    if _EXPLICIT_EXPORT_RE.search(clean):
        return ReportIntentResult(
            is_official_report=True,
            reason="طلب صريح لتصدير أو إصدار تقرير.",
            matched_rule="explicit_export",
        )

    if _BARE_REPORT_WORD_RE.search(clean):
        return ReportIntentResult(
            is_official_report=False,
            reason=(
                "ورود كلمة «تقرير» وحدها دون صيغة رسمية أو طلب تصدير Word "
                "يبقى محادثة نصية محافظة (يتطلب تنسيقاً مع #65 إذا لزم توجيه أوسع)."
            ),
            matched_rule="ambiguous_bare_report_word",
            needs_supervisor_coordination=True,
        )

    return ReportIntentResult(
        is_official_report=False,
        reason="سؤال بيانات أو لوائح أو تحليل عادي دون طلب وثيقة رسمية.",
        matched_rule="normal_conversation",
    )
