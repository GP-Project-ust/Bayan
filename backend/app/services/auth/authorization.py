"""Central, fail-closed authorization for institution-scoped services.

Pass only a Principal authenticated by the server and authoritative resource
tenant IDs obtained from trusted storage. This engine is not a substitute for
tenant predicates in repository queries or data-tier checks in the SQL path.
"""

from __future__ import annotations

from app.services.auth.roles import PERMISSION_MEMBERS_MANAGE, ROLE_DEFINITIONS
from app.services.auth.service import ROLE_PERMISSIONS, resolve_permissions
from app.services.auth.tenant_scope import TenantContext
from app.services.onboarding.governance.identity import (
    AuthorizationError,
    Principal,
    TenantPermissionAuthorizer,
)


class AuthorizationEngine:
    """Enforce identity, tenant and explicit role permissions together."""

    def require_identity(self, principal: Principal | None) -> TenantContext:
        context = TenantContext.from_principal(principal)
        known_roles = set(ROLE_DEFINITIONS) | set(ROLE_PERMISSIONS)
        if not context.roles.issubset(known_roles):
            raise AuthorizationError("permission_denied", "أدوار الهوية غير معتمدة.")
        # Do not trust extra permissions merely because they appear on a Principal.
        expected = resolve_permissions(list(context.roles))
        if not context.permissions.issubset(expected):
            raise AuthorizationError("permission_denied", "صلاحيات الهوية غير متسقة.")
        return context

    def require(
        self, principal: Principal | None, tenant_id: str, permission: str
    ) -> TenantContext:
        """Check the authoritative tenant and exact permission; return request scope."""
        context = self.require_identity(principal)
        context.require_tenant(tenant_id)
        if not isinstance(permission, str) or not permission or (
            permission not in context.permissions
        ):
            raise AuthorizationError("permission_denied", "لا تملك الهوية الإذن المطلوب.")
        TenantPermissionAuthorizer().require(context.principal, tenant_id, permission)
        return context

    def require_member_access(
        self, principal: Principal | None, member_tenant_id: str
    ) -> TenantContext:
        """Precondition for managing a member, not permission to assign any role."""
        return self.require(principal, member_tenant_id, PERMISSION_MEMBERS_MANAGE)
