"""عقد تخزين المستندات مع PostgreSQL حقيقي، على قاعدة اختبار منفصلة عند ضبطها."""

import os
from dataclasses import replace
from uuid import uuid4

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

from app.core.config import get_settings
from app.services.ingestion.exceptions import RepositoryError
from app.services.ingestion.postgres_repository import PostgresIngestionRepository
from app.services.ingestion.tenant_scope import TenantScope
from tests.test_ingestion.conftest import CountingEmbeddings, make_pipeline, write_policy

BODY = "المادة 1: قاعدة ثابتة.\nالمادة 2: النص القديم."


@pytest.fixture()
def postgres_repository(monkeypatch):
    dsn = os.getenv("BAYAN_INGESTION_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("يتطلب PostgreSQL محلياً وBAYAN_INGESTION_TEST_DATABASE_URL مخصصاً للاختبار")
    params = conninfo_to_dict(dsn)
    if (
        params.get("host") != "127.0.0.1"
        or params.get("hostaddr", "127.0.0.1") != "127.0.0.1"
        or not params.get("dbname", "").endswith("_ingestion_test")
    ):
        pytest.fail("يجب أن يشير رابط الاختبار إلى قاعدة محلية معزولة باسم *_ingestion_test")
    monkeypatch.setenv("DATABASE_URL", dsn)
    get_settings.cache_clear()
    try:
        repo = PostgresIngestionRepository()
        repo.initialize_schema()
        yield repo, dsn
    finally:
        get_settings.cache_clear()


def _version_history(dsn, tenant, doc_id):
    with psycopg.connect(dsn, connect_timeout=3) as connection:
        rows = connection.execute(
            """
            SELECT v.version_no, v.status, COUNT(c.chunk_id)
            FROM bayan_ingestion.document_versions v
            LEFT JOIN bayan_ingestion.document_chunks c ON c.version_id = v.version_id
            WHERE v.tenant_id = %s AND v.document_id = %s
            GROUP BY v.version_id ORDER BY v.version_no
            """,
            (tenant, doc_id),
        ).fetchall()
    return rows


def test_postgres_preserves_identity_history_and_tenant_scoped_incremental_indexing(
    postgres_repository, tmp_path, memory_client,
):
    repository, dsn = postgres_repository
    a, b = f"pg-a-{uuid4().hex}", f"pg-b-{uuid4().hex}"
    scope_a, scope_b = TenantScope.public_only(a), TenantScope.trusted_all(b)
    a_path = write_policy(tmp_path, name="one.txt", tenant=a, body=BODY)
    b_path = write_policy(tmp_path, name="two.txt", tenant=b, classification="داخلي")
    embeddings = CountingEmbeddings()
    pipeline = make_pipeline(memory_client, repository, embedding_function=embeddings)
    assert pipeline.ingest_path(a_path, source_root=tmp_path).embedded_chunks == 2
    assert pipeline.ingest_path(b_path, source_root=tmp_path).embedded_chunks == 1

    # اتصال جديد يقرأ نفس الحالة ولا يعتمد على ذاكرة المثيل الذي كتبها.
    reopened = PostgresIngestionRepository()
    (summary,) = reopened.list_documents(scope_a)
    doc_id = summary.document_id
    original = reopened.get(a, doc_id)
    assert original is not None and original.status == summary.status == "indexed"
    assert reopened.get(b, doc_id) is None
    assert reopened.list_documents(TenantScope.public_only(b)) == []
    (other,) = reopened.list_documents(scope_b)
    assert reopened.get(a, other.document_id) is None
    assert reopened.list_by_source_directory(str(tmp_path.resolve()), frozenset({a})) == [original]
    assert reopened.list_by_source_directory(str(tmp_path.resolve()), frozenset()) == []

    write_policy(
        tmp_path, name="one.txt", tenant=a, version="2.0", body=BODY.replace("القديم", "الجديد")
    )
    with_reopened = make_pipeline(memory_client, reopened, embedding_function=embeddings)
    updated = with_reopened.ingest_path(a_path, source_root=tmp_path)
    assert updated.embedded_chunks == updated.reused_embeddings == 1 and updated.retired_chunks == 2
    current = reopened.get(a, doc_id)
    assert current is not None and current.version_id != original.version_id
    assert current.version_no == "2.0" and current.status == "indexed"
    assert _version_history(dsn, a, doc_id) == [("1.0", "superseded", 2), ("2.0", "indexed", 2)]
    unchanged = with_reopened.ingest_path(a_path, source_root=tmp_path)
    assert unchanged.skipped_files == 1
    assert unchanged.upserted_chunks == unchanged.embedded_chunks == 0
    assert embeddings.text_count == 4

    assert with_reopened.withdraw(scope_a, doc_id) == 2
    assert reopened.get(a, doc_id).status == "withdrawn"
    assert reopened.list_documents(scope_a) == [] and pipeline.index.count(scope_a) == 0
    assert reopened.list_documents(scope_b) == [other] and pipeline.index.count(scope_b) == 1
    assert _version_history(dsn, a, doc_id) == [("1.0", "superseded", 2), ("2.0", "withdrawn", 2)]


def test_postgres_rolls_back_partial_chunks_and_rejects_conflicting_tenant_or_generation(
    postgres_repository, tmp_path, memory_client,
):
    repository, dsn = postgres_repository
    a, b = f"pg-a-{uuid4().hex}", f"pg-b-{uuid4().hex}"
    pipeline = make_pipeline(memory_client, repository)
    for filename, tenant in (("a.txt", a), ("b.txt", b)):
        path = write_policy(tmp_path, name=filename, tenant=tenant, body=BODY)
        pipeline.ingest_path(path, source_root=tmp_path)
    (doc_a,) = repository.list_documents(TenantScope.public_only(a))
    (doc_b,) = repository.list_documents(TenantScope.public_only(b))
    state = repository.get(a, doc_a.document_id)
    other = repository.get(b, doc_b.document_id)
    assert state is not None and other is not None
    first, second = state.chunks

    broken = replace(
        state, status="indexing", title="كتابة يجب التراجع عنها",
        chunks=(first, replace(second, chunk_no=first.chunk_no)),
    )
    with pytest.raises(RepositoryError) as error:
        repository.save_indexed(broken)
    assert isinstance(error.value.__cause__, psycopg.errors.UniqueViolation)
    assert repository.get(a, state.document_id) == state
    assert _version_history(dsn, a, state.document_id) == [("1.0", "indexed", 2)]

    with pytest.raises(RepositoryError, match="هوية المستند"):
        repository.save_indexed(replace(broken, tenant_id=b))
    with pytest.raises(RepositoryError, match="هوية الإصدار"):
        repository.save_indexed(replace(other, version_id=state.version_id))
    assert repository.get(b, other.document_id) == other
    assert _version_history(dsn, b, other.document_id) == [("1.0", "indexed", 2)]

    new_generation = replace(state, status="indexing", indexing_key="new-generation")
    repository.save_indexed(new_generation)
    with pytest.raises(RepositoryError, match="تغير جيل"):
        repository.mark_indexed(a, state.document_id, state.indexing_key)
    with pytest.raises(RepositoryError, match="تغير جيل"):
        repository.mark_indexed(b, state.document_id, new_generation.indexing_key)
    repository.mark_withdrawn(b, state.document_id)
    (pending,) = repository.list_documents(TenantScope.public_only(a))
    assert pending.status == "indexing" and pending.indexed_at is None
    assert repository.get(a, state.document_id) == new_generation
    repository.mark_indexed(a, state.document_id, new_generation.indexing_key)
    assert repository.get(a, state.document_id) == replace(new_generation, status="indexed")


def test_postgres_requires_official_platform_database_configuration(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///invalid-for-postgres.sqlite3")
    get_settings.cache_clear()
    try:
        with pytest.raises(RepositoryError, match="للمنصة"):
            PostgresIngestionRepository()
    finally:
        get_settings.cache_clear()
