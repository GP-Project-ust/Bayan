"""Institutional member management use cases (UC-04, FR-02/04).

No tenant, role or permission is taken from an HTTP header/body as identity.
The repository revalidates the authenticated session inside its transaction.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping
from typing import Any

from app.services.auth.authorization import AuthorizationEngine
from app.services.auth.member_repository import MemberRecord, TenantMemberRepository
from app.services.auth.passwords import hash_password, validate_password_policy
from app.services.auth.repository import (
    DEFAULT_TENANT_ID,
    InMemoryAuthRepository,
    PostgresAuthRepository,
)
from app.services.auth.tenant_scope import TenantContext
from app.services.onboarding.governance.identity import Principal


class MemberNotFoundError(LookupError):
    """Identical result for an unknown member and a member in another tenant."""


class CatalogScopeUnavailable(RuntimeError):
    """The authoritative grant catalog cannot be checked safely."""


class MemberValidationError(ValueError):
    """A safe, public validation failure that never embeds request values."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


_ELIGIBLE_CLASSIFICATIONS = frozenset({"public", "masked", "restricted"})


def _load_tenant_onboarding_organizations(tenant_id: str) -> list[Mapping[str, Any]]:
    """Read this tenant's onboarding organizations for grant validation only.

    PostgreSQL is queried read-only without creating or altering schema. Other
    configured state backends are read through the regular state repository.
    """
    import os

    from app.core.config import get_settings

    cfg = get_settings()
    env_mode = os.getenv("BAYAN_ENV", "development").strip().lower()
    configured = os.getenv("BAYAN_ONBOARDING_STATE_BACKEND", "").strip().lower()
    backend = (
        "postgres"
        if env_mode == "production" or configured == "postgres"
        else configured or "memory"
    )
    if backend == "postgres":
        import json

        import psycopg
        from psycopg.errors import UndefinedTable

        try:
            with psycopg.connect(cfg.database_url, connect_timeout=5) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT payload_json FROM onboarding_organizations "
                        "WHERE tenant_id = %s",
                        (tenant_id,),
                    )
                    rows = cur.fetchall()
        except UndefinedTable:
            return []
        organizations: list[Mapping[str, Any]] = []
        for (payload,) in rows:
            if isinstance(payload, str):
                payload = json.loads(payload)
            if isinstance(payload, Mapping):
                organizations.append(payload)
        return organizations

    from app.services.onboarding.persistence import create_state_repository

    snapshot = create_state_repository(
        backend=backend, database_url=cfg.database_url,
    ).load_snapshot()
    if snapshot is None:
        return []
    stored = snapshot.state.get("organizations") or {}
    if not isinstance(stored, dict):
        return []
    return [
        organization
        for org_id, organization in stored.items()
        if isinstance(organization, Mapping)
        and str(organization.get("tenant_id") or organization.get("id") or org_id) == tenant_id
    ]


def _approved_onboarding_scenes(tenant_id: str) -> list[Mapping[str, Any]]:
    """Return approved, eligible scenes in this tenant's onboarding state."""
    from app.services.scenes import list_organization_scenes

    scenes: list[Mapping[str, Any]] = []
    for organization in _load_tenant_onboarding_organizations(tenant_id):
        for scene in list_organization_scenes(organization):
            name = str(scene.get("id") or "").strip()
            classification = str(scene.get("classification") or "").strip().lower()
            if (
                scene.get("approved") is True
                and name
                and classification in _ELIGIBLE_CLASSIFICATIONS
            ):
                scenes.append(scene)
    return scenes


def _approved_onboarding_view_counts(tenant_id: str) -> Counter[str]:
    """Count approved, eligible scenes in this tenant's onboarding state."""
    return Counter(
        str(scene.get("id") or "").strip()
        for scene in _approved_onboarding_scenes(tenant_id)
    )


