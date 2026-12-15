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
    _add_membership(auth_repo, user, user["tenant_id"])
    assert service.validate_token(token) is None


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
    _update_membership(auth_repo, user, roles={"owner": True})
    assert service.validate_token(token) is None
