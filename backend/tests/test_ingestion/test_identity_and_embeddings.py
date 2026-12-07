"""اختبارات SHA-256 ومصنع التضمين الرسمي والتحقق من الأبعاد."""

import uuid

import httpx
import pytest

from app.core import qdrant
from app.core.config import get_settings
from app.core.qdrant import ensure_collection, get_embeddings
from app.services.ingestion.embedder import EmbeddingConfig, OfficialEmbeddingService
from app.services.ingestion.exceptions import EmbeddingError, VectorDimensionError
from app.services.ingestion.identity import (
    chunk_identity,
    document_identity,
    point_identity,
    sha256_bytes,
    sha256_text,
    version_identity,
)
from app.services.ingestion.loader import TxtDocumentLoader
from app.services.ingestion.pipeline import build_ingestion_pipeline
from app.services.onboarding.indexing.embedder import (
    OfficialEmbeddingService as OnboardingEmbeddingService,
)
from tests.test_ingestion.conftest import write_policy


def test_sha256_fingerprints_are_stable_and_domain_separated():
    assert sha256_bytes(b"abc") == sha256_bytes(b"abc")
    assert sha256_text("abc") == sha256_bytes(b"abc")
    doc = document_identity("Tenant A", "policy.txt")
    version = version_identity(doc, "1", sha256_bytes(b"abc"))
    chunk = chunk_identity(version, "config", 0, 10, 20, sha256_text("abc"))
    assert len({doc, version, chunk}) == 3
    assert all(len(value) == 64 for value in (doc, version, chunk))


def test_point_uuid_is_deterministic_and_retains_complete_sha():
    first_sha, first_id = point_identity("chunk", "embedding")
    second_sha, second_id = point_identity("chunk", "embedding")
    assert (first_sha, first_id) == (second_sha, second_id)
    assert len(first_sha) == 64
    assert str(uuid.UUID(first_id)) == first_id
    assert uuid.UUID(first_id).version == 5


def test_same_source_content_differs_by_tenant_and_document(tmp_path):
    root_a = tmp_path / "a"
    root_b = tmp_path / "b"
    path_a = write_policy(root_a, tenant="Tenant A", name="one.txt")
    path_b = write_policy(root_b, tenant="Tenant B", name="one.txt")
    loader = TxtDocumentLoader()
    doc_a = loader.load(path_a, source_root=root_a)
    doc_b = loader.load(path_b, source_root=root_b)
    assert doc_a.body_text == doc_b.body_text
    assert doc_a.document_id != doc_b.document_id
    assert doc_a.version_id != doc_b.version_id

    second_a = write_policy(root_a, tenant="Tenant A", name="two.txt")
    doc_second = loader.load(second_a, source_root=root_a)
    assert doc_a.document_id != doc_second.document_id


def test_official_mock_factory_is_deterministic_and_arabic_compatible():
    texts = ["سياسة القبول", "Mixed Arabic-English policy"]
    assert get_embeddings(texts) == get_embeddings(texts)


