"""اختبارات صفحة ونقاط فحص الفهرسة (/dev/indexer) — فوق فهرس pgvector حي (ADR-008)."""

import psycopg
import pytest
from psycopg.rows import dict_row

from app.api.v1.endpoints import dev_indexer
from app.core.config import get_settings
from app.services.ingestion.exceptions import VectorStoreError
from tests.test_ingestion.conftest import make_pipeline


@pytest.fixture(autouse=True)
def _enable_dev_playground(monkeypatch):
    monkeypatch.setattr(get_settings(), "enable_playground", True)

TENANT_A = "جامعة العلوم والتكنولوجيا"
TENANT_B = "جامعة صنعاء"


@pytest.fixture()
def memory_indexer(client, monkeypatch, pg_dsn, pg_repository):
    """حقن فهرس pgvector الاختباري بدل قاعدة الإنتاج — بلا أي اتصال خارجي.

    مستودع واحد مشترك لكل الاختبار (لا خط جديد لكل نداء — وإلا ضاع المرجع).
    """
    monkeypatch.setattr(dev_indexer, "get_document_index", lambda: _shared_index(pg_dsn))
    monkeypatch.setattr(
        dev_indexer,
        "build_persistent_pipeline",
        lambda repository=None: make_pipeline(pg_dsn, pg_repository),
    )
    return client


_SHARED_INDEX_CACHE: dict[str, object] = {}


def _shared_index(dsn: str):
    from app.core.config import get_settings as _gs
    from app.services.ingestion.pgvector_index import PgVectorDocumentIndex

    if dsn not in _SHARED_INDEX_CACHE:
        _SHARED_INDEX_CACHE[dsn] = PgVectorDocumentIndex(
            dsn, dimensions=_gs().embedding_dimensions, max_retries=0
        )
    return _SHARED_INDEX_CACHE[dsn]


def test_indexer_page_served_arabic_rtl(client):
    response = client.get("/dev/indexer")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    body = response.text
    assert 'dir="rtl"' in body
    assert "بيان" in body
    assert "/dev/indexer/search" in body


def test_indexer_page_is_single_file_offline(client):
    body = client.get("/dev/indexer").text
    assert "fonts.googleapis" not in body
    assert "http://cdn" not in body


def test_indexer_tools_disabled_in_production(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "enable_playground", False)
    assert client.get("/dev/indexer").status_code == 404
    assert client.get("/dev/indexer/status").status_code == 404


def test_status_reports_down_without_service(client, monkeypatch):
    def boom():
        raise RuntimeError("لا يوجد خادم")

    monkeypatch.setattr(dev_indexer, "get_document_index", boom)
    response = client.get("/dev/indexer/status")
    assert response.status_code == 200  # الحالة لا تنهار — تُخبر بوضوح
    body = response.json()
    assert body["pgvector"] == "down"
    assert body["embedding_provider"] == get_settings().llm_provider


def test_ingest_then_status_counts_chunks(memory_indexer):
    ingest = client_post(memory_indexer, "/dev/indexer/ingest")
    assert ingest["files"] == 5
    assert ingest["chunks"] > 0
    status = memory_indexer.get("/dev/indexer/status").json()
    assert status["pgvector"] == "up"
    assert status["indexed"] is True
    assert status["points_count"] == ingest["chunks"]


def test_ingest_is_idempotent(memory_indexer):
    first = client_post(memory_indexer, "/dev/indexer/ingest")
    second = client_post(memory_indexer, "/dev/indexer/ingest")
    assert second["chunks"] == first["chunks"]
    assert second["skipped_files"] == 5
    assert second["embedded_chunks"] == 0
    assert second["upserted_chunks"] == 0
    status = memory_indexer.get("/dev/indexer/status").json()
    assert status["points_count"] == first["chunks"]  # تحديث لا ازدواج


def test_search_returns_hits_with_full_payload(memory_indexer):
    client_post(memory_indexer, "/dev/indexer/ingest")
    response = memory_indexer.post(
        "/dev/indexer/search",
        json={"query": "غرامة التأخير في السداد", "tenant": TENANT_A, "top_k": 5},
    )
    assert response.status_code == 200
    hits = response.json()["hits"]
    assert len(hits) > 0
    for hit in hits:
        payload = hit["payload"]
        for key in (
            "document",
            "version",
            "classification",
            "tenant",
            "section",
            "text",
            "tenant_id",
            "document_id",
            "version_id",
            "chunk_id",
            "page_number",
            "security_level",
            "point_identity_sha256",
        ):
            assert key in payload, f"حقل مفقود من الحمولة: {key}"
        assert payload["page_number"] is None  # لا نختلق صفحات لملفات TXT
        assert hit["score"] >= 0


def test_search_tenant_isolation_negative(memory_indexer):
    """اختبار سلبي: بحث مستأجر لا يعيد مقاطع مستأجر آخر أبدًا."""
    client_post(memory_indexer, "/dev/indexer/ingest")
    for tenant in (TENANT_A, TENANT_B):
        response = memory_indexer.post(
            "/dev/indexer/search",
            json={"query": "الرسوم والقبول والاختبارات والتخرج", "tenant": tenant, "top_k": 20},
        )
        assert response.status_code == 200
        hits = response.json()["hits"]
        assert len(hits) > 0, f"لا نتائج للمستأجر {tenant} — الفلترة كسرت البحث كله"
        for hit in hits:
            assert hit["payload"]["tenant"] == tenant, "تسريب مقاطع بين المستأجرين!"


def test_search_before_ingest_guides_user(memory_indexer):
    response = memory_indexer.post("/dev/indexer/search", json={"query": "أي شيء", "top_k": 3})
    assert response.status_code == 409
    assert "فهرسة" in response.json()["detail"]


