"""AK-02 security regression tests against both auth repository implementations."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.services.auth import AuthService, InMemoryAuthRepository, PostgresAuthRepository
from app.services.auth.passwords import hash_password

PASSWORD = "FixturePass2026"


@pytest.fixture(params=["memory", "postgres"])
def auth_repo(request):
    """Keep PostgreSQL auth tables in a unique, disposable test schema."""
    if request.param == "memory":
        yield InMemoryAuthRepository()
        return

    import psycopg
    from psycopg import sql

    dsn = request.getfixturevalue("pg_dsn")
    schema = "auth_test_" + uuid4().hex
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))

    def connect(url):
        return psycopg.connect(url, options=f"-c search_path={schema}")

    try:
        repo = PostgresAuthRepository(database_url=dsn, connect_fn=connect)
        repo.ensure_schema()
        yield repo
    finally:
        with psycopg.connect(dsn) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def _account(repo, tenant="tenant-a"):
    return repo.create_user(
        email=f"{uuid4().hex}@example.test",
        password_hash=hash_password(PASSWORD, iterations=1000),
        display_name="Test member",
        tenant_id=tenant,
    )


def _expire(repo, token):
    past = datetime.now(timezone.utc) - timedelta(seconds=1)
    if isinstance(repo, InMemoryAuthRepository):
        repo._sessions[token]["expires_at"] = past
    else:
        from app.services.auth.repository import _token_hash

        with repo._connect() as conn:
            conn.execute(
                "UPDATE bay_sessions SET expires_at = %s WHERE token_hash = %s",
                (past, _token_hash(token)),
            )


def test_session_revocation_and_expiration(auth_repo):
    user = _account(auth_repo)
    service = AuthService(repository=auth_repo)
    first = service.login(email=user["email"], password=PASSWORD)["token"]
    second = service.login(email=user["email"], password=PASSWORD)["token"]
    assert service.validate_token(first) is not None
    assert service.logout(first)
    assert service.validate_token(first) is None
    assert not service.logout(first)
    assert service.validate_token(second) is not None
    _expire(auth_repo, second)
    assert service.validate_token(second) is None


@pytest.mark.parametrize("token", ["", "bad token", "not-ascii-\u0639", "x" * 129])
def test_malformed_session_token_rejected(auth_repo, token):
    service = AuthService(repository=auth_repo)
    assert service.validate_token(token) is None
    assert not service.logout(token)


def test_disabled_account_cannot_use_existing_session(auth_repo):
    user = _account(auth_repo)
    service = AuthService(repository=auth_repo)
    token = service.login(email=user["email"], password=PASSWORD)["token"]
    if isinstance(auth_repo, InMemoryAuthRepository):
        auth_repo._users[user["user_id"]]["is_active"] = False
    else:
        with auth_repo._connect() as conn:
            conn.execute(
                "UPDATE bay_users SET is_active = FALSE WHERE user_id = %s",
                (user["user_id"],),
            )
    assert service.validate_token(token) is None


def _update_membership(repo, user, *, active=True, roles=None, views=None):
    roles = ["viewer"] if roles is None else roles
    views = ["v_student_profile"] if views is None else views
    if isinstance(repo, InMemoryAuthRepository):
        repo._memberships[user["user_id"]].update(
            is_active=active, roles=roles, allowed_views=views
        )
    else:
        from psycopg.types.json import Jsonb

        with repo._connect() as conn:
            conn.execute(
                """
                UPDATE bay_memberships SET is_active = %s, roles = %s, allowed_views = %s
                WHERE membership_id = %s AND tenant_id = %s
                """,
                (active, Jsonb(roles), Jsonb(views), user["membership_id"], user["tenant_id"]),
            )


def _add_membership(repo, user, tenant, role="owner"):
    member = "mem_" + uuid4().hex
    if isinstance(repo, InMemoryAuthRepository):
        repo._memberships[member] = {
            "membership_id": member,
            "user_id": user["user_id"],
            "tenant_id": tenant,
            "is_active": True,
            "roles": [role],
            "allowed_views": [],
        }
    else:
        from psycopg.types.json import Jsonb

        with repo._connect() as conn:
            conn.execute(
                """
                INSERT INTO bay_memberships (membership_id, user_id, tenant_id, roles)
                VALUES (%s, %s, %s, %s)
                """,
                (member, user["user_id"], tenant, Jsonb([role])),
            )
    return member


def test_session_pins_membership_and_preserves_allowed_views(auth_repo):
    from app.services.auth import AuthenticationError

    user = _account(auth_repo)
    _update_membership(auth_repo, user)
    service = AuthService(repository=auth_repo)
    login = service.login(email=user["email"], password=PASSWORD)
    token = login["token"]
    assert login["principal"].allowed_views == ("v_student_profile",)
    _add_membership(auth_repo, user, "tenant-b")
    principal = service.validate_token(token)
    assert principal.tenant_id == "tenant-a"
    assert principal.membership_id == user["membership_id"]
    assert principal.roles == frozenset({"viewer"})
    assert principal.allowed_views == ("v_student_profile",)
    assert "members.manage" not in principal.permissions
    # No tenant selector on the existing login API: ambiguity fails closed.
    with pytest.raises(AuthenticationError):
        service.login(email=user["email"], password=PASSWORD)
    _update_membership(auth_repo, user, active=False)
    assert service.validate_token(token) is None


def test_session_creation_rejects_wrong_tenant_or_membership(auth_repo):
    from app.services.auth.repository import SessionBindingError

    user = _account(auth_repo)
    with pytest.raises(SessionBindingError):
        auth_repo.create_session(user_id=user["user_id"], tenant_id="other", ttl_minutes=5)
    with pytest.raises(SessionBindingError):
        auth_repo.create_session(
            user_id=user["user_id"], tenant_id=user["tenant_id"], ttl_minutes=5,
            membership_id="wrong-membership",
        )


def test_duplicate_membership_in_same_tenant_rejected(auth_repo):
    user = _account(auth_repo)
    service = AuthService(repository=auth_repo)
    token = service.login(email=user["email"], password=PASSWORD)["token"]
    if isinstance(auth_repo, InMemoryAuthRepository):
        # Corrupt in-memory state to exercise defense against legacy duplicates.
        _add_membership(auth_repo, user, user["tenant_id"])
        assert service.validate_token(token) is None
    else:
        from psycopg.errors import UniqueViolation

        with pytest.raises(UniqueViolation):
            _add_membership(auth_repo, user, user["tenant_id"])
        assert service.validate_token(token) is not None


def test_old_unbound_session_requires_login(auth_repo):
    user = _account(auth_repo)
    service = AuthService(repository=auth_repo)
    token = service.login(email=user["email"], password=PASSWORD)["token"]
    if isinstance(auth_repo, InMemoryAuthRepository):
        auth_repo._sessions[token].pop("membership_id")
    else:
        from app.services.auth.repository import _token_hash

        with auth_repo._connect() as conn:
            conn.execute(
                "UPDATE bay_sessions SET membership_id = NULL WHERE token_hash = %s",
                (_token_hash(token),),
            )
    assert service.validate_token(token) is None


def test_malformed_membership_does_not_grant_roles(auth_repo):
    user = _account(auth_repo)
    service = AuthService(repository=auth_repo)
    token = service.login(email=user["email"], password=PASSWORD)["token"]
    if isinstance(auth_repo, InMemoryAuthRepository):
        _update_membership(auth_repo, user, roles={"owner": True})
        assert service.validate_token(token) is None
    else:
        from psycopg.errors import CheckViolation

        with pytest.raises(CheckViolation):
            _update_membership(auth_repo, user, roles={"owner": True})
        assert service.validate_token(token) is not None


def test_tenant_context_is_immutable_and_bound_to_verified_identity(auth_repo):
    from dataclasses import FrozenInstanceError

    from app.services.auth.tenant_scope import TenantContext
    from app.services.onboarding.governance.identity import AuthorizationError

    user = _account(auth_repo)
    _update_membership(auth_repo, user)
    service = AuthService(repository=auth_repo)
    principal = service.login(email=user["email"], password=PASSWORD)["principal"]
    context = TenantContext.from_principal(principal)
    assert context.tenant_id == user["tenant_id"]
    assert context.user_id == user["user_id"]
    assert context.membership_id == user["membership_id"]
    assert context.session_id == principal.session_id
    assert context.roles == frozenset({"viewer"})
    assert context.allowed_views == ("v_student_profile",)
    assert context.permissions == principal.permissions
    context.require_tenant("tenant-a")
    for other in ("tenant-b", "", " tenant-a", "university-demo"):
        with pytest.raises(AuthorizationError) as denied:
            context.require_tenant(other)
        assert denied.value.code == "tenant_access_denied"
    with pytest.raises(FrozenInstanceError):
        context.principal = principal


def test_tenant_context_rejects_incomplete_or_untrusted_identity():
    from dataclasses import replace

    from app.services.auth.service import build_principal
    from app.services.auth.tenant_scope import TenantContext
    from app.services.onboarding.governance.identity import AuthorizationError

    principal = build_principal({
        "user_id": "user-a", "tenant_id": "tenant-a", "membership_id": "member-a",
        "session_id": "session-a", "roles": ["viewer"],
    })
    for invalid in (
        None,
        {"tenant_id": "tenant-a"},
        replace(principal, tenant_id=""),
        replace(principal, user_id=" "),
        replace(principal, membership_id=""),
        replace(principal, session_id=""),
        replace(principal, roles=frozenset()),
        replace(principal, permissions={"chat.use"}),
        replace(principal, allowed_views=(" ",)),
    ):
        with pytest.raises(AuthorizationError) as denied:
            TenantContext.from_principal(invalid)
        assert denied.value.code == "identity_required"


@pytest.mark.parametrize(
    ("role", "permission", "permitted"),
    [
        ("owner", "members.manage", True),
        ("admin", "members.manage", True),
        ("analyst", "members.manage", False),
        ("viewer", "members.manage", False),
        ("analyst", "conversations.export", True),
        ("viewer", "conversations.export", False),
        ("viewer", "chat.use", True),
        ("owner", "org.delete", True),
        ("admin", "org.delete", False),
        ("platform_admin", "members.manage", False),
        ("platform_admin", "onboarding.admin", True),
        ("onboarding_operator", "onboarding.catalog.read", True),
        ("onboarding_operator", "onboarding.admin", False),
        ("owner", "not.a.permission", False),
        ("owner", "", False),
    ],
)
def test_authorization_requires_explicit_role_permission(role, permission, permitted):
    from app.services.auth.authorization import AuthorizationEngine
    from app.services.auth.service import build_principal
    from app.services.onboarding.governance.identity import AuthorizationError

    principal = build_principal({
        "user_id": "user-a", "tenant_id": "tenant-a", "membership_id": "member-a",
        "session_id": "session-a", "roles": [role],
    })
    engine = AuthorizationEngine()
    if permitted:
        assert engine.require(principal, "tenant-a", permission).tenant_id == "tenant-a"
    else:
        with pytest.raises(AuthorizationError) as denied:
            engine.require(principal, "tenant-a", permission)
        assert denied.value.code == "permission_denied"

    # Even the owner or a technical administrator cannot cross the tenant boundary.
    with pytest.raises(AuthorizationError) as denied:
        engine.require(principal, "tenant-b", permission)
    assert denied.value.code == "tenant_access_denied"


def test_authorization_rejects_missing_identity_and_forged_permissions():
    from dataclasses import replace

    from app.services.auth.authorization import AuthorizationEngine
    from app.services.auth.service import build_principal
    from app.services.onboarding.governance.identity import AuthorizationError

    principal = build_principal({
        "user_id": "user-a", "tenant_id": "tenant-a", "membership_id": "member-a",
        "session_id": "session-a", "roles": ["viewer"],
    })
    engine = AuthorizationEngine()
    with pytest.raises(AuthorizationError) as denied:
        engine.require(None, "tenant-a", "chat.use")
    assert denied.value.code == "identity_required"
    forged = replace(principal, permissions=frozenset({"members.manage"}))
    with pytest.raises(AuthorizationError) as denied:
        engine.require_member_access(forged, "tenant-a")
    assert denied.value.code == "permission_denied"
    unknown_role = replace(principal, roles=frozenset({"viewer", "unknown"}))
    with pytest.raises(AuthorizationError):
        engine.require(unknown_role, "tenant-a", "chat.use")
    without_permission = replace(principal, permissions=frozenset())
    with pytest.raises(AuthorizationError):
        engine.require(without_permission, "tenant-a", "chat.use")


def test_authorization_uses_current_membership_not_previous_role(auth_repo):
    from app.services.auth.authorization import AuthorizationEngine
    from app.services.onboarding.governance.identity import AuthorizationError

    user = _account(auth_repo)
    _update_membership(auth_repo, user, roles=["admin"])
    service = AuthService(repository=auth_repo)
    token = service.login(email=user["email"], password=PASSWORD)["token"]
    engine = AuthorizationEngine()
    assert engine.require_member_access(
        service.validate_token(token), "tenant-a"
    ).tenant_id == "tenant-a"
    _update_membership(auth_repo, user, roles=["viewer"])
    with pytest.raises(AuthorizationError) as denied:
        engine.require_member_access(service.validate_token(token), "tenant-a")
    assert denied.value.code == "permission_denied"


@pytest.mark.parametrize("tenant", [" tenant-a", "tenant-a ", "", " "])
def test_session_issuance_rejects_noncanonical_tenant(auth_repo, tenant):
    from app.services.auth.repository import SessionBindingError

    # New malformed memberships are refused, and invalid session scopes remain denied.
    with pytest.raises(SessionBindingError):
        _account(auth_repo, tenant=tenant)
    user = _account(auth_repo)
    with pytest.raises(SessionBindingError):
        auth_repo.create_session(
            user_id=user["user_id"], tenant_id=tenant, ttl_minutes=5,
            membership_id=user["membership_id"],
        )


def test_persisted_session_with_wrong_tenant_is_rejected(auth_repo):
    user = _account(auth_repo)
    service = AuthService(repository=auth_repo)
    token = service.login(email=user["email"], password=PASSWORD)["token"]
    if isinstance(auth_repo, InMemoryAuthRepository):
        auth_repo._sessions[token]["tenant_id"] = " tenant-a"
        assert service.validate_token(token) is None
    else:
        from psycopg.errors import IntegrityError

        from app.services.auth.repository import _token_hash

        with pytest.raises(IntegrityError), auth_repo._connect() as conn:
            conn.execute(
                "UPDATE bay_sessions SET tenant_id = %s WHERE token_hash = %s",
                (" tenant-a", _token_hash(token)),
            )
        assert service.validate_token(token) is not None
