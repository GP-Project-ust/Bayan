"""نظام الأدوار والصلاحيات — مسؤول تقنية المعلومات ومستخدم بصلاحيات مخصصة.

الأدوار المعتمدة في الواجهة:
  admin        مسؤول تقنية المعلومات: كامل صلاحيات التهيئة، الذكاء الاصطناعي،
               قاعدة البيانات، الأعضاء، سجل التدقيق، والمحادثة.
  user         مستخدم: يُنشئه مسؤول تقنية المعلومات ويحدد له صلاحياته المخصصة
               من ضمن قائمة الصلاحيات القابلة للمنح + نطاق المشاهد المسموحة.

وتُحفظ الأدوار السابقة (owner / analyst / viewer) للتوافق الآمن مع البيانات
والاختبارات القديمة، كما يبقى الدوران التقنيان (platform_admin / onboarding_operator)
منفصلَين لحوكمة التهيئة.
"""

from __future__ import annotations

from typing import Any, Optional

# ---------------------------------------------------------------------------
# الأدوار المعتمدة — مصدر الحقيقة الواحد للتعريفات والصلاحيات
# ---------------------------------------------------------------------------

ROLE_OWNER = "owner"
ROLE_ADMIN = "admin"
ROLE_USER = "user"
ROLE_ANALYST = "analyst"
ROLE_VIEWER = "viewer"

ORG_ROLES = (ROLE_OWNER, ROLE_ADMIN, ROLE_USER, ROLE_ANALYST, ROLE_VIEWER)
ORG_ADMIN_ROLES = frozenset({ROLE_OWNER, ROLE_ADMIN})

# الصلاحيات الدلالية فوق صلاحيات التهيئة القائمة (onboarding.*)
PERMISSION_CHAT_USE = "chat.use"
PERMISSION_DOCUMENTS_READ = "documents.read"
PERMISSION_DOCUMENTS_UPLOAD = "documents.upload"
PERMISSION_CONVERSATIONS_EXPORT = "conversations.export"
PERMISSION_REPORTS_CREATE = "reports.create"
PERMISSION_MEMBERS_MANAGE = "members.manage"
PERMISSION_SETTINGS_MANAGE = "settings.manage"
PERMISSION_AUDIT_READ = "audit.read"
PERMISSION_AUDIT_EXPORT = "audit.export"
PERMISSION_ORG_DELETE = "org.delete"

# الصلاحيات القابلة للتخصيص لدور «مستخدم» فقط (لا تشمل أي صلاحية إدارية)
USER_GRANTABLE_PERMISSIONS: tuple[str, ...] = (
    PERMISSION_CHAT_USE,
    PERMISSION_REPORTS_CREATE,
    PERMISSION_DOCUMENTS_READ,
    PERMISSION_DOCUMENTS_UPLOAD,
    PERMISSION_CONVERSATIONS_EXPORT,
)
USER_GRANTABLE_PERMISSION_SET = frozenset(USER_GRANTABLE_PERMISSIONS)

DEFAULT_USER_PERMISSIONS: tuple[str, ...] = (
    PERMISSION_CHAT_USE,
    PERMISSION_DOCUMENTS_READ,
    PERMISSION_REPORTS_CREATE,
)

USER_PERMISSION_CATALOG: tuple[dict[str, str], ...] = (
    {
        "id": PERMISSION_CHAT_USE,
        "label_ar": "المحادثة الذكية",
        "description_ar": "طرح الأسئلة والاستعلام من الوكلاء الذكيين",
    },
    {
        "id": PERMISSION_REPORTS_CREATE,
        "label_ar": "إنشاء التقارير",
        "description_ar": "توليد وتحميل تقارير Word وPDF وExcel الرسمية",
    },
    {
        "id": PERMISSION_DOCUMENTS_READ,
        "label_ar": "قراءة اللوائح والمستندات",
        "description_ar": "البحث والاستشهاد من مستندات قاعدة المعرفة",
    },
    {
        "id": PERMISSION_DOCUMENTS_UPLOAD,
        "label_ar": "رفع وإدارة المستندات",
        "description_ar": "رفع اللوائح والملفات الجديدة وفهرستها في قاعدة المعرفة",
    },
    {
        "id": PERMISSION_CONVERSATIONS_EXPORT,
        "label_ar": "تحميل التقارير وتصدير المحادثات",
        "description_ar": "تحميل ملفات التقارير (Word/PDF/Excel) وتصدير سجل المحادثات",
    },
)

