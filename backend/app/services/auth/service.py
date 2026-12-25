"""خدمة المصادقة الحقيقية — تسجيل الدخول والجلسات وبناء هوية Principal.

تُكمل العقد الذي وثّقته طبقة الحوكمة (governance/identity.py): «هوية موثقة
يحقنها middleware موثوق في request.state.principal». هذه الخدمة هي ذلك
المصدر الموثوق — الجلسة موجودة فعلاً في قاعدة المنصة، والهوية تُبنى منها.

خريطة الأدوار ← الصلاحيات معرفة هنا كمصدر حقيقة واحد (RBAC ثابت موثق):
  platform_admin     كل صلاحيات التهيئة (إدارة + قراءة كتالوج + تصفير)
  onboarding_operator قراءة الكتالوج والبحث الدلالي فقط
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional

from app.services.onboarding.governance.identity import AuthorizationError, Principal

from . import passwords
from .repository import AuthRepository, PostgresAuthRepository, SessionBindingError
from .tenant_scope import TenantContext

if TYPE_CHECKING:
    from app.services.audit.service import AuditService

    from .members import MemberService
    from .security.grants import RestrictedGrantStore
    from .security.maintenance import SourceMaintenance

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
    """السقف الأعلى لصلاحيات الأدوار — اتحاد صلاحيات التهيئة والأدوار المؤسسية."""
    from app.services.auth.roles import resolve_role_permissions  # كسر دورة استيراد

    granted: set[str] = set(resolve_role_permissions(roles))
    for role in roles or []:
        granted.update(ROLE_PERMISSIONS.get(str(role), frozenset()))
    return frozenset(granted)


def resolve_effective_permissions(
    roles: list[str],
    custom_permissions: list[str] | tuple[str, ...] | None = None,
) -> frozenset[str]:
    """الصلاحيات الفعلية للجلسة مع مراعاة التخصيص لدور user."""
    from app.services.auth.roles import resolve_membership_permissions

    granted: set[str] = set(resolve_membership_permissions(roles, custom_permissions))
    for role in roles or []:
        granted.update(ROLE_PERMISSIONS.get(str(role), frozenset()))
    return frozenset(granted)


def build_principal(session: dict[str, Any]) -> Principal:
    """Build identity only from a validated, unambiguous session record."""
    from app.services.auth.roles import ROLE_DEFINITIONS, validate_user_permissions

    for key in ("user_id", "tenant_id", "membership_id", "session_id"):
        value = session.get(key)
        if not isinstance(value, str) or not value or value != value.strip():
            raise SessionBindingError("Incomplete session identity")
    roles = session.get("roles")
    views = session.get("allowed_views", [])
    custom_permissions = session.get("custom_permissions")
    known_roles = set(ROLE_DEFINITIONS) | set(ROLE_PERMISSIONS)
    if not isinstance(roles, (list, tuple)) or not roles or any(
        not isinstance(role, str) or role not in known_roles for role in roles
    ):
        raise SessionBindingError("Invalid membership roles")
    if not isinstance(views, (list, tuple)) or any(
        not isinstance(view, str) or not view.strip() for view in views
    ):
        raise SessionBindingError("Invalid membership views")
    if custom_permissions is not None:
        try:
            custom_permissions = validate_user_permissions(custom_permissions)
        except ValueError as exc:
            raise SessionBindingError("Invalid custom permissions") from exc
    principal = Principal(
        user_id=session["user_id"],
        tenant_id=session["tenant_id"],
        roles=frozenset(roles),
        permissions=resolve_effective_permissions(list(roles), custom_permissions),
        membership_id=session["membership_id"],
        session_id=session["session_id"],
        display_name=str(session.get("display_name") or ""),
        allowed_views=tuple(view.strip() for view in views),
    )
    try:
        TenantContext.from_principal(principal)
    except AuthorizationError as exc:
        raise SessionBindingError("Invalid identity scope") from exc
    return principal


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

    def source_maintenance(self, *, resolver=None) -> SourceMaintenance:
        from .security.maintenance import SourceMaintenance

        if resolver is None:
            return SourceMaintenance(self._repository)
        return SourceMaintenance(self._repository, resolver)

    def audit_service(self) -> AuditService:
        from app.services.audit.service import AuditService

        return AuditService(self._repository)

    def restricted_grants(self) -> RestrictedGrantStore:
        from .security.grants import RestrictedGrantStore

        return RestrictedGrantStore(self._repository)

    def member_service(self) -> MemberService:
        """Use the same authenticated repository, never a separate global data source."""
        from .members import MemberService

        return MemberService(self._repository)

    # ------------------------------------------------------------------ الدخول

    def login(self, *, email: str, password: str) -> dict[str, Any]:
        """تحقق من بيانات الدخول وفتح جلسة حقيقية — رسالة فشل موحدة دائماً."""
        if not email or not password:
            raise AuthenticationError()
        user = self._repository.find_user_by_email(email.strip())
        stored_hash = str(user.get("password_hash") or "") if user else ""
        if (
            not user or user.get("is_active") is not True or not stored_hash
            or not user.get("membership_id") or not user.get("tenant_id")
        ):
            # تجزئة زائفة تحافظ على ثبات زمن الرد حين لا يوجد المستخدم
            passwords.verify_password(password, "pbkdf2_sha256$1$AAAA$AAAA")
            raise AuthenticationError()
        if not passwords.verify_password(password, stored_hash):
            raise AuthenticationError()
        try:
            session = self._repository.create_session(
                user_id=user["user_id"],
                tenant_id=user["tenant_id"],
                ttl_minutes=self._ttl,
                membership_id=user["membership_id"],
            )
        except SessionBindingError as exc:
            raise AuthenticationError() from exc
        # Do not return stale roles or a token for an invalidated membership.
        verified = self._repository.find_valid_session(session["token"])
        try:
            if verified is None:
                raise SessionBindingError("Session no longer valid")
            principal = build_principal(verified)
            if (
                principal.user_id != user["user_id"]
                or principal.tenant_id != user["tenant_id"]
                or principal.membership_id != user["membership_id"]
                or principal.session_id != session["session_id"]
            ):
                raise SessionBindingError("Session scope changed")
        except SessionBindingError as exc:
            self._repository.revoke_session(session["token"])
            raise AuthenticationError() from exc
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
                "roles": sorted(principal.roles),
            },
        }

    def validate_token(self, token: str) -> Optional[Principal]:
        """هوية الجلسة أو None — المرجع الموحد للـ middleware والنقاط المحمية."""
        if not isinstance(token, str):
            return None
        clean = token.strip()
        if not clean:
            return None
        session = self._repository.find_valid_session(clean)
        if session is None:
            return None
        try:
            principal = build_principal(session)
        except SessionBindingError:
            return None
        self._repository.touch_session(principal.session_id)
        return principal

    # ------------------------------------------------------------- إدارة الجلسة

    def logout(self, token: str) -> bool:
        """إبطال الجلسة فوراً — إمكانية الإبطال هي ميزة الجلسات على JWT."""
        if not isinstance(token, str):
            return False
        return self._repository.revoke_session(token.strip())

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

    def provision_institution_admin(
        self, *, tenant_id: str, email: str, display_name: str, password: str,
    ) -> dict[str, Any]:
        """Create the first scoped IT administrator for a new institution."""
        passwords.validate_password_policy(password)
        return self._repository.create_institution_admin(
            tenant_id=tenant_id,
            email=email,
            display_name=display_name,
            password_hash=passwords.hash_password(password),
        )

    def count_users(self) -> int:
        """عدد المستخدمين المسجلين في النسخة — لتحديد هل النسخة جديدة (0 مستخدمين)."""
        self._repository.ensure_schema()
        return self._repository.count_users()

    def bootstrap_first_owner(
        self, *, tenant_id: str, email: str, display_name: str, password: str,
    ) -> dict[str, Any]:
        """إنشاء أول حساب مالك (IT Admin) لنسخة جديدة تماماً وتسجيل دخوله فوراً.

        مقفل ذرياً: يرفض بـ AuthenticationError فور وجود أي مستخدم سابق في النسخة.
        """
        passwords.validate_password_policy(password)
        self._repository.ensure_schema()
        if self._repository.count_users() > 0:
            raise AuthenticationError("تم إعداد حساب المالك مسبقاً — مسار التهيئة مغلق.")
        user = self._repository.create_institution_admin(
            email=email,
            password_hash=passwords.hash_password(password),
            display_name=display_name,
            tenant_id=tenant_id,
        )
        return self.login(email=user["email"], password=password)

    def account_exists(self, email: str) -> bool:
        """Preflight a globally unique email before provisioning side effects."""
        return self._repository.find_user_by_email(email) is not None

    def account_summary(self, email: str) -> dict[str, Any] | None:
        """Return minimal account scope metadata; never include credential data."""
        user = self._repository.find_user_by_email(email)
        if user is None:
            return None
        return {
            "user_id": user["user_id"],
            "email": user["email"],
            "display_name": user.get("display_name") or "",
            "tenant_id": user.get("tenant_id"),
            "roles": list(user.get("roles") or []),
            "is_active": user.get("is_active") is True,
        }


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
