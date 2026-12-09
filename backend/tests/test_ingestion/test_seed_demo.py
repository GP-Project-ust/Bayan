"""بذر اللوائح الاصطناعية دون سحب أو تغيير وثائق المستأجرين الآخرين."""

from collections import Counter

import pytest

from app.services.ingestion.exceptions import InvalidDocumentPathError
from app.services.ingestion.seed_demo import DEMO_SOURCE_DIR, DEMO_TENANT, seed_demo_documents
from app.services.ingestion.tenant_scope import TenantScope
from tests.test_ingestion.conftest import make_pipeline, write_policy


def test_demo_seed_copies_all_five_and_reruns_without_duplicates(memory_client, memory_repository):
    pipeline = make_pipeline(memory_client, memory_repository)
    assert pipeline.sync_directory(DEMO_SOURCE_DIR).chunks == 65
    source_scopes = [
        TenantScope.trusted_all("جامعة العلوم والتكنولوجيا"),
        TenantScope.trusted_all("جامعة صنعاء"),
    ]
    original = [memory_repository.list_documents(scope) for scope in source_scopes]

    result = seed_demo_documents(pipeline)
    scope = TenantScope.trusted_all(DEMO_TENANT)
    documents = memory_repository.list_documents(scope)
    assert result.files == result.indexed_files == len(documents) == 5
    assert result.chunks == result.upserted_chunks == pipeline.index.count(scope) == 65
    assert {item.tenant_id for item in documents} == {DEMO_TENANT}
    assert Counter(item.security_level for item in documents) == {"عام": 4, "داخلي": 1}
    assert [memory_repository.list_documents(scope) for scope in source_scopes] == original
    assert [pipeline.index.count(scope) for scope in source_scopes] == [52, 13]

    rerun = seed_demo_documents(pipeline)
    assert rerun.skipped_files == 5 and rerun.upserted_chunks == 0
    assert memory_repository.list_documents(scope) == documents
    assert pipeline.index.count(scope) == 65


def test_demo_seed_requires_all_five_before_writing(tmp_path, memory_client, memory_repository):
    write_policy(tmp_path, name="01_admission_registration.txt")
    pipeline = make_pipeline(memory_client, memory_repository)

    with pytest.raises(InvalidDocumentPathError):
        seed_demo_documents(pipeline, source_dir=tmp_path)

    assert not memory_client.collection_exists(pipeline.index.collection_name)
    assert not memory_repository.list_documents(TenantScope.trusted_all(DEMO_TENANT))
