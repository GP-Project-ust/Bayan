"""نقاط نهاية إدارة المستخدمين والأدوار — /api/v1/users (سقالة Sprint 3 — UC-04 / FR-02, FR-04).

مُوصَّلة مسبقاً في router.py لمنع تعارض الفروع المتوازية على الملفات المشتركة (ADR-004 / ADR-011).
يُستكمل تنفيذها في مهمة نظام الأدوار والصلاحيات (Sprint 3):
  - GET   /api/v1/users             عرض أعضاء المؤسسة وأدوارهم ومشاهدهم المسموحة
  - POST  /api/v1/users             إنشاء مستخدم جديد وتعيين دوره ومشاهده المسموحة
  - PATCH /api/v1/users/{user_id}   تحديث الدور أو المشاهد المسموحة أو حالة الحساب
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/users", tags=["إدارة المستخدمين والأدوار"])
