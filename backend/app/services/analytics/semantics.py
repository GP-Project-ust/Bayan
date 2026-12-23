"""Conservative, deterministic measure semantics shared by charts and analysis."""

import re
from collections.abc import Mapping

LABELS = {
    "program_name": "البرنامج", "student_count": "عدد الطلاب",
    "students_overdue": "عدد الطلاب المتأخرين", "students_with_outstanding": "عدد المتأخرين",
    "total_fees": "إجمالي الرسوم", "total_paid": "إجمالي المدفوع",
    "total_outstanding": "إجمالي المتبقي", "outstanding_amount": "المبلغ المتبقي",
    "program": "البرنامج", "department": "القسم", "enrollment": "التسجيل",
    "amount": "المبلغ", "day": "التاريخ", "year": "السنة", "status": "الحالة",
    "male_count": "عدد الذكور", "female_count": "عدد الإناث",
    "male_students": "الذكور", "female_students": "الإناث",
    "female_percentage": "نسبة الإناث", "batch_name": "الدفعة",
    "gender": "الجنس", "city": "المدينة", "total_amount": "إجمالي الرسوم",
    "outstanding": "المتبقي", "overdue_students": "الطلاب المتأخرون",
    "value": "القيمة", "score": "الدرجة", "group": "المجموعة",
    "category": "الفئة", "date": "التاريخ", "name": "الاسم", "count": "العدد",
}
_IDENTIFIER = re.compile(r"(?:^|_)(?:id|code|no|number|uuid|phone|year)(?:$|_)|رقم|معرف|رمز", re.I)


def excluded(column: str, metadata: Mapping | None = None) -> bool:
    item = (metadata or {}).get(column, {})
    return bool(_IDENTIFIER.search(column)) or (
        isinstance(item, Mapping) and item.get("role") in {"identifier", "dimension", "ignore"}
    )


def label(column: str, metadata: Mapping | None = None) -> str:
    item = (metadata or {}).get(column, {})
    if isinstance(item, Mapping):
        name = item.get("label_ar") or item.get("label")
        if isinstance(name, str) and name.strip():
            return name.strip()
    if column in LABELS:
        return LABELS[column]
    # SQL aliases such as «عدد_الطلاب» should read naturally in Arabic reports.
    if re.search(r"[\u0600-\u06FF]", column) and "_" in column:
        return re.sub(r"_+", " ", column).strip()
    return column


def additive(column: str, metadata: Mapping | None = None) -> bool:
    item = (metadata or {}).get(column, {})
    if isinstance(item, Mapping) and item.get("aggregation") in {"sum", "mean"}:
        return item["aggregation"] == "sum"
    return bool(re.search(r"(?:^|_)(?:count|total)(?:$|_)|^students_", column, re.I))


def prioritize(columns: list[str], question: str, metadata: Mapping | None = None) -> list[str]:
    text = (question or "").casefold()
    return sorted(
        columns,
        key=lambda c: -(int(c.casefold() in text) + int(label(c, metadata) in text)),
    )
