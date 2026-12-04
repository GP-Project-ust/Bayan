#!/usr/bin/env python3
"""تشغيل التهيئة الدلالية الموحدة وقت البناء على Vercel — بيئة بلا سطر أوامر.

الغاية: على serverless لا توجد آلة يشغل عليها الفريق ``make onboarding``،
فتُنفَّذ التهيئة أثناء بناء النشر حيث تتوفر روابط Neon (مفكوكة تلقائيًا
في بيئة البناء) — فيُعبَّأ فهرس pgvector في قاعدة المنصة قبل الإقلاع.

السلوك (ADR-006):
1. تطبيق مشاهد الأعمال الجديدة (04_views.sql) على قاعدة الجامعة عبر
   رابط المالك المشتق من DATABASE_URL (تبديل اسم القاعدة + الاتصال المباشر
   بدل المجمع لسلامة DDL).
2. تشغيل خط التهيئة الموحد: استبطان القاعدة بدور القراءة → التوصيف
   العربي الحتمي → التضمين → فهرس pgvector → مشاهد Catalog v2.

الحمايات:
- لا يعمل إلا إذا ضُبط RUN_ONBOARDING_AT_BUILD=1 (الافتراضي متوقف، فلا
  يتأثر بناء CI المحلي ولا نشر المعاينة).
- كل خطوة معزولة: فشل التهيئة لا يكسر البناء — يُطبع تحذير بارز ويُستكمل
  النشر (مع ارتداد آمن لـ get_catalog إلى v1 الثابتة كما في العقد المجمد).
- لا يطبع أي سر أو كلمة مرور إطلاقًا.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import urlunparse, urlparse

BACKEND_ROOT = Path(__file__).resolve().parent.parent
VIEWS_SQL = BACKEND_ROOT / "database" / "university_demo" / "04_views.sql"

TRUTHY = {"1", "true", "yes", "on"}


def _enabled() -> bool:
    return os.environ.get("RUN_ONBOARDING_AT_BUILD", "").strip().lower() in TRUTHY


def _swap_database(dsn: str, database: str) -> str:
    """اشتقاق رابط لنفس البيانات نحو قاعدة أخرى في نفس المشروع."""
    parsed = urlparse(dsn)
    return urlunparse(parsed._replace(path=f"/{database}"))


def _to_direct(dsn: str) -> str:
    """تحويل رابط Neon المجمع (pgbouncer) إلى المباشر لسلامة DDL."""
    parsed = urlparse(dsn)
    host = parsed.hostname or ""
    if "-pooler." not in host:
        return dsn
    direct_host = host.replace("-pooler.", ".", 1)
    auth = ""
    if parsed.username:
        auth = parsed.username
        if parsed.password:
            auth += f":{parsed.password}"
    netloc = f"{auth}@{direct_host}" if auth else direct_host
    if parsed.port:
        netloc += f":{parsed.port}"
    return urlunparse(parsed._replace(netloc=netloc))


def split_sql(text: str) -> list[str]:
    """تقسيم SQL واعٍ: يتخطى التعليقات والسلاسل وعلامات الدولار $$."""
    statements: list[str] = []
    buffer: list[str] = []
    i, n = 0, len(text)
    while i < n:
        if text.startswith("--", i):
            jump = text.find("\n", i)
            i = n if jump == -1 else jump
            continue
        if text.startswith("/*", i):
            jump = text.find("*/", i + 2)
            i = n if jump == -1 else jump + 2
            continue
        if text[i] == "'":
            j = i + 1
            while j < n:
                if text[j] == "'" and text[j + 1 : j + 2] == "'":
                    j += 2
                    continue
                if text[j] == "'":
                    break
                j += 1
            buffer.append(text[i : j + 1])
            i = j + 1
            continue
        if text.startswith("$$", i):
            jump = text.find("$$", i + 2)
            end = n if jump == -1 else jump + 2
            buffer.append(text[i:end])
            i = end
            continue
        if text[i] == ";":
            statement = "".join(buffer).strip()
            if statement:
                statements.append(statement)
            buffer = []
            i += 1
            continue
        buffer.append(text[i])
        i += 1
    tail = "".join(buffer).strip()
    if tail:
        statements.append(tail)
    return statements


def apply_views(database_url: str) -> None:
    """تطبيق مشاهد 04 على قاعدة الجامعة برابط المالك المباشر (حتمي)."""
    import psycopg

    owner_university = _to_direct(_swap_database(database_url, "university"))
    sql_text = VIEWS_SQL.read_text(encoding="utf-8")
    statements = split_sql(sql_text)
    with psycopg.connect(owner_university, autocommit=True) as conn:
        with conn.cursor() as cur:
            for statement in statements:
                cur.execute(statement)
    print(f"✓ مشاهد الأعمال مطبقة على قاعدة الجامعة ({len(statements)} عبارة)")


def run_onboarding() -> None:
    """تشغيل خط التهيئة الموحد بروابط البيئة (المنصة والمصدر مباشرة بلا مجمع).

    فك التجميع ضروري للمنصة (سلامة DDL على pgvector) وللمصدر أيضًا: استبطان
    pg_catalog يمرر statement_timeout كباراميتر إقلاع يرفضه pgbouncer في Neon.
    """
    os.environ["DATABASE_URL"] = _to_direct(os.environ["DATABASE_URL"])
    source_dsn = os.environ.get("ODOO_DB_DSN", "").strip()
    if source_dsn:
        os.environ["ODOO_DB_DSN"] = _to_direct(source_dsn)
        # معلومات تشغيلية للسجل فقط: المضيف/القاعدة/المستخدم (بلا كلمة المرور)
        parsed = urlparse(source_dsn)
        print(
            f"[env] مصدر الجامعة: {parsed.hostname}:{parsed.port or 5432}"
            f"/{(parsed.path or '/').lstrip('/')} as {parsed.username}"
        )
    sys.path.insert(0, str(BACKEND_ROOT))

    from app.services.onboarding.cli import main as onboarding_main

    tenant_id = os.environ.get("CATALOG_TENANT_ID", "university-demo").strip() or "university-demo"
    exit_code = onboarding_main(
        [
            "--tenant",
            tenant_id,
            "--source-id",
            "SRC-UNIVERSITY",
            "--format",
            "json",
        ]
    )
    if exit_code != 0:
        raise RuntimeError(f"أمر التهيئة أعاد رمز {exit_code}")


def main() -> int:
    if not _enabled():
        print("⟳ تخطي التهيئة وقت البناء (RUN_ONBOARDING_AT_BUILD غير مفعل)")
        return 0
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        print("⚠️ DATABASE_URL غير مضبوط — تخطي التهيئة وقت البناء")
        return 0

    try:
        apply_views(database_url)
    except Exception as exc:  # noqa: BLE001 — البناء لا يكسر أبدًا
        print(f"⚠️ ONBOARDING_BUILD_VIEWS_FAILED: {exc}")

    try:
        run_onboarding()
    except Exception as exc:  # noqa: BLE001 — البناء لا يكسر أبدًا
        print(f"⚠️ ONBOARDING_BUILD_FAILED: {exc}")
        print("   سيرتد get_catalog آمنًا إلى v1 الثابتة وفق العقد المجمد.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
