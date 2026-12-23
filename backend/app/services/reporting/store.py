"""Bounded local SQLite artifact cache, shared by workers; no application DB migrations.

Files expire after one hour. The container's temporary filesystem is intentionally
ephemeral: recreation removes reports. Only server-owned metadata and bytes enter
this store, never a client-supplied file path or URL.
"""

import json
import os
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4

TTL_SECONDS = 3600
MAX_BYTES = 5 * 1024 * 1024


def _connect():
    directory = Path(tempfile.gettempdir()) / "bayan-private-reports"
    directory.mkdir(mode=0o700, exist_ok=True)
    database = directory / "artifacts.sqlite3"
    connection = sqlite3.connect(database, timeout=5)
    os.chmod(database, 0o600)
    connection.execute("PRAGMA max_page_count=32768")
    connection.execute(
        "CREATE TABLE IF NOT EXISTS reports ("
        "id TEXT PRIMARY KEY, tenant TEXT, owner TEXT, membership TEXT, "
        "expires REAL, metadata TEXT, content BLOB)"
    )
    return connection


def save(principal, content: bytes, metadata: dict) -> str:
    if not content or len(content) > MAX_BYTES:
        raise ValueError("التقرير فارغ أو يتجاوز الحجم المسموح (5 ميغابايت).")
    report_id = str(uuid4())
    with closing(_connect()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("DELETE FROM reports WHERE expires <= ?", (time.time(),))
        # Per-owner quota, then global quota. Eviction leaves no unbounded blobs.
        connection.execute(
            "DELETE FROM reports WHERE id IN (SELECT id FROM reports "
            "WHERE tenant=? AND owner=? ORDER BY expires DESC LIMIT -1 OFFSET 9)",
            (principal.tenant_id, principal.user_id),
        )
        connection.execute(
            "DELETE FROM reports WHERE id IN (SELECT id FROM reports "
            "ORDER BY expires DESC LIMIT -1 OFFSET 63)"
        )
        connection.execute(
            "INSERT INTO reports VALUES (?, ?, ?, ?, ?, ?, ?)",
            (report_id, principal.tenant_id, principal.user_id, principal.membership_id,
             time.time() + TTL_SECONDS, json.dumps(metadata, ensure_ascii=False), content),
        )
    return report_id


def load(principal, report_id: str) -> tuple[dict, bytes] | None:
    with closing(_connect()) as connection, connection:
        connection.execute("DELETE FROM reports WHERE expires <= ?", (time.time(),))
        row = connection.execute(
            "SELECT metadata, content FROM reports "
            "WHERE id=? AND tenant=? AND owner=? AND membership=? AND expires>?",
            (
                report_id, principal.tenant_id, principal.user_id,
                principal.membership_id, time.time(),
            ),
        ).fetchone()
    return (json.loads(row[0]), row[1]) if row else None