def test_search_without_tenant_context_fails_closed(memory_indexer):
    client_post(memory_indexer, "/dev/indexer/ingest")
    response = memory_indexer.post(
        "/dev/indexer/search",
        json={"query": "شروط القبول", "top_k": 3},
    )
    assert response.status_code == 422
    assert "المؤسسة" in response.json()["detail"]


def test_search_validates_top_k(memory_indexer):
    response = memory_indexer.post("/dev/indexer/search", json={"query": "سؤال", "top_k": 99})
    assert response.status_code == 422


def test_search_rejects_whitespace_only_query(memory_indexer):
    response = memory_indexer.post(
        "/dev/indexer/search",
        json={"query": "   ", "tenant": TENANT_A},
    )
    assert response.status_code == 422


def test_search_rejects_blank_or_invisible_tenant(memory_indexer):
    client_post(memory_indexer, "/dev/indexer/ingest")
    for tenant in ("   ", f"{TENANT_A}\u200b", f"{TENANT_A}\u202e"):
        response = memory_indexer.post(
            "/dev/indexer/search",
            json={"query": "شروط القبول", "tenant": tenant},
        )
        assert response.status_code == 422, tenant


def test_search_index_failure_is_sanitized_503(memory_indexer, monkeypatch):
    client_post(memory_indexer, "/dev/indexer/ingest")

    class _ExplodingPipeline:
        def search(self, *_args, **_kwargs):
            raise VectorStoreError("secret internal pgvector detail")

    monkeypatch.setattr(
        dev_indexer, "build_persistent_pipeline", lambda repository=None: _ExplodingPipeline()
    )
    response = memory_indexer.post(
        "/dev/indexer/search",
        json={"query": "شروط القبول", "tenant": TENANT_A},
    )
    assert response.status_code == 503
    assert "secret internal" not in response.text


def test_search_index_probe_failure_is_sanitized_503(memory_indexer, monkeypatch):
    class _ExplodingProbe:
        def has_schema(self):
            raise VectorStoreError("secret collection probe detail")

    monkeypatch.setattr(dev_indexer, "get_document_index", lambda: _ExplodingProbe())
    response = memory_indexer.post(
        "/dev/indexer/search",
        json={"query": "شروط القبول", "tenant": TENANT_A},
    )
    assert response.status_code == 503
    assert "secret collection" not in response.text


def test_search_embedding_failure_returns_503(memory_indexer, monkeypatch):
    from app.services.ingestion.embedder import OfficialEmbeddingService
    from app.services.ingestion.exceptions import EmbeddingError

    client_post(memory_indexer, "/dev/indexer/ingest")

    def boom(self, _texts):
        raise EmbeddingError("secret embedding detail")

    monkeypatch.setattr(OfficialEmbeddingService, "embed", boom)
    response = memory_indexer.post(
        "/dev/indexer/search",
        json={"query": "شروط القبول", "tenant": TENANT_A},
    )
    assert response.status_code == 503
    assert "secret embedding" not in response.text
    assert "تضمين" in response.json()["detail"]


def test_ingest_missing_documents_directory_is_sanitized(memory_indexer, monkeypatch, tmp_path):
    missing = tmp_path / "secret-server-directory"
    monkeypatch.setattr(dev_indexer, "_DOCUMENTS_DIR", missing)
    response = memory_indexer.post("/dev/indexer/ingest")
    assert response.status_code == 500
    assert "secret-server-directory" not in response.text
    assert str(missing) not in response.text


def test_ingest_dimension_mismatch_returns_409(memory_indexer, pg_dsn):
    # جدول نقاط بأبعاد مختلفة عن إعداد التضمين — يرفض بلا حذف أو إعادة إنشاء
    with psycopg.connect(pg_dsn, row_factory=dict_row) as connection:
        connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
        connection.execute("DROP SCHEMA IF EXISTS bayan_ingestion CASCADE")
        connection.execute("CREATE SCHEMA bayan_ingestion")
        connection.execute(
            "CREATE TABLE bayan_ingestion.document_points ("
            "point_id TEXT PRIMARY KEY, tenant_id TEXT, document_id TEXT,"
            " version_id TEXT, chunk_id TEXT, indexing_key TEXT,"
            " indexing_status TEXT, security_level TEXT, embedding vector(8))"
        )
        connection.commit()
    _SHARED_INDEX_CACHE.pop(pg_dsn, None)

    response = memory_indexer.post("/dev/indexer/ingest")
    assert response.status_code == 409
    assert "لا تطابق" in response.json()["detail"]


def test_ingest_embedding_failure_returns_503(memory_indexer, monkeypatch):
    from app.services.ingestion.embedder import OfficialEmbeddingService
    from app.services.ingestion.exceptions import EmbeddingError

    def boom(self, _texts):
        raise EmbeddingError("secret ingest embedding detail")

    monkeypatch.setattr(OfficialEmbeddingService, "embed", boom)
    response = memory_indexer.post("/dev/indexer/ingest")
    assert response.status_code == 503
    assert "secret ingest embedding" not in response.text
    assert "تضمين" in response.json()["detail"]


def test_ingest_index_client_failure_returns_503(memory_indexer, monkeypatch):
    def boom(*_args, **_kwargs):
        raise VectorStoreError("secret index client detail")

    monkeypatch.setattr(dev_indexer, "build_persistent_pipeline", boom)
    response = memory_indexer.post("/dev/indexer/ingest")
    assert response.status_code == 503
    assert "secret index client" not in response.text


def client_post(test_client, path):
    response = test_client.post(path)
    assert response.status_code == 200, response.text
    return response.json()
