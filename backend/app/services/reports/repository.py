"""مستودع تخزين التقارير الرسمية المعزول — جدول ``bay_reports`` ومضاعف الذاكرة.

النمط متوافق مع ``chat_history/repository.py``:
  - ``PostgresReportRepository`` للتخزين الدائم في قاعدة المنصة (PostgreSQL + BYTEA).
  - ``InMemoryReportRepository`` للاختبارات المعزولة فقط (لا يُعد مخزناً إنتاجياً).
  - عزل صارم بنطاق ``(tenant_id, report_id)`` وفحص انتهاء الصلاحية ``expires_at`` في كل قراءة.
  - فصل البيانات الوصفية (``StoredReportMetadata``) عن محتوى الملف الثنائي (``bytes``).
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Protocol
from urllib.parse import urlparse

DOCX_MIME_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)

# حدود مبدئية قابلة للضبط — تُراجع مع قائد الفريق قبل الاعتماد النهائي للإنتاج
DEFAULT_MAX_REPORT_BYTES = 10 * 1024 * 1024  # 10 MiB
DEFAULT_REPORT_TTL_SECONDS = 24 * 60 * 60  # 24 ساعة

_CREATE_SQL = """
CREATE TABLE IF NOT EXISTS bay_reports (
    report_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    owner_user_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    filename TEXT NOT NULL,
    format TEXT NOT NULL DEFAULT 'docx',
    content_type TEXT NOT NULL,
    content_size INTEGER NOT NULL,
    content BYTEA NOT NULL,
    access_scope JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_bay_reports_tenant_owner
    ON bay_reports (tenant_id, owner_user_id, expires_at);
CREATE INDEX IF NOT EXISTS ix_bay_reports_expires
    ON bay_reports (expires_at);
"""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@dataclass(frozen=True)
class StoredReportMetadata:
    """البيانات الوصفية الداخلية للتقرير المحفوظ (منفصلة عن العقد الخارجي ReportArtifact)."""

    report_id: str
    tenant_id: str
    owner_user_id: str
    conversation_id: str
    title: str
    filename: str
    format: str
    content_type: str
    content_size: int
    created_at: datetime
    expires_at: datetime
    access_scope: tuple[str, ...] | None = None


@dataclass(frozen=True)
class StoredReport:
    """سجل تقرير كامل يضم البيانات الوصفية ومحتوى DOCX الثنائي."""

    metadata: StoredReportMetadata
    content: bytes


class ReportRepository(Protocol):
    """عقد مستودع التقارير — Postgres في الإنتاج وذاكرة للاختبارات فقط."""

    def ensure_schema(self) -> None: ...

    def save_report(
        self,
        *,
        metadata: StoredReportMetadata,
        content: bytes,
    ) -> StoredReportMetadata: ...

    def get_report(
        self,
        *,
        tenant_id: str,
        report_id: str,
        now: datetime | None = None,
    ) -> Optional[StoredReport]: ...

    def purge_expired(self, *, now: datetime | None = None) -> int: ...


class PostgresReportRepository:
    """مستودع PostgreSQL الرسمي للتقارير الرسمية بصيغة BYTEA."""

    def __init__(
        self,
        *,
        database_url: str,
        connect_fn: Optional[Callable[..., Any]] = None,
    ):
        if not str(database_url or "").strip():
            raise ValueError("database_url مطلوب لمستودع التقارير الرسمي.")
        parsed = urlparse(database_url)
        if parsed.scheme.split("+")[0] not in {"postgres", "postgresql"}:
            raise ValueError("مستودع التقارير يتطلب رابط PostgreSQL صالحاً في DATABASE_URL.")
        self._database_url = database_url
        self._connect_fn = connect_fn
        self._schema_ready = False
        self._lock = threading.RLock()

    def _connect(self):
        if self._connect_fn is not None:
            return self._connect_fn(self._database_url)
        import psycopg

        return psycopg.connect(self._database_url, connect_timeout=5)

    def ensure_schema(self) -> None:
        with self._lock:
            if self._schema_ready:
                return
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(_CREATE_SQL)
                conn.commit()
            self._schema_ready = True

    def save_report(
        self,
        *,
        metadata: StoredReportMetadata,
        content: bytes,
    ) -> StoredReportMetadata:
        self.ensure_schema()
        scope_json = (
            json.dumps(list(metadata.access_scope), ensure_ascii=False)
            if metadata.access_scope is not None
            else None
        )
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO bay_reports (
                        report_id, tenant_id, owner_user_id, conversation_id,
                        title, filename, format, content_type, content_size,
                        content, access_scope, created_at, expires_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)
                    """,
                    (
                        metadata.report_id,
                        metadata.tenant_id,
                        metadata.owner_user_id,
                        metadata.conversation_id,
                        metadata.title,
                        metadata.filename,
                        metadata.format,
                        metadata.content_type,
                        metadata.content_size,
                        bytes(content),
                        scope_json,
                        _as_utc(metadata.created_at),
                        _as_utc(metadata.expires_at),
                    ),
                )
            conn.commit()
        return metadata

    def get_report(
        self,
        *,
        tenant_id: str,
        report_id: str,
        now: datetime | None = None,
    ) -> Optional[StoredReport]:
        self.ensure_schema()
        current = _as_utc(now or _utcnow())
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT report_id, tenant_id, owner_user_id, conversation_id,
                           title, filename, format, content_type, content_size,
                           access_scope, created_at, expires_at, content
                    FROM bay_reports
                    WHERE report_id = %s AND tenant_id = %s AND expires_at > %s
                    """,
                    (report_id, tenant_id, current),
                )
                row = cur.fetchone()
        if row is None:
            return None

        raw_scope = row[9]
        access_scope: tuple[str, ...] | None = None
        if raw_scope is not None:
            if isinstance(raw_scope, str):
                raw_scope = json.loads(raw_scope)
            access_scope = tuple(str(v) for v in raw_scope)

        meta = StoredReportMetadata(
            report_id=str(row[0]),
            tenant_id=str(row[1]),
            owner_user_id=str(row[2]),
            conversation_id=str(row[3] or ""),
            title=str(row[4]),
            filename=str(row[5]),
            format=str(row[6]),
            content_type=str(row[7]),
            content_size=int(row[8]),
            access_scope=access_scope,
            created_at=_as_utc(row[10]),
            expires_at=_as_utc(row[11]),
        )
        return StoredReport(metadata=meta, content=bytes(row[12]))

    def purge_expired(self, *, now: datetime | None = None) -> int:
        self.ensure_schema()
        current = _as_utc(now or _utcnow())
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM bay_reports WHERE expires_at <= %s", (current,))
                deleted = int(cur.rowcount or 0)
            conn.commit()
        return deleted


class InMemoryReportRepository:
    """مستودع ذاكرة للاختبارات المعزولة فقط — يطابق عقد PostgreSQL وسلوكه.

    تنبيه معماري: غير مخصص للإنتاج متعدد العمليات (Vercel).
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._records: dict[tuple[str, str], StoredReport] = {}
        self._seen_report_ids: set[str] = set()

    def ensure_schema(self) -> None:
        return None

    def save_report(
        self,
        *,
        metadata: StoredReportMetadata,
        content: bytes,
    ) -> StoredReportMetadata:
        with self._lock:
            key = (metadata.tenant_id, metadata.report_id)
            if metadata.report_id in self._seen_report_ids or key in self._records:
                raise ValueError(f"تعارض في معرّف التقرير: {metadata.report_id}")
            stored = StoredReport(metadata=metadata, content=bytes(content))
            self._records[key] = stored
            self._seen_report_ids.add(metadata.report_id)
        return metadata

    def get_report(
        self,
        *,
        tenant_id: str,
        report_id: str,
        now: datetime | None = None,
    ) -> Optional[StoredReport]:
        current = _as_utc(now or _utcnow())
        with self._lock:
            record = self._records.get((tenant_id, report_id))
            if record is None:
                return None
            if _as_utc(record.metadata.expires_at) <= current:
                return None
            return StoredReport(metadata=record.metadata, content=bytes(record.content))

    def purge_expired(self, *, now: datetime | None = None) -> int:
        current = _as_utc(now or _utcnow())
        with self._lock:
            expired_keys = [
                k
                for k, v in self._records.items()
                if _as_utc(v.metadata.expires_at) <= current
            ]
            for k in expired_keys:
                del self._records[k]
                self._seen_report_ids.discard(k[1])
            return len(expired_keys)
