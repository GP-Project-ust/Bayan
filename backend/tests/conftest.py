"""تهيئة مشتركة لاختبارات بيان."""

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture()
def client() -> TestClient:
    """عميل اختبار جاهز — يُشغّل دورة حياة التطبيق."""
    with TestClient(app) as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# قاعدة اختبار pgvector (ADR-008) — جلسة pgserver واحدة أو BAYAN_TEST_DATABASE_URL
# ---------------------------------------------------------------------------

TEST_DATABASE_URL_ENV = "BAYAN_TEST_DATABASE_URL"


def _fresh_test_dsn() -> str:
    import os

    import psycopg

    dsn = os.getenv(TEST_DATABASE_URL_ENV, "").strip()
    if not dsn:
        pgserver = pytest.importorskip(
            "pgserver", reason="اختبارات pgvector تتطلب pgserver أو BAYAN_TEST_DATABASE_URL"
        )
        server = pgserver.get_server("/tmp/bayan-test-pgdata")
        dsn = server.get_uri()
    if dsn.startswith("postgres://"):
        dsn = "postgresql://" + dsn[len("postgres://"):]

    connection = psycopg.connect(dsn)
    try:
        connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
        connection.execute("DROP SCHEMA IF EXISTS bayan_ingestion CASCADE")
        connection.execute("DROP TABLE IF EXISTS bayan_ai_settings")
        connection.execute("DROP TABLE IF EXISTS bayan_agent_instructions")
        connection.commit()
    finally:
        connection.close()
    return dsn


@pytest.fixture()
def pg_dsn() -> str:
    """DSN قاعدة اختبار pgvector حية مع مخطط نظيف قبل كل اختبار."""
    return _fresh_test_dsn()


@pytest.fixture()
def pg_repository(pg_dsn):
    """مستودع الحالة المرجعية في PostgreSQL — مطلوب للبحث الموثق (الوصل المرجعي)."""
    from app.services.ingestion.postgres_repository import PostgresIngestionRepository

    repository = PostgresIngestionRepository(dsn=pg_dsn)
    repository.initialize_schema()
    return repository
