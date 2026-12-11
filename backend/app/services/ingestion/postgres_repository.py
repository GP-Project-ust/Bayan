"""مخزن حالة الفهرسة في PostgreSQL: المرجع ومتجهات المستندات في القاعدة نفسها."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

from app.core.config import get_settings
from app.services.ingestion.exceptions import RepositoryError
from app.services.ingestion.models import DocumentState, DocumentSummary, StoredChunk
from app.services.ingestion.tenant_scope import TenantScope

if TYPE_CHECKING:
    import psycopg
    from psycopg.rows import DictRow

_SCHEMA = """
CREATE SCHEMA IF NOT EXISTS bayan_ingestion;

CREATE TABLE IF NOT EXISTS bayan_ingestion.documents (
    document_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    title TEXT NOT NULL,
    document_type TEXT NOT NULL,
    security_level TEXT NOT NULL,
    status TEXT NOT NULL,
    source_path TEXT NOT NULL,
    source_directory TEXT NOT NULL,
    source_reference TEXT NOT NULL,
    current_version_id TEXT,
    current_indexing_key TEXT,
    UNIQUE (tenant_id, document_id),
    UNIQUE (tenant_id, source_path)
);
CREATE INDEX IF NOT EXISTS idx_ingestion_source_scope
    ON bayan_ingestion.documents (source_directory, tenant_id, status);

CREATE TABLE IF NOT EXISTS bayan_ingestion.document_versions (
    version_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    version_no TEXT NOT NULL,
    file_hash TEXT NOT NULL,
    indexed_at TEXT NOT NULL,
    chunking_fingerprint TEXT NOT NULL,
    embedding_fingerprint TEXT NOT NULL,
    indexing_key TEXT NOT NULL,
    status TEXT NOT NULL,
    FOREIGN KEY (tenant_id, document_id)
        REFERENCES bayan_ingestion.documents (tenant_id, document_id)
);
CREATE INDEX IF NOT EXISTS idx_ingestion_versions_document
    ON bayan_ingestion.document_versions (tenant_id, document_id);

CREATE TABLE IF NOT EXISTS bayan_ingestion.document_chunks (
    chunk_id TEXT PRIMARY KEY,
    version_id TEXT NOT NULL REFERENCES bayan_ingestion.document_versions (version_id),
    chunk_no INTEGER NOT NULL,
    content TEXT NOT NULL,
    normalized_content TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    embedding_text_hash TEXT NOT NULL,
    section TEXT NOT NULL,
    article_id TEXT,
    start_offset INTEGER NOT NULL,
    end_offset INTEGER NOT NULL,
    source_reference TEXT NOT NULL,
    page_number INTEGER,
    point_id TEXT NOT NULL,
    point_identity_sha256 TEXT NOT NULL,
    UNIQUE (version_id, chunk_no)
);
"""

_CURRENT_JOIN = """
    FROM bayan_ingestion.documents d
    JOIN bayan_ingestion.document_versions v
     ON v.version_id = d.current_version_id
     AND v.tenant_id = d.tenant_id AND v.document_id = d.document_id
     AND v.indexing_key = d.current_indexing_key
"""
_CURRENT_STATE = """
    SELECT d.document_id, d.tenant_id, d.title, d.document_type, d.security_level,
           d.status, d.source_path, d.source_directory, d.source_reference,
           v.version_id, v.version_no, v.file_hash, v.chunking_fingerprint,
           v.embedding_fingerprint, v.indexing_key, v.indexed_at
