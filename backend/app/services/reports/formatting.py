"""تنسيق قيم التقرير الرسمي بدقة تامة دون تقريب أو فقدان للمعنى.

المبادئ الحاكمة:
  - لا تقريب للأعداد ولا تحويل ``Decimal`` إلى ``float``.
  - تمييز صريح بين ``None`` («—») والنص الفارغ («») و``0`` («0») و``False`` («لا»).
  - الحفاظ على المعرفات النصية ذات الأصفار البادئة والنصوص العربية/اللاتينية المختلطة.
  - الحفاظ على التواريخ والأوقات بالمنطقة الزمنية كما وردت من الخادم أو قاعدة البيانات.
  - عدم إسقاط محارف التحكم غير الصالحة في XML بصمت؛ استبدالها برمز الاستبدال ``\ufffd``
    مع الإبلاغ الصريح عن حدوث التنظيف.
"""

from __future__ import annotations

import math
import re
import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

MISSING_DISPLAY = "—"
EMPTY_TEXT_DISPLAY = ""
INVALID_NUMBER_DISPLAY = "غير متاح"
XML_CONTROL_REPLACEMENT = "\ufffd"

# محارف التحكم الممنوعة في XML 1.0 (ما عدا \t و\n و\r)
_XML_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_text_checked(value: Any) -> tuple[str, bool]:
    """استبدال محارف التحكم غير الصالحة في XML مع إعادة مؤشر يوضح حدوث الاستبدال."""
    text = str(value)
    cleaned, count = _XML_CONTROL_CHARS_RE.subn(XML_CONTROL_REPLACEMENT, text)
    return cleaned, count > 0


def sanitize_text(value: Any) -> str:
    """تنظيف النص من محارف التحكم غير الصالحة في XML دون تغيير الأرقام أو المعرفات."""
    cleaned, _ = sanitize_text_checked(value)
    return cleaned


def format_value_checked(value: Any) -> tuple[str, bool]:
    """تحويل القيمة إلى نص عرض محافظ، مع إرجاع هل احتاجت تنظيف محارف XML."""
    if value is None:
        return MISSING_DISPLAY, False

    # يجب فحص bool قبل int لأن bool يرث من int في بايثون
    if isinstance(value, bool):
        return ("نعم" if value else "لا"), False

    if isinstance(value, Decimal):
        if not value.is_finite():
            return INVALID_NUMBER_DISPLAY, False
        # "f" يمنع الترميز العلمي ويحافظ على المنازل العشرية الدقيقة
        return format(value, "f"), False

    if isinstance(value, int):
        return str(value), False

    if isinstance(value, float):
        if not math.isfinite(value):
            return INVALID_NUMBER_DISPLAY, False
        return str(value), False

    if isinstance(value, (datetime, date, time)):
        return value.isoformat(), False

    if isinstance(value, uuid.UUID):
        return str(value), False

    if isinstance(value, (bytes, bytearray)):
        return f"<{len(value)} بايت>", False

    if isinstance(value, str):
        cleaned, changed = sanitize_text_checked(value)
        # نحافظ على النص الفارغ "" مختلفاً عن None ("—") دون مسح أو استبدال صامت
        return cleaned, changed

    return sanitize_text_checked(value)


def format_value(value: Any) -> str:
    """تحويل أي قيمة واردة من الحالة إلى نص عرض محافظ لا يفقد الدقة ولا الدلالة."""
    formatted, _ = format_value_checked(value)
    return formatted


def format_score(score: Any) -> str | None:
    """تنسيق درجة عددية اختيارية (مثل درجة التشابه أو الانحراف) دون تحويلها لادعاء ثقة."""
    if score is None:
        return None
    if isinstance(score, bool):
        return None
    if isinstance(score, Decimal):
        return format(score, "f") if score.is_finite() else None
    if isinstance(score, int):
        return str(score)
    if isinstance(score, float):
        return str(score) if math.isfinite(score) else None
    return sanitize_text(score).strip() or None


def format_server_timestamp(dt: datetime) -> str:
    """تنسيق ختم وقت الإصدار الصادر من الخادم (بيانات وصفية منفصلة عن بيانات الأعمال)."""
    return dt.isoformat(timespec="seconds")