ROLE_DEFINITIONS: dict[str, dict[str, Any]] = {
    ROLE_OWNER: {
        "label_ar": "المالك",
        "description_ar": "كل شيء: إدارة المؤسسة والأعضاء والأدوار والمصادر والمحادثة",
        "permissions": [
            PERMISSION_CHAT_USE,
            PERMISSION_REPORTS_CREATE,
            PERMISSION_DOCUMENTS_READ,
            PERMISSION_DOCUMENTS_UPLOAD,
            PERMISSION_MEMBERS_MANAGE,
            PERMISSION_CONVERSATIONS_EXPORT,
            PERMISSION_AUDIT_READ,
            PERMISSION_AUDIT_EXPORT,
            PERMISSION_SETTINGS_MANAGE,
            PERMISSION_ORG_DELETE,
            "onboarding.admin",
            "onboarding.catalog.read",
            "onboarding.reset",
        ],
    },
    ROLE_ADMIN: {
        "label_ar": "مسؤول تقنية المعلومات",
        "description_ar": (
            "إدارة التهيئة والذكاء الاصطناعي وقاعدة البيانات والمستخدمين والصلاحيات "
            "وسجل التدقيق والمحادثة"
        ),
        "permissions": [
            PERMISSION_CHAT_USE,
            PERMISSION_REPORTS_CREATE,
            PERMISSION_DOCUMENTS_READ,
            PERMISSION_DOCUMENTS_UPLOAD,
            PERMISSION_MEMBERS_MANAGE,
            PERMISSION_CONVERSATIONS_EXPORT,
            PERMISSION_AUDIT_READ,
            PERMISSION_AUDIT_EXPORT,
            PERMISSION_SETTINGS_MANAGE,
            "onboarding.admin",
            "onboarding.catalog.read",
            "onboarding.reset",
        ],
    },
    ROLE_USER: {
        "label_ar": "مستخدم",
        "description_ar": "مستخدم مؤسسي بصلاحيات مخصصة يحددها مسؤول تقنية المعلومات",
        # السقف الأعلى المسموح به لدور المستخدم (لضمان فحص fail-closed)
        "permissions": list(USER_GRANTABLE_PERMISSIONS),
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
            PERMISSION_REPORTS_CREATE,
        ],
    },
    ROLE_VIEWER: {
        "label_ar": "المشاهد",
        "description_ar": "المحادثة وقراءة النتائج وإنشاء التقارير على المشاهد المسموحة له تحديداً",
        "permissions": [
            PERMISSION_CHAT_USE,
            PERMISSION_DOCUMENTS_READ,
            PERMISSION_REPORTS_CREATE,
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


def validate_user_permissions(
    permissions: list[str] | tuple[str, ...] | None,
) -> tuple[str, ...] | None:
    """التحقق الصارم من صلاحيات المستخدم المخصصة (fail-closed: رفض أي صلاحية إدارية)."""
    if permissions is None:
        return None
    if not isinstance(permissions, (list, tuple)) or len(permissions) > 20:
        raise ValueError("Invalid custom permissions")
    cleaned: list[str] = []
    for raw in permissions:
        if not isinstance(raw, str):
            raise ValueError("Invalid custom permission type")
        perm = raw.strip()
        if perm not in USER_GRANTABLE_PERMISSION_SET:
            raise ValueError(f"Permission '{perm}' is not grantable to a regular user")
        if perm not in cleaned:
            cleaned.append(perm)
    return tuple(cleaned)


def resolve_role_permissions(roles: list[str] | tuple[str, ...] | None) -> frozenset[str]:
    """السقف الأعلى لصلاحيات الأدوار المؤسسية (اتحاد) — بمعزل عن خريطة التهيئة."""
    granted: set[str] = set()
    for role in roles or []:
        granted.update(ROLE_DEFINITIONS.get(str(role).strip(), {}).get("permissions", []))
    return frozenset(granted)


def resolve_membership_permissions(
    roles: list[str] | tuple[str, ...] | None,
    custom_permissions: list[str] | tuple[str, ...] | None = None,
) -> frozenset[str]:
    """حساب الصلاحيات الفعلية للعضوية مع احترام الصلاحيات المخصصة لدور user."""
    normalized = normalize_roles(roles)
    if normalized == [ROLE_USER]:
        if custom_permissions is None:
            return frozenset(DEFAULT_USER_PERMISSIONS)
        validated = validate_user_permissions(custom_permissions)
        return frozenset(validated or ())
    return resolve_role_permissions(normalized)


def resolve_allowed_views(roles, allowed_views) -> Optional[list[str]]:
    """Return explicit view grants only; administration never grants data access.

    Technical bootstrap roles, unknown/mixed roles and invalid grants deny all.
    """
    if not isinstance(roles, (list, tuple, set, frozenset)) or any(
        not isinstance(role, str) or role not in ORG_ROLES for role in roles
    ):
        return []
    role_set = frozenset(roles)
    if len(role_set) != 1:
        return []
    if allowed_views is None:
        allowed_views = ()
    if not isinstance(allowed_views, (list, tuple)) or len(allowed_views) > 200:
        return []
    names: list[str] = []
    for raw in allowed_views:
        if not isinstance(raw, str):
            return []
        name = raw.strip()
        if not name or len(name) > 200 or not name.isprintable():
            return []
        if name not in names:
            names.append(name)
    return names


def assignable_org_roles(actor_roles: frozenset[str]) -> frozenset[str]:
    """Only institutional managers may assign roles; technical roles stay separate."""
    if actor_roles == frozenset({ROLE_OWNER}):
        return frozenset(ORG_ROLES)
    if actor_roles == frozenset({ROLE_ADMIN}):
        return frozenset({ROLE_ADMIN, ROLE_USER, ROLE_ANALYST, ROLE_VIEWER})
    return frozenset()
