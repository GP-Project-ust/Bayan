"""Institutional resource policy for the Sprint 3 integration boundary.

Inputs must originate from a server-authenticated Principal and trusted
repositories. A tenant/source identifier from a client or an LLM is never
authority. Callers must revalidate sessions per request and scope their reads
and writes at storage; these helpers do not authenticate or execute SQL.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.services.auth.authorization import AuthorizationEngine
from app.services.auth.roles import (
    ORG_ROLES,
    PERMISSION_CHAT_USE,
    PERMISSION_CONVERSATIONS_EXPORT,
    PERMISSION_DOCUMENTS_READ,
    PERMISSION_DOCUMENTS_UPLOAD,
    resolve_allowed_views,
)
from app.services.auth.tenant_scope import TenantContext, _valid_identifier
from app.services.onboarding.governance.identity import AuthorizationError, Principal

if TYPE_CHECKING:
    from app.agents.sql_catalog import CatalogEntry
    from app.services.onboarding.indexing.repository import SemanticIndexRepository


def _denied(code: str = "permission_denied") -> AuthorizationError:
    return AuthorizationError(code, "الوصول إلى هذا المورد غير مصرح به.")


class ResourceAuthorization:
    """Explicit permission and ownership checks for institutional resources."""

    def __init__(self) -> None:
        self._engine = AuthorizationEngine()

    def _require(
        self, principal: Principal | None, permission: str, tenant_id: str | None = None,
    ) -> TenantContext:
        context = self._engine.require_identity(principal)
        if len(context.roles) != 1 or not context.roles.issubset(ORG_ROLES):
            raise _denied()
        return self._engine.require(
            context.principal, context.tenant_id if tenant_id is None else tenant_id, permission,
        )

    def require_chat(self, principal: Principal | None) -> TenantContext:
        return self._require(principal, PERMISSION_CHAT_USE)

    def require_document(
        self, principal: Principal | None, *, tenant_id: str, upload: bool = False,
    ) -> TenantContext:
        """Tenant and operation check; document classification is checked separately."""
        if not _valid_identifier(tenant_id) or type(upload) is not bool:
            raise _denied("tenant_access_denied")
        permission = PERMISSION_DOCUMENTS_UPLOAD if upload else PERMISSION_DOCUMENTS_READ
        return self._require(principal, permission, tenant_id)

    def _require_owned(
        self, principal: Principal | None, *, tenant_id: str, user_id: str, permission: str,
    ) -> TenantContext:
        if not _valid_identifier(tenant_id):
            raise _denied("tenant_access_denied")
        context = self._require(principal, permission, tenant_id)
        if not _valid_identifier(user_id) or user_id != context.user_id:
            raise _denied("resource_access_denied")
        return context

    def require_conversation(
        self, principal: Principal | None, *, tenant_id: str, user_id: str,
    ) -> TenantContext:
        return self._require_owned(
            principal, tenant_id=tenant_id, user_id=user_id, permission=PERMISSION_CHAT_USE,
        )

    def require_report(
        self, principal: Principal | None, *, tenant_id: str, user_id: str,
    ) -> TenantContext:
        return self._require_owned(
            principal, tenant_id=tenant_id, user_id=user_id,
            permission=PERMISSION_CONVERSATIONS_EXPORT,
        )


@dataclass(frozen=True)
class AuthorizedQueryScope:
    """Exact catalog/tenant/source snapshot, never a wildcard or connection secret."""

    context: TenantContext
    source_id: str
    catalog: tuple[CatalogEntry, ...]
    qualified_views: tuple[str, ...]

    @property
    def tenant_id(self) -> str:
        return self.context.tenant_id

    @property
    def allowed_views(self) -> tuple[str, ...]:
        return tuple(entry.view for entry in self.catalog)

    def require_views(self, qualified_names: Sequence[str]) -> None:
        """Validate exact resolved relation names from the server-side SQL AST.

        The caller must reject unresolved/unsupported relations and bind the
        database connection/search_path to this same tenant and source.
        """
        if (
            not isinstance(qualified_names, (list, tuple))
            or not qualified_names
            or any(
                not _valid_identifier(name) or name not in self.qualified_views
                for name in qualified_names
            )
        ):
            raise _denied("view_access_denied")


def resolve_query_scope(
    principal: Principal | None, *, source_id: str, repository: SemanticIndexRepository,
) -> AuthorizedQueryScope:
    """Intersect entitlement with an authoritative, source-specific live catalog.

    No fallback to the static demo catalog. Until the data-tier engine (AK-03)
    is integrated, expose only explicitly public views, never masked/restricted
    data or blacklisted objects. The SQL executor must still enforce this
    scope, validate AST relations, and use the source's read-only connection.
    """
    from app.services.auth.security import SecurityPolicyEngine
    from app.services.onboarding.catalog import semantic_entry_to_catalog_entry

    context = ResourceAuthorization().require_chat(principal)
    if not _valid_identifier(source_id):
        raise _denied("source_access_denied")
    granted = resolve_allowed_views(context.roles, context.allowed_views)
    if granted == []:
        return AuthorizedQueryScope(context, source_id, (), ())
    try:
        # Ask the trusted repository for all classifications in the granted
        # subset so an ambiguous relation name cannot be selected by filtering.
        rows = repository.list_active_views(
            tenant_id=context.tenant_id, source_id=source_id, allowed_views=granted,
        )
        if any(
            row.tenant_id != context.tenant_id or row.source_id != source_id
            or row.entry_type != "view" or row.indexing_state != "indexed"
            for row in rows
        ):
            raise _denied("catalog_scope_invalid")
        names = Counter(row.technical_name for row in rows)
        engine = SecurityPolicyEngine()
        chosen = sorted(
            (
                row for row in rows
                if engine.evaluate_entry(
                    context.principal, source_id=source_id, entry=row,
                ).allows_raw
                and names[row.technical_name] == 1
                and _valid_identifier(row.schema_name)
                and _valid_identifier(row.technical_name)
                and row.schema_qualified_name == f"{row.schema_name}.{row.technical_name}"
            ),
            key=lambda row: row.technical_name,
        )
        catalog = tuple(semantic_entry_to_catalog_entry(row) for row in chosen)
        return AuthorizedQueryScope(
            context, source_id, catalog, tuple(row.schema_qualified_name for row in chosen),
        )
    except AuthorizationError:
        raise
    except Exception as exc:
        raise AuthorizationError(
            "catalog_unavailable", "تعذر التحقق من كتالوج المؤسسة.",
        ) from exc