def validate_catalog_grants(tenant_id: str, views: tuple[str, ...]) -> None:
    """Require exact, unambiguous view names from this tenant's catalog.

    In live catalog modes, an approved onboarding scene for the same tenant is
    authoritative before activation/indexing; query-time enforcement still
    requires the indexed tenant catalog. Duplicate or foreign names never pass.
    The general SQL catalog intentionally falls back to demo views on errors.
    Never use that fallback to authorize grants for an institutional tenant.
    A static demo catalog is usable only in explicitly configured demo mode.
    This validates membership grants, not the later data-tier enforcement.
    """
    if not views:
        return
    from app.core.config import get_settings

    try:
        cfg = get_settings()
        source = str(cfg.catalog_source).strip().lower()
        if source == "static_v1":
            if tenant_id != DEFAULT_TENANT_ID or tenant_id != cfg.catalog_tenant_id:
                raise CatalogScopeUnavailable("Static demo catalog is not tenant authority")
            from app.agents.sql_catalog import get_catalog

            names = Counter(entry.view for entry in get_catalog(tenant_id=tenant_id))
            approved: Counter[str] = Counter()
        elif source in {"auto", "semantic_v2"}:
            from psycopg.errors import UndefinedTable

            from app.services.onboarding.indexing import PgVectorSemanticRepository

            try:
                entries = PgVectorSemanticRepository().list_active_views(
                    tenant_id=tenant_id,
                    allowed_views=views,
                    allowed_classifications=tuple(sorted(_ELIGIBLE_CLASSIFICATIONS)),
                )
            except UndefinedTable:
                entries = []
            names = Counter(
                entry.technical_name for entry in entries
                if entry.tenant_id == tenant_id
                and entry.entry_type == "view"
                and entry.indexing_state == "indexed"
                and entry.classification.lower() in _ELIGIBLE_CLASSIFICATIONS
            )
            approved = _approved_onboarding_view_counts(tenant_id)
            from app.services.auth.security.gateway import discover_setup_relations

            setup_rels = Counter(
                item["id"] for item in discover_setup_relations(tenant_id)
            )
        else:
            raise CatalogScopeUnavailable("Unknown catalog configuration")
    except CatalogScopeUnavailable:
        raise
    except Exception as exc:
        raise CatalogScopeUnavailable("Authoritative catalog unavailable") from exc
    if source == "static_v1":
        invalid = any(names[view] != 1 for view in views)
    else:
        invalid = any(
            names[view] > 1
            or approved[view] > 1
            or setup_rels[view] > 1
            or (names[view] == 0 and approved[view] == 0 and setup_rels[view] == 0)
            for view in views
        )
    if invalid:
        raise MemberValidationError(
            "invalid_scene_grant",
            "أحد المشاهد المختارة غير معتمد أو غير متاح لهذه المؤسسة.",
        )