""" + _CURRENT_JOIN


class PostgresIngestionRepository:
    """تنفيذ IngestionRepository من DATABASE_URL، دون DDL تلقائي أو تغيير الافتراضي.

    يستدعي المُشغّل ``initialize_schema()`` صراحةً على قاعدة المنصة المخصصة قبل
    حقن المستودع. عمليات كل مستند ذرية داخل PostgreSQL؛
    نقاط المتجهات عبر فهرس pgvector في اتصال مستقل.
    """

    def __init__(self, dsn: str | None = None) -> None:
        """‎``dsn`` يضبط صراحةً (اختبارات) أو يُشتق من DATABASE_URL للمنصة."""
        source = dsn or get_settings().database_url
        scheme, _, rest = source.partition("://")
        if not rest or scheme not in {"postgres", "postgresql", "postgresql+psycopg"}:
            raise RepositoryError("يتطلب مستودع الفهرسة رابط PostgreSQL للمنصة")
        self._dsn = f"postgresql://{rest}"

    @contextmanager
    def _connect(self, *, read_only: bool = False) -> Iterator[psycopg.Connection[DictRow]]:
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:
            raise RepositoryError("برنامج اتصال PostgreSQL غير متاح") from exc

        try:
            with psycopg.connect(self._dsn, connect_timeout=5, row_factory=dict_row) as connection:
                if read_only:
                    connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                yield connection
        except psycopg.Error as exc:
            raise RepositoryError("تعذرت عملية مخزن فهرسة المستندات في PostgreSQL") from exc

    def initialize_schema(self) -> None:
        """تهيئة صريحة لجداول هذه الحزمة فقط، بحساب يملك إذن CREATE في قاعدة المنصة."""
        with self._connect() as connection:
            # يمنع سباق CREATE IF NOT EXISTS بين مهيئين متزامنين في القاعدة نفسها.
            connection.execute("SELECT pg_advisory_xact_lock(83539249)")
            connection.execute(_SCHEMA)

    def get(self, tenant_id: str, document_id: str) -> DocumentState | None:
        with self._connect(read_only=True) as connection:
            row = connection.execute(
                _CURRENT_STATE + " WHERE d.tenant_id = %s AND d.document_id = %s",
                (tenant_id, document_id),
            ).fetchone()
            return self._read_state(connection, row) if row is not None else None

    def list_documents(self, scope: TenantScope) -> list[DocumentSummary]:
        with self._connect(read_only=True) as connection:
            rows = connection.execute(
                """
                SELECT d.document_id, d.tenant_id, d.title, d.document_type,
                       d.security_level, d.status, v.version_no,
                       CASE WHEN d.status = 'indexed' THEN v.indexed_at END AS indexed_at,
                       (SELECT COUNT(*) FROM bayan_ingestion.document_chunks c
                        WHERE c.version_id = v.version_id) AS chunk_count
                """ + _CURRENT_JOIN + """
                WHERE d.tenant_id = %s AND d.security_level = ANY(%s) AND d.status <> 'withdrawn'
                ORDER BY d.title COLLATE "C", d.document_id
                """,
                (scope.tenant_id, sorted(scope.allowed_security_levels)),
            ).fetchall()
            return [DocumentSummary(**row) for row in rows]

    def list_by_source_directory(
        self, source_directory: str, tenant_ids: frozenset[str]
    ) -> list[DocumentState]:
        if not tenant_ids:
            return []
        with self._connect(read_only=True) as connection:
            rows = connection.execute(
                _CURRENT_STATE + """
                WHERE d.source_directory = %s AND d.tenant_id = ANY(%s) AND d.status <> 'withdrawn'
                ORDER BY d.tenant_id COLLATE "C", d.source_reference COLLATE "C"
                """,
                (source_directory, sorted(tenant_ids)),
            ).fetchall()
            return [self._read_state(connection, row) for row in rows]

    def save_indexed(self, state: DocumentState) -> None:
        with self._connect() as connection:
            # الـ upsert يقفل صف المستند أولاً؛ قراءة الإصدار السابق جزء من الحجز نفسه.
            previous = connection.execute(
                """
                INSERT INTO bayan_ingestion.documents AS d (
                    document_id, tenant_id, title, document_type, security_level, status,
                    source_path, source_directory, source_reference
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (document_id) DO UPDATE SET
                    title = EXCLUDED.title, document_type = EXCLUDED.document_type,
                    security_level = EXCLUDED.security_level, status = EXCLUDED.status,
                    source_path = EXCLUDED.source_path,
                    source_directory = EXCLUDED.source_directory,
                    source_reference = EXCLUDED.source_reference
                WHERE d.tenant_id = EXCLUDED.tenant_id
                RETURNING current_version_id
                """,
                (
                    state.document_id, state.tenant_id, state.title, state.document_type,
                    state.security_level, state.status, state.source_path,
                    state.source_directory, state.source_reference,
                ),
            ).fetchone()
            if previous is None:
                raise RepositoryError("تعارض هوية المستند مع نطاق المؤسسة")
            previous_version = previous["current_version_id"]
            if previous_version and previous_version != state.version_id:
                self._update_version_status(
                    connection, state.tenant_id, state.document_id, previous_version, "superseded"
                )

            version = connection.execute(
                """
                INSERT INTO bayan_ingestion.document_versions AS v (
                    version_id, tenant_id, document_id, version_no, file_hash, indexed_at,
                    chunking_fingerprint, embedding_fingerprint, indexing_key, status
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (version_id) DO UPDATE SET
                    version_no = EXCLUDED.version_no, file_hash = EXCLUDED.file_hash,
                    indexed_at = EXCLUDED.indexed_at, status = EXCLUDED.status,
                    chunking_fingerprint = EXCLUDED.chunking_fingerprint,
                    embedding_fingerprint = EXCLUDED.embedding_fingerprint,
                    indexing_key = EXCLUDED.indexing_key
                WHERE v.tenant_id = EXCLUDED.tenant_id AND v.document_id = EXCLUDED.document_id
                """,
                (
                    state.version_id, state.tenant_id, state.document_id, state.version_no,
                    state.file_hash, state.indexed_at, state.chunking_fingerprint,
                    state.embedding_fingerprint, state.indexing_key, state.status,
                ),
            )
            if version.rowcount != 1:
                raise RepositoryError("تعارض هوية الإصدار مع مستنده أو نطاق المؤسسة")
            self._replace_chunks(connection, state)
            connection.execute(
                """
                UPDATE bayan_ingestion.documents
                SET current_version_id = %s, current_indexing_key = %s
                WHERE tenant_id = %s AND document_id = %s
                """,
                (state.version_id, state.indexing_key, state.tenant_id, state.document_id),
            )

    def mark_indexed(self, tenant_id: str, document_id: str, indexing_key: str) -> None:
        with self._connect() as connection:
            row = connection.execute(
                """
                UPDATE bayan_ingestion.documents SET status = 'indexed'
                WHERE tenant_id = %s AND document_id = %s AND status = 'indexing'
                  AND current_indexing_key = %s AND current_version_id IS NOT NULL
                RETURNING current_version_id
                """,
                (tenant_id, document_id, indexing_key),
            ).fetchone()
            if row is None:
                raise RepositoryError("تغير جيل المستند قبل تأكيد الفهرسة")
            self._update_version_status(
                connection, tenant_id, document_id, row["current_version_id"], "indexed"
            )

    def mark_withdrawn(self, tenant_id: str, document_id: str) -> None:
        with self._connect() as connection:
            row = connection.execute(
                """
                UPDATE bayan_ingestion.documents SET status = 'withdrawn'
                WHERE tenant_id = %s AND document_id = %s RETURNING current_version_id
                """,
                (tenant_id, document_id),
            ).fetchone()
            if row is not None and row["current_version_id"]:
                self._update_version_status(
                    connection, tenant_id, document_id, row["current_version_id"], "withdrawn"
                )

    @staticmethod
    def _read_state(connection: psycopg.Connection[DictRow], row: DictRow) -> DocumentState:
        # الإصدار معروف الملكية من وصلة الحالة أعلاه، والقراءات على اللقطة نفسها.
        chunks = connection.execute(
            """
            SELECT chunk_id, chunk_no, content, normalized_content, content_hash,
                   embedding_text_hash, section, article_id, start_offset, end_offset,
                   source_reference, page_number, point_id, point_identity_sha256
            FROM bayan_ingestion.document_chunks WHERE version_id = %s ORDER BY chunk_no
            """,
            (row["version_id"],),
        ).fetchall()
        return DocumentState(**row, chunks=tuple(StoredChunk(**chunk) for chunk in chunks))

    @staticmethod
    def _replace_chunks(connection: psycopg.Connection[DictRow], state: DocumentState) -> None:
        connection.execute(
            "DELETE FROM bayan_ingestion.document_chunks WHERE version_id = %s", (state.version_id,)
        )
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO bayan_ingestion.document_chunks (
                    chunk_id, version_id, chunk_no, content, normalized_content, content_hash,
                    embedding_text_hash, section, article_id, start_offset, end_offset,
                    source_reference, page_number, point_id, point_identity_sha256
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (
                        c.chunk_id, state.version_id, c.chunk_no, c.content, c.normalized_content,
                        c.content_hash, c.embedding_text_hash, c.section, c.article_id,
                        c.start_offset, c.end_offset, c.source_reference, c.page_number,
                        c.point_id, c.point_identity_sha256,
                    )
                    for c in state.chunks
                ],
            )

    @staticmethod
    def _update_version_status(
        connection: psycopg.Connection[DictRow],
        tenant_id: str,
        document_id: str,
        version_id: str,
        status: str,
    ) -> None:
        result = connection.execute(
            """
            UPDATE bayan_ingestion.document_versions SET status = %s
            WHERE tenant_id = %s AND document_id = %s AND version_id = %s
            """,
            (status, tenant_id, document_id, version_id),
        )
        if result.rowcount != 1:
            raise RepositoryError("الحالة المرجعية لإصدار المستند غير مكتملة")
