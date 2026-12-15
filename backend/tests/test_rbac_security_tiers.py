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