def list_grantable_views(tenant_id: str) -> list[dict[str, str]]:
    """Return exactly the scenes this tenant may grant to a member.

    Uses the same authority as ``validate_catalog_grants``: the static demo
    catalog in explicit demo mode, otherwise indexed semantic views plus
    approved onboarding scenes. Ambiguous or foreign names are never offered.
    """
    from app.core.config import get_settings

    try:
        cfg = get_settings()
        source = str(cfg.catalog_source).strip().lower()
        if source == "static_v1":
            if tenant_id != DEFAULT_TENANT_ID or tenant_id != cfg.catalog_tenant_id:
                raise CatalogScopeUnavailable("Static demo catalog is not tenant authority")
            from app.agents.sql_catalog import get_catalog

            return [
                {"id": entry.view, "name_ar": entry.description}
                for entry in get_catalog(tenant_id=tenant_id)
            ]
        if source not in {"auto", "semantic_v2"}:
            raise CatalogScopeUnavailable("Unknown catalog configuration")
        from psycopg.errors import UndefinedTable

        from app.services.onboarding.indexing import PgVectorSemanticRepository

        try:
            entries = PgVectorSemanticRepository().list_active_views(
                tenant_id=tenant_id,
                allowed_views=None,
                allowed_classifications=tuple(sorted(_ELIGIBLE_CLASSIFICATIONS)),
            )
        except UndefinedTable:
            entries = []
        indexed_counts: Counter[str] = Counter()
        labels: dict[str, str] = {}
        for entry in entries:
            if (
                entry.tenant_id == tenant_id
                and entry.entry_type == "view"
                and entry.indexing_state == "indexed"
                and entry.classification.lower() in _ELIGIBLE_CLASSIFICATIONS
            ):
                indexed_counts[entry.technical_name] += 1
                labels.setdefault(
                    entry.technical_name, entry.label_ar or entry.technical_name,
                )
        approved_counts: Counter[str] = Counter()
        for scene in _approved_onboarding_scenes(tenant_id):
            name = str(scene.get("id") or "").strip()
            approved_counts[name] += 1
            labels.setdefault(name, str(scene.get("name_ar") or name))
        from app.services.auth.security.gateway import discover_setup_relations

        setup_counts: Counter[str] = Counter()
        for rel in discover_setup_relations(tenant_id):
            name = str(rel.get("id") or "").strip()
            if name:
                setup_counts[name] += 1
                labels.setdefault(name, str(rel.get("name_ar") or name))
        grantable = [
            {"id": name, "name_ar": labels[name]}
            for name in labels
            if indexed_counts[name] <= 1
            and approved_counts[name] <= 1
            and setup_counts[name] <= 1
            and (indexed_counts[name] or approved_counts[name] or setup_counts[name])
        ]
        return sorted(grantable, key=lambda item: (item["name_ar"], item["id"]))
    except CatalogScopeUnavailable:
        raise
    except Exception as exc:
        raise CatalogScopeUnavailable("Authoritative catalog unavailable") from exc


class MemberService:
    def __init__(
        self,
        repository: PostgresAuthRepository | InMemoryAuthRepository,
        *,
        grant_validator: Callable[[str, tuple[str, ...]], None] | None = None,
    ):
        self._engine = AuthorizationEngine()
        self._members = TenantMemberRepository(
            repository, grant_validator=grant_validator or validate_catalog_grants,
        )

    def _context(self, principal: Principal | None) -> TenantContext:
        context = self._engine.require_identity(principal)
        return self._engine.require_member_access(context.principal, context.tenant_id)

    def list_members(
        self, principal: Principal | None, *, limit: int = 50, offset: int = 0,
    ) -> list[MemberRecord]:
        return self._members.list_members(self._context(principal), limit=limit, offset=offset)

    def list_grantable_views(self, principal: Principal | None) -> list[dict[str, str]]:
        return list_grantable_views(self._context(principal).tenant_id)

    def create_member(
        self, principal: Principal | None, *, email: str, display_name: str,
        password: str, role: str, allowed_views: tuple[str, ...],
        permissions: tuple[str, ...] | None = None,
    ) -> MemberRecord:
        context = self._context(principal)
        self._engine.require_role_assignment(context, role)
        try:
            validate_password_policy(password)
        except ValueError as exc:
            raise MemberValidationError("invalid_password", str(exc)) from exc
        return self._members.create_member(
            context, email=email, display_name=display_name.strip(),
            password_hash=hash_password(password), role=role, allowed_views=allowed_views,
            permissions=permissions,
        )

    def update_member(
        self, principal: Principal | None, user_id: str, *, role: str | None = None,
        allowed_views: tuple[str, ...] | None = None, is_active: bool | None = None,
        permissions: tuple[str, ...] | None = None,
    ) -> MemberRecord:
        context = self._context(principal)
        if role is None and allowed_views is None and is_active is None and permissions is None:
            raise ValueError("Empty member update")
        changed = self._members.update_member(
            context, user_id, role=role, allowed_views=allowed_views, is_active=is_active,
            permissions=permissions,
        )
        if changed is None:
            raise MemberNotFoundError("Member not found")
        return changed
