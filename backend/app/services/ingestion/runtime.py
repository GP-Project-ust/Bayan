"""ربط مساري البذر وإدارة المستندات بمخزن الحالة ومصانع المشروع."""

from pathlib import Path

from app.core.qdrant import get_qdrant_client
from app.services.ingestion.exceptions import QdrantOperationError
from app.services.ingestion.pipeline import DocumentIngestionPipeline, build_ingestion_pipeline
from app.services.ingestion.repository import IngestionRepository

# نفس مخزن الحالة المحلي الذي يستخدمه /dev/indexer.
DEFAULT_STATE_DB = Path(__file__).resolve().parents[3] / ".ingestion" / "document_state.sqlite3"


def build_persistent_pipeline(repository: IngestionRepository) -> DocumentIngestionPipeline:
    try:
        client = get_qdrant_client()
    except Exception as exc:  # حد إنشاء عميل الخدمة الخارجية
        raise QdrantOperationError("تعذر الاتصال بخدمة Qdrant") from exc
    return build_ingestion_pipeline(qdrant_client=client, repository=repository)
