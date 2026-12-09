"""بذر اللوائح الخمس الاصطناعية فقط للمستأجر university-demo دون تغيير مصادرها."""

import argparse
import json
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from app.services.ingestion.exceptions import IngestionError
from app.services.ingestion.identity import document_identity, version_identity
from app.services.ingestion.models import IngestionStats
from app.services.ingestion.pipeline import DocumentIngestionPipeline
from app.services.ingestion.repository import SQLiteIngestionRepository
from app.services.ingestion.runtime import DEFAULT_STATE_DB, build_persistent_pipeline

DEMO_TENANT = "university-demo"
DEMO_SOURCE_DIR = Path(__file__).resolve().parents[4] / "database" / "documents_demo"
_DEMO_REFERENCE_ROOT = Path("database/documents_demo")
_DEMO_FILES = (
    "01_admission_registration.txt",
    "02_fees.txt",
    "03_exams_grades.txt",
    "04_student_affairs.txt",
    "05_graduate_studies.txt",
)


def seed_demo_documents(
    pipeline: DocumentIngestionPipeline,
    *,
    source_dir: Path = DEMO_SOURCE_DIR,
) -> IngestionStats:
    """تحقق من اللوائح كلها أولاً، ثم افهرس نسخاً بصلاحياتها الأصلية في المالك التجريبي."""

    documents = []
    for name in _DEMO_FILES:
        source = pipeline.loader.load(name, source_root=source_dir)
        # النطاق المنطقي مستقل عن مزامنة /dev/indexer التي تحترم رؤوس الملفات الأصلية.
        path = _DEMO_REFERENCE_ROOT / name
        reference = path.as_posix()
        doc_id = document_identity(DEMO_TENANT, reference)
        documents.append(
            replace(
                source,
                path=path,
                source_root=_DEMO_REFERENCE_ROOT,
                source_reference=reference,
                document_id=doc_id,
                version_id=version_identity(doc_id, source.metadata.version_no, source.file_hash),
                metadata=replace(source.metadata, tenant_id=DEMO_TENANT),
            )
        )

    pipeline.index.ensure_compatible_collection()
    totals = IngestionStats()
    for document in documents:
        totals.merge(pipeline.ingest_document(document))
    return totals


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-db", type=Path, default=DEFAULT_STATE_DB)
    args = parser.parse_args(argv)
    try:
        repository = SQLiteIngestionRepository(args.state_db)
        totals = seed_demo_documents(build_persistent_pipeline(repository))
    except IngestionError as exc:
        parser.exit(1, f"تعذرت فهرسة لوائح {DEMO_TENANT}: {exc}\n")
    print(json.dumps({"tenant_id": DEMO_TENANT, **totals.as_dict()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
