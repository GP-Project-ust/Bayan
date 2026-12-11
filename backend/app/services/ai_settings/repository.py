"""مخزن إعدادات الذكاء في قاعدة المنصة — جدول bayan_ai_settings.

تصميم مفتاح/قيمة بصف واحد لكل حقل مع تاريخ ومُحدِّث آخر عملية؛
القيم نصية تُطبَّع في طبقة الخدمة (لا تُخزَّن أنواع بيانات معقدة).
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS bayan_ai_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT NOT NULL
);
"""


class AISettingsRepository:
    """قراءة/كتابة إعدادات الذكاء في PostgreSQL عبر DSN من إعدادات المنصة."""

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._ddl_lock = threading.Lock()
        self._schema_ready = False

    @contextmanager
    def _connect(self) -> Iterator[Any]:
        import psycopg
        from psycopg.rows import dict_row

        connection = psycopg.connect(self._dsn, connect_timeout=5, row_factory=dict_row)
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def ensure_schema(self) -> None:
        if self._schema_ready:
            return
        with self._ddl_lock, self._connect() as connection:
            connection.execute(_SCHEMA)
        self._schema_ready = True

    def load(self) -> dict[str, str]:
        """قراءة كل الإعدادات المحفوظة (بلا قيم افتراضية)."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT key, value FROM bayan_ai_settings"
            ).fetchall()
        return {row["key"]: row["value"] for row in rows}

    def load_meta(self) -> dict[str, str]:
        """قراءة (آخر تحديث + مُحدِّثه) من أحدث صف محفوظ."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT updated_at, updated_by FROM bayan_ai_settings"
                " ORDER BY updated_at DESC LIMIT 1"
            ).fetchall()
        if not rows:
            return {}
        return {"updated_at": rows[0]["updated_at"], "updated_by": rows[0]["updated_by"]}

    def save(self, values: dict[str, str], *, updated_by: str, updated_at: str) -> None:
        """كتابة الحقول المحدّثة فقط — upsert ذري في معاملة واحدة."""
        if not values:
            return
        with self._connect() as connection:
            with connection.cursor() as cursor:
                cursor.executemany(
                    """
                    INSERT INTO bayan_ai_settings (key, value, updated_at, updated_by)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (key) DO UPDATE SET
                        value = EXCLUDED.value,
                        updated_at = EXCLUDED.updated_at,
                        updated_by = EXCLUDED.updated_by
                    """,
                    [(key, value, updated_at, updated_by) for key, value in values.items()],
                )
