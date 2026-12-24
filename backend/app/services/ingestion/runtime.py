"""ربط مساري البذر وإدارة المستندات بمخزن الحالة ومصانع المشروع.

كل شيء في PostgreSQL (ADR-008): الحالة المرجعية ومتجهات المستندات في
القاعدة نفسها (DATABASE_URL) — لا مخزن متجهات خارجي بعد اليوم.
"""

from pathlib import Path

from app.core.config import get_settings
from app.services.ai_settings.runtime import current_ai_config
from app.services.ingestion.pgvector_index import PgVectorDocumentIndex
from app.services.ingestion.pipeline import DocumentIngestionPipeline, build_ingestion_pipeline
from app.services.ingestion.repository import (
    IngestionRepository,
    SQLiteIngestionRepository,
)

# مخزن الحالة الاحتياطي المحلي — يُستخدم فقط حين لا تكون قاعدة المنصة
# PostgreSQL (بيئات تجارب معزولة)، أما الإعداد الرسمي فقاعدة المنصة.
DEFAULT_STATE_DB = Path(__file__).resolve().parents[3] / ".ingestion" / "document_state.sqlite3"

# كاش مخازن الحالة المنشأة (مفتاحه DSN) — انظر default_state_repository
_REPOSITORY_CACHE: dict[str, IngestionRepository] = {}


def normalize_postgres_dsn(database_url: str) -> str:
    """تحويل رابط SQLAlchemy النمطي إلى DSN يقبله psycopg مباشرة."""
    scheme, _, rest = database_url.partition("://")
    if not rest or scheme not in {"postgres", "postgresql", "postgresql+psycopg"}:
        raise ValueError("يتطلب مخزن المستندات رابط PostgreSQL لقاعدة المنصة")
    return f"postgresql://{rest}"


def is_postgres_platform() -> bool:
    scheme = get_settings().database_url.partition("://")[0]
    return scheme in {"postgres", "postgresql", "postgresql+psycopg"}


def get_document_index(*, dimensions: int | None = None) -> PgVectorDocumentIndex:
    """فهرس المستندات الموحّد من إعدادات المنصة (أبعاد التضمين الرسمية افتراضاً)."""
    from app.services.ingestion.exceptions import VectorStoreError

    try:
        dsn = normalize_postgres_dsn(get_settings().database_url)
    except ValueError as exc:
        raise VectorStoreError(
            "فهرسة المستندات تتطلب قاعدة PostgreSQL (DATABASE_URL) — راجع make infra"
        ) from exc
    active_cfg = current_ai_config()
    effective_dims = (
        dimensions
        or (active_cfg.embedding_dimensions if active_cfg else get_settings().embedding_dimensions)
    )
    return PgVectorDocumentIndex(dsn, dimensions=effective_dims)


def default_state_repository() -> IngestionRepository:
    """مخزن الحالة الافتراضي: PostgreSQL للمنصة، وSQLite للبيئات المعزولة.

    نسخة واحدة مشتركة لكل عملية مع تهيئة المخطط مرة واحدة (idempotent) —
    الاختبارات تعيد الضبط عبر ``reset_runtime_caches`` بعد تغيير DATABASE_URL.
    """
    if is_postgres_platform():
        from app.services.ingestion.postgres_repository import PostgresIngestionRepository

        dsn = normalize_postgres_dsn(get_settings().database_url)
        cached = _REPOSITORY_CACHE.get(dsn)
        if cached is not None:
            return cached
        repository = PostgresIngestionRepository()
        repository.initialize_schema()
        _REPOSITORY_CACHE[dsn] = repository
        return repository
    return SQLiteIngestionRepository(DEFAULT_STATE_DB)


def reset_runtime_caches() -> None:
    """إفراغ كاشات الربط (اختبارات تُغيّر DATABASE_URL أثناء التشغيل)."""
    _REPOSITORY_CACHE.clear()


def build_persistent_pipeline(
    repository: IngestionRepository | None = None,
    *,
    dimensions: int | None = None,
) -> DocumentIngestionPipeline:
    """خط الفهرسة الرسمي فوق مخزن المنصة وفهرس pgvector الموحّد."""
    return build_ingestion_pipeline(
        index=get_document_index(dimensions=dimensions),
        repository=repository or default_state_repository(),
    )
