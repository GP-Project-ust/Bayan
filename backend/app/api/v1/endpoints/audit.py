"""نقاط نهاية سجل التدقيق الأمني ومسار التنفيذ — /api/v1/audit (سقالة Sprint 3 — UC-06 / FR-05).

مُوصَّلة مسبقاً في router.py لمنع تعارض الفروع المتوازية على الملفات المشتركة (ADR-004 / ADR-011).
يُستكمل تنفيذها في مهمة الأمان والتدقيق (Sprint 3):
  - GET /api/v1/audit            سرد وتصفية أحداث التدقيق ضمن نطاق المستأجر (Fail-Closed)
  - GET /api/v1/audit/export.csv تصدير السجل المفلتر بصيغة CSV لمسؤول تقنية المعلومات
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/audit", tags=["التدقيق"])
