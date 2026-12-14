"""مخزن توجيهات الوكلاء في قاعدة المنصة — جدول bayan_agent_instructions.

تصميم مفتاح/قيمة بصف واحد لكل وكيل مع تاريخ ومُحدِّث آخر عملية — نفس نمط
مخزن إعدادات الذكاء (ADR-008) لتبقى تجربة الصيانة واحدة.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS bayan_agent_instructions (
    agent_key TEXT PRIMARY KEY,
    instructions TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT NOT NULL
);
"""


class AgentInstructionsRepository:
    """قراءة/كتابة توجيهات الوكلاء في PostgreSQL عبر DSN من إعدادات المنصة."""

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

    def load_all(self) -> dict[str, dict[str, str]]:
        """قراءة كل التوجيهات المحفوظة: agent_key → {instructions, updated_at, updated_by}."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT agent_key, instructions, updated_at, updated_by"
                " FROM bayan_agent_instructions"
            ).fetchall()
        return {
            row["agent_key"]: {
                "instructions": row["instructions"],
                "updated_at": row["updated_at"],
                "updated_by": row["updated_by"],
            }
            for row in rows
        }

    def save(
        self,
        agent_key: str,
        instructions: str,
        *,
        updated_by: str,
        updated_at: str,
    ) -> None:
        """upsert ذري لتوجيهات وكيل واحد."""
        with self._connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO bayan_agent_instructions
                        (agent_key, instructions, updated_at, updated_by)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (agent_key) DO UPDATE SET
                        instructions = EXCLUDED.instructions,
                        updated_at = EXCLUDED.updated_at,
                        updated_by = EXCLUDED.updated_by
                    """,
                    (agent_key, instructions, updated_at, updated_by),
                )

    def delete(self, agent_key: str) -> bool:
        """حذف توجيهات وكيل (إعادة للافتراضي) — يعيد True إن حُذف صف."""
        with self._connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM bayan_agent_instructions WHERE agent_key = %s",
                    (agent_key,),
                )
                return cursor.rowcount > 0
