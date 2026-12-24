"""مستودع تهيئة النسخة المؤسسية الواحدة (PostgreSQL + نسخة ذاكرة للاختبارات)."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from typing import Any, Protocol

import psycopg


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


_DDL = """
CREATE TABLE IF NOT EXISTS bay_instance_setup (
    id                      INTEGER PRIMARY KEY CHECK (id = 1),
    tenant_id               TEXT NOT NULL,
    setup_completed         BOOLEAN NOT NULL DEFAULT FALSE,
    institution_name        TEXT NOT NULL DEFAULT '',
    institution_type        TEXT NOT NULL DEFAULT 'university',
    institution_logo_url    TEXT NOT NULL DEFAULT '',
    institution_description TEXT NOT NULL DEFAULT '',
    ai_configured           BOOLEAN NOT NULL DEFAULT FALSE,
    db_configured           BOOLEAN NOT NULL DEFAULT FALSE,
    db_host                 TEXT NOT NULL DEFAULT '',
    db_port                 INTEGER NOT NULL DEFAULT 5432,
    db_name                 TEXT NOT NULL DEFAULT '',
    db_user                 TEXT NOT NULL DEFAULT '',
    db_password_enc         TEXT NOT NULL DEFAULT '',
    db_sslmode              TEXT NOT NULL DEFAULT 'prefer',
    allowed_views           JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""


class SetupRepository(Protocol):
    def ensure_schema(self) -> None: ...
    def load(self) -> dict[str, Any] | None: ...
    def save(self, record: dict[str, Any]) -> dict[str, Any]: ...


class PostgresSetupRepository:
    """مخزن PostgreSQL لتهيئة النسخة الواحدة في جدول bay_instance_setup."""

    def __init__(self, database_url: str) -> None:
        self._database_url = database_url
        self._schema_ready = False

    def _connect(self):
        return psycopg.connect(self._database_url, connect_timeout=5)

    def ensure_schema(self) -> None:
        if self._schema_ready:
            return
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(_DDL)
            conn.commit()
        self._schema_ready = True

    def load(self) -> dict[str, Any] | None:
        self.ensure_schema()
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT tenant_id, setup_completed, institution_name, institution_type,
                       institution_logo_url, institution_description,
                       ai_configured, db_configured, db_host, db_port, db_name,
                       db_user, db_password_enc, db_sslmode, allowed_views, updated_at
                FROM bay_instance_setup WHERE id = 1
                """
            )
            row = cur.fetchone()
        if row is None:
            return None
        views = row[14] if isinstance(row[14], list) else []
        return {
            "tenant_id": row[0],
            "setup_completed": bool(row[1]),
            "institution_name": row[2] or "",
            "institution_type": row[3] or "university",
            "institution_logo_url": row[4] or "",
            "institution_description": row[5] or "",
            "ai_configured": bool(row[6]),
            "db_configured": bool(row[7]),
            "db_host": row[8] or "",
            "db_port": int(row[9] or 5432),
            "db_name": row[10] or "",
            "db_user": row[11] or "",
            "db_password_enc": row[12] or "",
            "db_sslmode": row[13] or "prefer",
            "allowed_views": [str(v) for v in views],
            "updated_at": row[15],
        }

    def save(self, record: dict[str, Any]) -> dict[str, Any]:
        self.ensure_schema()
        now = _utcnow()
        views_json = json.dumps(list(record.get("allowed_views") or []), ensure_ascii=False)
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                ("bayan:instance_setup",),
            )
            cur.execute(
                """
                INSERT INTO bay_instance_setup (
                    id, tenant_id, setup_completed, institution_name, institution_type,
                    institution_logo_url, institution_description,
                    ai_configured, db_configured, db_host, db_port, db_name,
                    db_user, db_password_enc, db_sslmode, allowed_views, updated_at
                ) VALUES (
                    1, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s
                )
                ON CONFLICT (id) DO UPDATE SET
                    tenant_id = EXCLUDED.tenant_id,
                    setup_completed = EXCLUDED.setup_completed,
                    institution_name = EXCLUDED.institution_name,
                    institution_type = EXCLUDED.institution_type,
                    institution_logo_url = EXCLUDED.institution_logo_url,
                    institution_description = EXCLUDED.institution_description,
                    ai_configured = EXCLUDED.ai_configured,
                    db_configured = EXCLUDED.db_configured,
                    db_host = EXCLUDED.db_host,
                    db_port = EXCLUDED.db_port,
                    db_name = EXCLUDED.db_name,
                    db_user = EXCLUDED.db_user,
                    db_password_enc = EXCLUDED.db_password_enc,
                    db_sslmode = EXCLUDED.db_sslmode,
                    allowed_views = EXCLUDED.allowed_views,
                    updated_at = EXCLUDED.updated_at
                """,
                (
                    record["tenant_id"],
                    bool(record.get("setup_completed", False)),
                    record.get("institution_name", ""),
                    record.get("institution_type", "university"),
                    record.get("institution_logo_url", ""),
                    record.get("institution_description", ""),
                    bool(record.get("ai_configured", False)),
                    bool(record.get("db_configured", False)),
                    record.get("db_host", ""),
                    int(record.get("db_port", 5432)),
                    record.get("db_name", ""),
                    record.get("db_user", ""),
                    record.get("db_password_enc", ""),
                    record.get("db_sslmode", "prefer"),
                    views_json,
                    now,
                ),
            )
            conn.commit()
        return {**record, "updated_at": now}


class InMemorySetupRepository:
    """مخزن ذاكرة خفيف للاختبارات دون الحاجة لقاعدة بيانات."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._record: dict[str, Any] | None = None

    def ensure_schema(self) -> None:
        return None

    def load(self) -> dict[str, Any] | None:
        with self._lock:
            return dict(self._record) if self._record is not None else None

    def save(self, record: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._record = {**record, "updated_at": _utcnow()}
            return dict(self._record)
