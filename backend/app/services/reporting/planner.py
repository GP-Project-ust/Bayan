"""Deterministic report planning from the user request and released evidence.

The planner never queries data and never invents content. It converts the
request plus already-computed analysis/chart/table facts into a small,
verifiable plan that the composer and exporters can follow.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Mapping, Sequence

_COMMAND = re.compile(
    r"^(?:من\s+فضلك\s+|لو\s+سمحت\s+)?"
    r"(?:أنشئ|انشئ|إنشاء|انشاء|أنشأ|انشأ|اعمل|أعد|اعد|جهّز|جهز|اكتب|سوّ|سوي|أريد|اريد|أعطني|اعطني)\s+",
    re.IGNORECASE,
)
_REPORT_WORD = re.compile(r"^(?:لي\s+)?(?:تقرير(?:ًا|اً|ا)?|تقريرا|تقرير)\s*", re.IGNORECASE)
_TOPIC_LAM = re.compile(
    r"^ل(?=(?:عدد|قائمة|قائمه|جميع|كل|بيانات|أداء|اداء|طلاب|برامج|برنامج|رسوم)\b)"
)
_ABOUT = re.compile(r"^(?:عن|حول|بشأن)\s+", re.IGNORECASE)
_COMPARATIVE = re.compile(r"قارن|مقارنة|الفرق|فارق|مقابل|مقارنة\s+بين|مقارن(?:ة|ات)?", re.I)
_TREND = re.compile(
    r"اتجاه|تطور|نمو|تراجع|انخفاض|ارتفاع|شهري|سنوي|ربع\s+سنوي|زمني|خلال\s+الفترة|عبر\s+الزمن",
    re.I,
)
_DETAILED = re.compile(
    r"تفصيلي|تفصيلية|قائمة|أسماء|اسماء|اذكر|اعرض|كل\s+الطلاب|كل\s+السجلات|تفاصيل",
    re.I,
)
_EXPLICIT_PERIOD = re.compile(
    r"(?P<lead>خلال|منذ|في)\s+(?:الفترة\s+)?(?P<phrase>[^،,.؟?!\n]{2,60})", re.I
)
_ABOUT_PERIOD = re.compile(
    r"(?P<lead>عن)\s+(?:الفترة\s+)?(?P<phrase>[^،,.؟?!\n]{2,60})", re.I
)
_DIACRITICS = re.compile(r"[\u064B-\u0652]")
_DATE_COLUMN = re.compile(r"date|day|month|year|created|updated|تاريخ|يوم|شهر|سنة", re.I)


@dataclass(frozen=True)
class ReportPlan:
    title: str
    description: str
    topic: str
    intent: str
    period: str | None
    sections: tuple[str, ...]


def _clean_topic(question: str) -> str:
    text = " ".join(str(question or "").split())
    for _ in range(3):
        updated = _COMMAND.sub("", text).strip()
        updated = _REPORT_WORD.sub("", updated).strip()
        updated = _ABOUT.sub("", updated).strip()
        if updated == text:
            break
        text = updated
    text = _TOPIC_LAM.sub("", text).strip()
    return text.strip(" .،؛:؟?!")


def _title(topic: str) -> str:
    if not topic:
        return "تقرير النتائج — بيان"
    short = topic if len(topic) <= 90 else topic[:89].rstrip() + "…"
    return f"تقرير عن {short}"


def _intent(question: str, analysis: Mapping[str, Any]) -> str:
    if _COMPARATIVE.search(question or ""):
        return "comparative"
    if _TREND.search(question or "") or analysis.get("trend"):
        return "trend"
    if _DETAILED.search(question or ""):
        return "detailed"
    return "statistical"


def _parse_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and len(value) >= 7:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
        except ValueError:
            return None
    return None


def _period(rows: Sequence[Mapping[str, Any]], question: str) -> str | None:
    text = question or ""
    for pattern in (_EXPLICIT_PERIOD, _ABOUT_PERIOD):
        for match in pattern.finditer(text):
            if match.group("lead") == "عن":
                prefix = _DIACRITICS.sub("", text[: match.start()]).rstrip()
                if prefix.endswith(("تقرير", "تقريرا")):
                    # «تقرير عن ...» introduces the topic, not a time period.
                    continue
            phrase = match.group("phrase").strip(" .،؛:؟?!")
            if 2 <= len(phrase) <= 70:
                return f"{match.group('lead')} {phrase}"
    if not rows:
        return None
    columns = list(dict.fromkeys(str(key) for row in rows for key in row))
    for column in columns:
        values = [row.get(column) for row in rows if row.get(column) is not None]
        if not values:
            continue
        parsed = [_parse_date(value) for value in values]
        if all(day is not None for day in parsed) and (
            _DATE_COLUMN.search(column) or any("-" in str(value) for value in values)
        ):
            days = [day for day in parsed if day is not None]
            start, end = min(days), max(days)
            if start == end:
                return start.isoformat()
            return f"من {start.isoformat()} إلى {end.isoformat()}"
    return None


def _sections(state: Mapping[str, Any], plan: ReportPlan) -> tuple[str, ...]:
    analysis = state.get("analysis") or {}
    rows = state.get("query_results") or []
    sections: list[str] = []
    if plan.topic or state.get("answer") or analysis.get("summary"):
        sections.append("summary")
    if analysis.get("metrics"):
        sections.append("metrics")
    if state.get("chart"):
        sections.append("charts")
    if rows:
        sections.append("table")
    if analysis.get("trend") or analysis.get("outliers") or rows:
        sections.append("insights")
    if state.get("rows_truncated") or analysis.get("partial") or (rows and not state.get("chart")):
        sections.append("notes")
    if state.get("citations") or state.get("scene_name") or state.get("scene_id") or rows:
        sections.append("sources")
    return tuple(sections)


def build_report_plan(state: Mapping[str, Any]) -> ReportPlan:
    question = str(state.get("question") or "")
    analysis = state.get("analysis") if isinstance(state.get("analysis"), Mapping) else {}
    topic = _clean_topic(question)
    intent = _intent(question, analysis)
    intent_label = {
        "comparative": "مقارن",
        "trend": "زمني/اتجاهي",
        "detailed": "تفصيلي",
        "statistical": "إحصائي",
    }[intent]
    plan = ReportPlan(
        title=_title(topic),
        description=f"تقرير {intent_label} أُنشئ آليًا من نتائج الاستعلام المصرح بها.",
        topic=topic,
        intent=intent,
        period=_period(state.get("query_results") or [], question),
        sections=(),
    )
    return ReportPlan(
        title=plan.title,
        description=plan.description,
        topic=plan.topic,
        intent=plan.intent,
        period=plan.period,
        sections=_sections(state, plan),
    )
