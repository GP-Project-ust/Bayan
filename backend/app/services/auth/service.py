"""خدمة المصادقة الحقيقية — تسجيل الدخول والجلسات وبناء هوية Principal.

تُكمل العقد الذي وثّقته طبقة الحوكمة (governance/identity.py): «هوية موثقة
يحقنها middleware موثوق في request.state.principal». هذه الخدمة هي ذلك
المصدر الموثوق — الجلسة موجودة فعلاً في قاعدة المنصة، والهوية تُبنى منها.

خريطة الأدوار ← الصلاحيات معرفة هنا كمصدر حقيقة واحد (RBAC ثابت موثق):
  platform_admin     كل صلاحيات التهيئة (إدارة + قراءة كتالوج + تصفير)
  onboarding_operator قراءة الكتالوج والبحث الدلالي فقط
"""

from __future__ import annotations

from typing import Any, Optional

from app.services.onboarding.governance.identity import Principal

from . import passwords
from .repository import AuthRepository, PostgresAuthRepository

ONBOARDING_PERMISSIONS = (
    "onboarding.admin",
    "onboarding.catalog.read",
    "onboarding.reset",
)

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "platform_admin": frozenset(ONBOARDING_PERMISSIONS),
    "onboarding_operator": frozenset({"onboarding.catalog.read"}),
}


class AuthenticationError(Exception):
    """فشل مصادقة منضبط برسالة عربية موحدة (لا يكشف سبب الفشل)."""

    def __init__(self, message: str = "البريد الإلكتروني أو كلمة المرور غير صحيحة."):
        super().__init__(message)
        self.message = message


def resolve_permissions(roles: list[str]) -> frozenset[str]:
    """صلاحيات الأدوار الفعالة — اتحاد صلاحيات التهيئة والأدوار المؤسسية."""
    from app.services.auth.roles import resolve_role_permissions  # كسر دورة استيراد

    granted: set[str] = set(resolve_role_permissions(roles))
    for role in roles or []:
        granted.update(ROLE_PERMISSIONS.get(str(role), frozenset()))
    return frozenset(granted)


def build_principal(session: dict[str, Any]) -> Principal:
    """هوية Principal حقيقية من سجل جلسة محقّق — عقد governance حرفياً."""
    return Principal(
        user_id=str(session["user_id"]),
        tenant_id=str(session["tenant_id"]),
        roles=frozenset(str(r) for r in session.get("roles") or []),
        permissions=resolve_permissions(list(session.get("roles") or [])),
        membership_id=str(session.get("membership_id") or ""),
        session_id=str(session["session_id"]),
        display_name=str(session.get("display_name") or ""),
        allowed_views=tuple(
            str(v) for v in (session.get("allowed_views") or []) if str(v).strip()
        ),
    )


class AuthService:
    """بوابة المصادقة الوحيدة — يعتمد عليها middleware الطلبات ونقاط /auth."""

    def __init__(
        self,
        *,
        repository: AuthRepository,
        session_ttl_minutes: int = 720,
    ):
        self._repository = repository
        self._ttl = max(5, int(session_ttl_minutes))

    # ------------------------------------------------------------------ الدخول

    def login(self, *, email: str, password: str) -> dict[str, Any]:
        """تحقق من بيانات الدخول وفتح جلسة حقيقية — رسالة فشل موحدة دائماً."""
        if not email or not password:
            raise AuthenticationError()
        user = self._repository.find_user_by_email(email.strip())
        stored_hash = str(user.get("password_hash") or "") if user else ""
        if not user or not user.get("is_active") or not stored_hash:
            # تجزئة زائفة تحافظ على ثبات زمن الرد حين لا يوجد المستخدم
            passwords.verify_password(password, "pbkdf2_sha256$1$AAAA$AAAA")
            raise AuthenticationError()
        if not passwords.verify_password(password, stored_hash):
            raise AuthenticationError()
        session = self._repository.create_session(
            user_id=user["user_id"],
            tenant_id=user["tenant_id"],
            ttl_minutes=self._ttl,
        )
        principal = build_principal(
            {
                **session,
                "user_id": user["user_id"],
                "tenant_id": user["tenant_id"],
                "roles": user.get("roles") or [],
                "membership_id": user.get("membership_id") or "",
                "display_name": user.get("display_name") or "",
            }
        )
        return {
            "token": session["token"],
            "token_type": "bearer",
            "expires_at": session["expires_at"],
            "principal": principal,
            "user": {
                "user_id": user["user_id"],
                "email": user["email"],
                "display_name": user.get("display_name") or "",
                "tenant_id": user["tenant_id"],
                "roles": list(user.get("roles") or []),
            },
        }

    def validate_token(self, token: str) -> Optional[Principal]:
        """هوية الجلسة أو None — المرجع الموحد للـ middleware والنقاط المحمية."""
        clean = (token or "").strip()
        if not clean:
            return None
        session = self._repository.find_valid_session(clean)
        if session is None:
            return None
        if not session.get("membership_id"):
            # عضوية ناقصة = هوية ناقصة — الفشل المغلق يرفضها (عقد 401 الحالي)
            return None
        self._repository.touch_session(session["session_id"])
        return build_principal(session)

    # ------------------------------------------------------------- إدارة الجلسة

    def logout(self, token: str) -> bool:
        """إبطال الجلسة فوراً — إمكانية الإبطال هي ميزة الجلسات على JWT."""
        return self._repository.revoke_session((token or "").strip())

    def change_password(
        self, *, principal: Principal, current_password: str, new_password: str
    ) -> None:
        """تغيير كلمة المرور وإبطال كل الجلسات الأخرى (نمط أمني قياسي)."""
        passwords.validate_password_policy(new_password)
        record = self._repository.find_user_by_id(principal.user_id)
        if record is None:
            raise AuthenticationError("تعذر التحقق من الحساب الحالي.")
        if not passwords.verify_password(current_password, record["password_hash"]):
            raise AuthenticationError("كلمة المرور الحالية غير صحيحة.")
        new_hash = passwords.hash_password(new_password)
        self._repository.update_password(principal.user_id, new_hash)
        self._repository.revoke_user_sessions(
            principal.user_id, keep_session_id=principal.session_id
        )


def create_auth_service(
    *,
    database_url: str = "",
    session_ttl_minutes: int = 720,
    repository: AuthRepository | None = None,
) -> AuthService:
    """بناء الخدمة الرسمية من رابط قاعدة المنصة — أو بحقن مستودع مخصص."""
    if repository is not None:
        return AuthService(repository=repository, session_ttl_minutes=session_ttl_minutes)
    from app.core.config import get_settings

    url = database_url or get_settings().database_url
    return AuthService(
        repository=PostgresAuthRepository(database_url=url),
        session_ttl_minutes=session_ttl_minutes,
    )