@pytest.mark.parametrize("dimensions", [1024, 16])
def test_embedding_settings_shared_by_documents_onboarding_and_qdrant(
    dimensions,
    monkeypatch,
    memory_client,
    memory_repository,
):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "mock")
    monkeypatch.setenv("EMBEDDING_MODEL", "bge-m3")
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", str(dimensions))
    get_settings.cache_clear()
    try:
        pipeline = build_ingestion_pipeline(
            qdrant_client=memory_client,
            repository=memory_repository,
        )
        onboarding = OnboardingEmbeddingService()
        texts = ["سياسة القبول", "وصف الرسوم"]
        official = get_embeddings(texts)

        assert pipeline.embedder.config.provider == "mock"
        assert pipeline.embedder.config.model == "bge-m3"
        assert onboarding.config_id == f"mock:bge-m3:{dimensions}:cosine"
        assert {len(vector) for vector in official} == {dimensions}
        assert pipeline.embedder.embed(texts) == official
        assert onboarding.embed_texts(texts) == [tuple(vector) for vector in official]

        pipeline.index.ensure_compatible_collection()
        vectors = memory_client.get_collection(pipeline.index.collection_name).config.params.vectors
        assert vectors.size == dimensions
        ensure_collection(memory_client, "central_settings")
        defaults = memory_client.get_collection("central_settings").config.params.vectors
        assert defaults.size == dimensions
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize("endpoint", ["http://embedding.example.test/", ""])
def test_ollama_settings_reach_the_same_official_factory(endpoint, monkeypatch):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setenv("EMBEDDING_MODEL", "bge-m3:configured")
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "1024")
    monkeypatch.setenv("EMBEDDING_BASE_URL", endpoint)
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama.example.test/")
    texts = ["سياسة القبول"]
    vectors = [[0.25] * 1024]
    calls = []

    def post(url, *, json, timeout):
        calls.append((url, json, timeout))
        return httpx.Response(200, json={"embeddings": vectors}, request=httpx.Request("POST", url))

    monkeypatch.setattr(qdrant.httpx, "post", post)
    get_settings.cache_clear()
    try:
        embedding_config = EmbeddingConfig.from_settings()
        assert embedding_config.provider == "ollama"
        assert embedding_config.model == "bge-m3:configured"
        assert embedding_config.dimensions == 1024
        assert get_embeddings(texts) == vectors
        assert OfficialEmbeddingService(embedding_config).embed(texts) == vectors

        onboarding = OnboardingEmbeddingService()
        assert onboarding.config_id == "ollama:bge-m3:configured:1024:cosine"
        assert onboarding.embed_texts(texts) == [tuple(vectors[0])]
        base_url = endpoint or "http://ollama.example.test/"
        assert calls == [(base_url + "api/embed", {
            "model": "bge-m3:configured", "input": texts,
        }, 60)] * 3
    finally:
        get_settings.cache_clear()


def test_embedding_service_batches_and_preserves_order():
    calls: list[list[str]] = []

    def fake(texts: list[str]) -> list[list[float]]:
        calls.append(texts)
        return [[float(int(text[-1]))] * 4 for text in texts]

    service = OfficialEmbeddingService(
        EmbeddingConfig("mock", "test", 4, batch_size=2, max_retries=0),
        fake,
    )
    vectors = service.embed(["t1", "t2", "t3", "t4", "t5"])
    assert [len(batch) for batch in calls] == [2, 2, 1]
    assert [vector[0] for vector in vectors] == [1.0, 2.0, 3.0, 4.0, 5.0]


def test_embedding_service_rejects_wrong_count_dimension_and_nan():
    config = EmbeddingConfig("mock", "test", 3, max_retries=0)
    with pytest.raises(EmbeddingError, match="عدداً غير مطابق"):
        OfficialEmbeddingService(config, lambda _texts: []).embed(["text"])
    with pytest.raises(VectorDimensionError):
        OfficialEmbeddingService(config, lambda _texts: [[1.0, 2.0]]).embed(["text"])
    with pytest.raises(EmbeddingError, match="غير منتهية"):
        OfficialEmbeddingService(
            config,
            lambda _texts: [[1.0, float("nan"), 2.0]],
        ).embed(["text"])


def test_embedding_errors_are_wrapped_without_document_content():
    secret = "confidential policy text"

    def fail(_texts: list[str]) -> list[list[float]]:
        raise RuntimeError(secret)

    service = OfficialEmbeddingService(
        EmbeddingConfig("mock", "test", 3, max_retries=1),
        fail,
    )
    with pytest.raises(EmbeddingError) as captured:
        service.embed([secret])
    assert secret not in str(captured.value)


def test_embedding_fingerprint_tracks_model_and_dimensions():
    base = EmbeddingConfig("mock", "bge-m3", 16)
    assert base.fingerprint == EmbeddingConfig("mock", "bge-m3", 16).fingerprint
    assert base.fingerprint != EmbeddingConfig("mock", "other", 16).fingerprint
    assert base.fingerprint != EmbeddingConfig("mock", "bge-m3", 32).fingerprint
