"""نظام الأدوار والصلاحيات — من دورين إلى أربعة أدوار مؤسسية (توصية الفصل الثامن).

الأدوار الأربعة الجديدة (نمط ChatGPT Enterprise وMetabase):
  owner        المالك: كل شيء بما فيه حذف المؤسسة ودعوة مالكين
  admin        مسؤول المنصة: الأعضاء والأدوار والمصادر والإعدادات دون حذف المؤسسة
  analyst      المحلل: محادثة كاملة ورفع مستندات وتصدير النتائج
  viewer       المشاهد: قراءة المحادثة على المشاهد المسموحة له تحديداً

ويبقى الدوران التقنيان القائمان (platform_admin وonboarding_operator) كما
هما بوصفهما أدوار حوكمة التهيئة — الخريطة البرمجية تبقى تراجعاً آمناً
حين لا يُزرع جدول الأدوار بعد.
"""

from __future__ import annotations

from typing import Any, Optional

# ---------------------------------------------------------------------------
# الأدوار المعتمدة — مصدر الحقيقة الواحد للتعريفات والصلاحيات
# ---------------------------------------------------------------------------

ROLE_OWNER = "owner"
ROLE_ADMIN = "admin"
ROLE_ANALYST = "analyst"
ROLE_VIEWER = "viewer"

ORG_ROLES = (ROLE_OWNER, ROLE_ADMIN, ROLE_ANALYST, ROLE_VIEWER)
ORG_ADMIN_ROLES = frozenset({ROLE_OWNER, ROLE_ADMIN})

# الصلاحيات الدلالية الجديدة فوق صلاحيات التهيئة القائمة (onboarding.*)
PERMISSION_CHAT_USE = "chat.use"
PERMISSION_DOCUMENTS_READ = "documents.read"
PERMISSION_DOCUMENTS_UPLOAD = "documents.upload"
PERMISSION_CONVERSATIONS_EXPORT = "conversations.export"
PERMISSION_MEMBERS_MANAGE = "members.manage"
PERMISSION_SETTINGS_MANAGE = "settings.manage"
PERMISSION_ORG_DELETE = "org.delete"

ROLE_DEFINITIONS: dict[str, dict[str, Any]] = {
    ROLE_OWNER: {
        "label_ar": "المالك",
        "description_ar": "كل شيء: إدارة المؤسسة والأعضاء والأدوار والمصادر",
        "permissions": [
            PERMISSION_CHAT_USE,
            PERMISSION_DOCUMENTS_READ,
            PERMISSION_DOCUMENTS_UPLOAD,
            PERMISSION_CONVERSATIONS_EXPORT,
            PERMISSION_MEMBERS_MANAGE,
            PERMISSION_SETTINGS_MANAGE,
            PERMISSION_ORG_DELETE,
            "onboarding.admin",
            "onboarding.catalog.read",
            "onboarding.reset",
        ],
    },
    ROLE_ADMIN: {
        "label_ar": "مسؤول المنصة",
        "description_ar": (
            "الأعضاء والأدوار وإعدادات المزوّد وإدارة المصادر والمستندات "
            "وأسئلة الجاهزية — دون حذف المؤسسة"
        ),
        "permissions": [
            PERMISSION_CHAT_USE,
            PERMISSION_DOCUMENTS_READ,
            PERMISSION_DOCUMENTS_UPLOAD,
            PERMISSION_CONVERSATIONS_EXPORT,
            PERMISSION_MEMBERS_MANAGE,
            PERMISSION_SETTINGS_MANAGE,
            "onboarding.admin",
            "onboarding.catalog.read",
            "onboarding.reset",
        ],
    },
    ROLE_ANALYST: {
        "label_ar": "المحلل",
        "description_ar": (
            "محادثة كاملة ورفع مستندات ووصول لكل المشاهد المسموحة له وتصدير النتائج"
        ),
        "permissions": [
            PERMISSION_CHAT_USE,
            PERMISSION_DOCUMENTS_READ,
            PERMISSION_DOCUMENTS_UPLOAD,
            PERMISSION_CONVERSATIONS_EXPORT,
        ],
    },
    ROLE_VIEWER: {
        "label_ar": "المشاهد",
        "description_ar": "المحادثة والقراءة فقط على المشاهد المسموحة له تحديداً",
        "permissions": [
            PERMISSION_CHAT_USE,
            PERMISSION_DOCUMENTS_READ,
        ],
    },
}


def is_valid_org_role(role: str) -> bool:
    return str(role or "").strip() in ROLE_DEFINITIONS


def normalize_roles(roles: list[str] | tuple[str, ...] | None) -> list[str]:
    """تنظيف قائمة الأدوار مع إسقاط المجهول — بلا رفع أخطاء (مثل الكتالوج)."""
    cleaned: list[str] = []
    for role in roles or []:
        value = str(role or "").strip()
        if value and value not in cleaned:
            cleaned.append(value)
    return cleaned


def resolve_role_permissions(roles: list[str] | tuple[str, ...] | None) -> frozenset[str]:
    """صلاحيات الأدوار المؤسسية المعرفة هنا (اتحاد) — بمعزل عن خريطة التهيئة."""
    granted: set[str] = set()
    for role in roles or []:
        granted.update(ROLE_DEFINITIONS.get(str(role).strip(), {}).get("permissions", []))
    return frozenset(granted)


def resolve_allowed_views(roles, allowed_views) -> Optional[list[str]]:
    """فتحة RBAC على الكتالوج المجمد: المشاهد المسموحة حصراً أو None (الكل).

    القاعدة (توصية التقرير): المالك والمسؤول يريان كل مشاهد المؤسسة؛
    المحلل والمشاهد يريان مصفوفة (دور × مشاهد) المخزنة مع العضوية —
    القائمة الفارغة تعني «كل المشاهد» (سلوك ما قبل نظام الأدوار) حتى
    يضبط المشغّل نطاقاً صريحاً.
    """
    role_set = {str(r).strip() for r in (roles or [])}
    if ROLE_OWNER in role_set or ROLE_ADMIN in role_set:
        return None
    views = [str(v).strip() for v in (allowed_views or []) if str(v).strip()]
    return views or None


def assignable_org_roles(actor_roles: frozenset[str]) -> frozenset[str]:
    """Only institutional managers may assign roles; technical roles stay separate."""
    if actor_roles == frozenset({ROLE_OWNER}):
        return frozenset(ORG_ROLES)
    if actor_roles == frozenset({ROLE_ADMIN}):
        return frozenset({ROLE_ADMIN, ROLE_ANALYST, ROLE_VIEWER})
    return frozenset()
