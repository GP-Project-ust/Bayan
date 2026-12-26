"""مستبطن PostgreSQL عام للقراءة فقط عبر information_schema وpg_catalog."""

from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional, Sequence

from .categorical import sample_objects_categorical_values
from .settings import SYSTEM_SCHEMAS, PostgresConnectionSettings

_ERP_PLUMBING_PREFIXES = (
    "ir_", "bus_", "mail_", "base_", "web_", "res_config_", "auth_", "digest_",
    "fetchmail_", "iap_", "report_", "sms_", "utm_", "wizard_", "rel_",
)
_LARGE_SCHEMA_THRESHOLD = 80

_FK_ACTION_MAP: Dict[str, str] = {
    "a": "NO ACTION",
    "r": "RESTRICT",
    "c": "CASCADE",
    "n": "SET NULL",
    "d": "SET DEFAULT",
}


def _map_fk_action(raw_code: Any) -> str:
    code = str(raw_code or "a").strip().lower()
    return _FK_ACTION_MAP.get(code, "NO ACTION")


def _fetch_key_constraints(
    execute: Callable[[str, tuple[Any, ...]], None],
    cursor: Any,
    *,
    contype: str,
    schema_name: str,
    table_name: str,
) -> List[Dict[str, Any]]:
    """استخراج قيود المفاتيح الأساسية والفريدة من pg_catalog لدور SELECT-only."""
    execute(
        "SELECT con.conname, a.attname, keys.ordinality, con.oid "
        "FROM pg_catalog.pg_constraint con "
        "JOIN pg_catalog.pg_class t ON t.oid = con.conrelid "
        "JOIN pg_catalog.pg_namespace n ON n.oid = t.relnamespace "
        "CROSS JOIN LATERAL unnest(con.conkey) WITH ORDINALITY keys(attnum, ordinality) "
        "JOIN pg_catalog.pg_attribute a "
        "ON a.attrelid = t.oid AND a.attnum = keys.attnum AND NOT a.attisdropped "
        "WHERE con.contype = %s AND n.nspname = %s AND t.relname = %s "
        "AND t.relkind IN ('r', 'p') AND a.attnum > 0 "
        "ORDER BY con.conname, con.oid, keys.ordinality",
        (contype, schema_name, table_name),
    )
    rows = cursor.fetchall()
    grouped: Dict[tuple[Any, str], List[str]] = {}
    for row in rows:
        cname = str(row[0])
        col_name = str(row[1])
        con_key = row[3] if len(row) > 3 else cname
        grouped.setdefault((con_key, cname), []).append(col_name)
    return [{"name": cname, "columns": cols} for (_, cname), cols in grouped.items()]


def _fetch_foreign_keys(
    execute: Callable[[str, tuple[Any, ...]], None],
    cursor: Any,
    *,
    schema_name: str,
    table_name: str,
) -> List[Dict[str, Any]]:
    """استخراج المفاتيح الأجنبية وترتيب أعمدتها وقواعد التحديث/الحذف من pg_catalog."""
    execute(
        "SELECT con.conname, sa.attname, fn.nspname, fc.relname, fa.attname, "
        "keys.ordinality, con.confupdtype::text, con.confdeltype::text, con.oid "
        "FROM pg_catalog.pg_constraint con "
        "JOIN pg_catalog.pg_class t ON t.oid = con.conrelid "
        "JOIN pg_catalog.pg_namespace n ON n.oid = t.relnamespace "
        "CROSS JOIN LATERAL unnest(con.conkey, con.confkey) "
        "WITH ORDINALITY keys(src_attnum, tgt_attnum, ordinality) "
        "JOIN pg_catalog.pg_attribute sa "
        "ON sa.attrelid = t.oid AND sa.attnum = keys.src_attnum AND NOT sa.attisdropped "
        "JOIN pg_catalog.pg_class fc ON fc.oid = con.confrelid "
        "JOIN pg_catalog.pg_namespace fn ON fn.oid = fc.relnamespace "
        "JOIN pg_catalog.pg_attribute fa "
        "ON fa.attrelid = fc.oid AND fa.attnum = keys.tgt_attnum AND NOT fa.attisdropped "
        "WHERE con.contype = 'f' AND n.nspname = %s AND t.relname = %s "
        "AND t.relkind IN ('r', 'p') AND fc.relkind IN ('r', 'p') "
        "AND fn.nspname NOT IN ('pg_catalog', 'information_schema') "
        "AND LEFT(fn.nspname, 8) NOT IN ('pg_toast', 'pg_temp_') "
        "AND sa.attnum > 0 AND fa.attnum > 0 "
        "ORDER BY con.conname, con.oid, keys.ordinality",
        (schema_name, table_name),
    )
    rows = cursor.fetchall()
    grouped: Dict[tuple[Any, str], List[Any]] = {}
    for row in rows:
        target_schema = str(row[2])
        if target_schema in SYSTEM_SCHEMAS or target_schema.startswith(("pg_toast", "pg_temp_")):
            continue
        cname = str(row[0])
        con_key = row[8] if len(row) > 8 else cname
        grouped.setdefault((con_key, cname), []).append(row)

    foreign_keys: List[Dict[str, Any]] = []
    for (_, cname), matching in grouped.items():
        first = matching[0]
        foreign_keys.append(
            {
                "name": cname,
                "columns": [str(row[1]) for row in matching],
                "target_schema": str(first[2]),
                "target_table": str(first[3]),
                "target_columns": [str(row[4]) for row in matching],
                "on_update": _map_fk_action(first[6] if len(first) > 6 else "a"),
                "on_delete": _map_fk_action(first[7] if len(first) > 7 else "a"),
            }
        )
    return foreign_keys


def _fetch_view_dependencies(
    execute: Callable[[str, tuple[Any, ...]], None],
    cursor: Any,
    *,
    schema_name: str,
    table_name: str,
) -> List[str]:
    """استخراج اعتماديات المشهد من pg_catalog دون الحاجة لصلاحية مالك الجدول."""
    execute(
        "SELECT DISTINCT tn.nspname, tc.relname "
        "FROM pg_catalog.pg_class vc "
        "JOIN pg_catalog.pg_namespace vn ON vn.oid = vc.relnamespace "
        "JOIN pg_catalog.pg_rewrite rw ON rw.ev_class = vc.oid "
        "JOIN pg_catalog.pg_depend d "
        "ON d.objid = rw.oid AND d.classid = 'pg_catalog.pg_rewrite'::regclass "
        "JOIN pg_catalog.pg_class tc "
        "ON tc.oid = d.refobjid AND d.refclassid = 'pg_catalog.pg_class'::regclass "
        "JOIN pg_catalog.pg_namespace tn ON tn.oid = tc.relnamespace "
        "WHERE vn.nspname = %s AND vc.relname = %s AND vc.relkind = 'v' "
        "AND tc.oid <> vc.oid AND tc.relkind IN ('r', 'p', 'v', 'm', 'f') "
        "AND tn.nspname NOT IN ('pg_catalog', 'information_schema') "
        "AND LEFT(tn.nspname, 8) NOT IN ('pg_toast', 'pg_temp_') "
        "ORDER BY tn.nspname, tc.relname",
        (schema_name, table_name),
    )
    return sorted(
        dict.fromkeys(
            f"{row[0]}.{row[1]}"
            for row in cursor.fetchall()
            if row and row[1] and str(row[0]) not in SYSTEM_SCHEMAS
        )
    )


class PostgresIntrospectionError(RuntimeError):
    """خطأ منظم وآمن من الأسرار عند فشل استبطان PostgreSQL."""

    def __init__(self, code: str, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable




def _read_postgresql_metadata_bulk(
    execute: Callable[[str, tuple[Any, ...]], None],
    cursor: Any,
    *,
    target_schemas: List[str],
    table_rows: List[Any],
    max_columns_per_object: int,
    deadline: Optional[float],
    sample_categorical_values: bool,
) -> List[Dict[str, Any]]:
    """استخراج المخطط باستعلامات مجمّعة (8 استعلامات إجمالاً) لتفادي N+1 عبر الشبكة السحابية."""
    if len(target_schemas) == 1:
        info_clause = "table_schema = %s"
        nsp_clause = "n.nspname = %s"
        vn_clause = "vn.nspname = %s"
        schema_params: tuple[Any, ...] = (target_schemas[0],)
    else:
        info_clause = "table_schema = ANY(%s)"
        nsp_clause = "n.nspname = ANY(%s)"
        vn_clause = "vn.nspname = ANY(%s)"
        schema_params = (target_schemas,)

    # 1. جميع الأعمدة دفعة واحدة
    execute(
        f"SELECT table_schema, table_name, column_name, data_type, is_nullable, "
        f"column_default, ordinal_position "
        f"FROM information_schema.columns WHERE {info_clause} "
        f"ORDER BY table_schema, table_name, ordinal_position",
        schema_params,
    )
    columns_by_obj: Dict[tuple[str, str], List[Any]] = {}
    for row in cursor.fetchall():
        key = (str(row[0]), str(row[1]))
        columns_by_obj.setdefault(key, []).append(row[2:])

    # 2. تعليقات الأعمدة والأنواع المنسّقة دفعة واحدة
    execute(
        f"SELECT n.nspname, c.relname, a.attname, col_description(a.attrelid, a.attnum), "
        f"pg_catalog.format_type(a.atttypid, a.atttypmod) "
        f"FROM pg_catalog.pg_attribute a "
        f"JOIN pg_catalog.pg_class c ON c.oid = a.attrelid "
        f"JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
        f"WHERE {nsp_clause} AND c.relkind IN ('r', 'p', 'v', 'm', 'f') "
        f"AND a.attnum > 0 AND NOT a.attisdropped",
        schema_params,
    )
    col_comments_by_obj: Dict[tuple[str, str], Dict[str, Optional[str]]] = {}
    fmt_types_by_obj: Dict[tuple[str, str], Dict[str, str]] = {}
    for row in cursor.fetchall():
        key = (str(row[0]), str(row[1]))
        col_name = str(row[2])
        col_comments_by_obj.setdefault(key, {})[col_name] = row[3]
        if row[4]:
            fmt_types_by_obj.setdefault(key, {})[col_name] = str(row[4])

    # 3. تعليقات الجداول وعدد الصفوف التقريبي دفعة واحدة
    execute(
        f"SELECT n.nspname, c.relname, obj_description(c.oid, 'pg_class'), "
        f"CASE WHEN c.reltuples < 0 THEN NULL ELSE c.reltuples::bigint END "
        f"FROM pg_catalog.pg_class c "
        f"JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
        f"WHERE {nsp_clause} AND c.relkind IN ('r', 'p', 'v', 'm', 'f')",
        schema_params,
    )
    table_comment_by_obj: Dict[tuple[str, str], Optional[str]] = {}
    row_count_by_obj: Dict[tuple[str, str], Optional[int]] = {}
    for row in cursor.fetchall():
        key = (str(row[0]), str(row[1]))
        table_comment_by_obj[key] = row[2] if row[2] else None
        row_count_by_obj[key] = max(0, int(row[3])) if row[3] is not None else None

    # 4. المفاتيح الأساسية والفريدة دفعة واحدة
    execute(
        f"SELECT n.nspname, t.relname, con.contype::text, con.conname, a.attname, "
        f"keys.ordinality, con.oid "
        f"FROM pg_catalog.pg_constraint con "
        f"JOIN pg_catalog.pg_class t ON t.oid = con.conrelid "
        f"JOIN pg_catalog.pg_namespace n ON n.oid = t.relnamespace "
        f"CROSS JOIN LATERAL unnest(con.conkey) WITH ORDINALITY keys(attnum, ordinality) "
        f"JOIN pg_catalog.pg_attribute a "
        f"ON a.attrelid = t.oid AND a.attnum = keys.attnum AND NOT a.attisdropped "
        f"WHERE con.contype IN ('p', 'u') AND {nsp_clause} "
        f"AND t.relkind IN ('r', 'p') AND a.attnum > 0 "
        f"ORDER BY n.nspname, t.relname, con.conname, con.oid, keys.ordinality",
        schema_params,
    )
    pk_grouped: Dict[tuple[str, str], Dict[tuple[Any, str], List[str]]] = {}
    uq_grouped: Dict[tuple[str, str], Dict[tuple[Any, str], List[str]]] = {}
    for row in cursor.fetchall():
        key = (str(row[0]), str(row[1]))
        ctype = str(row[2]).strip().lower()
        cname = str(row[3])
        col_name = str(row[4])
        con_key = (row[6], cname)
        target = pk_grouped if ctype == "p" else uq_grouped
        target.setdefault(key, {}).setdefault(con_key, []).append(col_name)

    # 5. المفاتيح الأجنبية دفعة واحدة
    execute(
        f"SELECT n.nspname, t.relname, con.conname, sa.attname, fn.nspname, fc.relname, "
        f"fa.attname, keys.ordinality, con.confupdtype::text, con.confdeltype::text, con.oid "
        f"FROM pg_catalog.pg_constraint con "
        f"JOIN pg_catalog.pg_class t ON t.oid = con.conrelid "
        f"JOIN pg_catalog.pg_namespace n ON n.oid = t.relnamespace "
        f"CROSS JOIN LATERAL unnest(con.conkey, con.confkey) "
        f"WITH ORDINALITY keys(src_attnum, tgt_attnum, ordinality) "
        f"JOIN pg_catalog.pg_attribute sa "
        f"ON sa.attrelid = t.oid AND sa.attnum = keys.src_attnum AND NOT sa.attisdropped "
        f"JOIN pg_catalog.pg_class fc ON fc.oid = con.confrelid "
        f"JOIN pg_catalog.pg_namespace fn ON fn.oid = fc.relnamespace "
        f"JOIN pg_catalog.pg_attribute fa "
        f"ON fa.attrelid = fc.oid AND fa.attnum = keys.tgt_attnum AND NOT fa.attisdropped "
        f"WHERE con.contype = 'f' AND {nsp_clause} "
        f"AND t.relkind IN ('r', 'p') AND fc.relkind IN ('r', 'p') "
        f"AND fn.nspname NOT IN ('pg_catalog', 'information_schema') "
        f"AND LEFT(fn.nspname, 8) NOT IN ('pg_toast', 'pg_temp_') "
        f"AND sa.attnum > 0 AND fa.attnum > 0 "
        f"ORDER BY n.nspname, t.relname, con.conname, con.oid, keys.ordinality",
        schema_params,
    )
    fk_grouped: Dict[tuple[str, str], Dict[tuple[Any, str], List[Any]]] = {}
    for row in cursor.fetchall():
        target_schema = str(row[4])
        if target_schema in SYSTEM_SCHEMAS or target_schema.startswith(("pg_toast", "pg_temp_")):
            continue
        key = (str(row[0]), str(row[1]))
        cname = str(row[2])
        con_key = (row[10], cname)
        fk_grouped.setdefault(key, {}).setdefault(con_key, []).append(row)

    # 6. الفهارس دفعة واحدة
    execute(
        f"SELECT n.nspname, t.relname, i.relname, a.attname, ix.indisunique, ix.indisprimary, "
        f"keys.ordinality "
        f"FROM pg_catalog.pg_class t "
        f"JOIN pg_catalog.pg_namespace n ON n.oid = t.relnamespace "
        f"JOIN pg_catalog.pg_index ix ON t.oid = ix.indrelid "
        f"JOIN pg_catalog.pg_class i ON i.oid = ix.indexrelid "
        f"JOIN LATERAL unnest(ix.indkey) WITH ORDINALITY keys(attnum, ordinality) ON true "
        f"JOIN pg_catalog.pg_attribute a ON a.attrelid = t.oid AND a.attnum = keys.attnum "
        f"WHERE {nsp_clause} AND a.attnum > 0 AND NOT a.attisdropped "
        f"ORDER BY n.nspname, t.relname, i.relname, keys.ordinality",
        schema_params,
    )
    indexes_by_obj: Dict[tuple[str, str], Dict[str, Dict[str, Any]]] = {}
    for row in cursor.fetchall():
        key = (str(row[0]), str(row[1]))
        idx_name = str(row[2])
        idx_map = indexes_by_obj.setdefault(key, {})
        idx_entry = idx_map.setdefault(
            idx_name,
            {
                "name": idx_name,
                "columns": [],
                "unique": bool(row[4]),
                "primary": bool(row[5]),
            },
        )
        idx_entry["columns"].append(str(row[3]))

    # 7. اعتماديات المشاهد دفعة واحدة (عند وجود مشاهد فقط)
    has_views = any(
        len(tr) > 2 and "VIEW" in str(tr[2]).upper() for tr in table_rows
    )
    deps_by_obj: Dict[tuple[str, str], List[str]] = {}
    if has_views:
        execute(
            f"SELECT DISTINCT vn.nspname, vc.relname, tn.nspname, tc.relname "
            f"FROM pg_catalog.pg_class vc "
            f"JOIN pg_catalog.pg_namespace vn ON vn.oid = vc.relnamespace "
            f"JOIN pg_catalog.pg_rewrite rw ON rw.ev_class = vc.oid "
            f"JOIN pg_catalog.pg_depend d "
            f"ON d.objid = rw.oid AND d.classid = 'pg_catalog.pg_rewrite'::regclass "
            f"JOIN pg_catalog.pg_class tc "
            f"ON tc.oid = d.refobjid AND d.refclassid = 'pg_catalog.pg_class'::regclass "
            f"JOIN pg_catalog.pg_namespace tn ON tn.oid = tc.relnamespace "
            f"WHERE {vn_clause} AND vc.relkind = 'v' "
            f"AND tc.oid <> vc.oid AND tc.relkind IN ('r', 'p', 'v', 'm', 'f') "
            f"AND tn.nspname NOT IN ('pg_catalog', 'information_schema') "
            f"AND LEFT(tn.nspname, 8) NOT IN ('pg_toast', 'pg_temp_') "
            f"ORDER BY vn.nspname, vc.relname, tn.nspname, tc.relname",
            schema_params,
        )
        for row in cursor.fetchall():
            if row and row[3] and str(row[2]) not in SYSTEM_SCHEMAS:
                key = (str(row[0]), str(row[1]))
                deps_by_obj.setdefault(key, []).append(f"{row[2]}.{row[3]}")

    is_large_erp = len(table_rows) > _LARGE_SCHEMA_THRESHOLD
    objects: List[Dict[str, Any]] = []
    for table_row in table_rows:
        schema_name, table_name = str(table_row[0]), str(table_row[1])
        if schema_name in SYSTEM_SCHEMAS:
            continue
        key = (schema_name, table_name)
        raw_table_type = str(table_row[2]).upper() if len(table_row) > 2 else "BASE TABLE"
        object_type = "view" if "VIEW" in raw_table_type else "table"
        if is_large_erp and object_type == "table":
            lowered_tbl = table_name.lower()
            est_rows = row_count_by_obj.get(key)
            if lowered_tbl.startswith(_ERP_PLUMBING_PREFIXES) and (
                est_rows is None or est_rows <= 0
            ):
                continue

        column_rows = columns_by_obj.get(key, [])
        if len(column_rows) > max_columns_per_object:
            raise ValueError(f"عدد أعمدة الكائن {schema_name}.{table_name} يتجاوز الحد المسموح به.")

        column_comments = col_comments_by_obj.get(key, {})
        formatted_types = fmt_types_by_obj.get(key, {})
        table_comment = table_comment_by_obj.get(key)
        approximate_row_count = row_count_by_obj.get(key) if object_type == "table" else None

        if object_type == "table":
            primary_keys = [
                {"name": cname, "columns": cols}
                for (_, cname), cols in pk_grouped.get(key, {}).items()
            ]
            unique_constraints = [
                {"name": cname, "columns": cols}
                for (_, cname), cols in uq_grouped.get(key, {}).items()
            ]
            foreign_keys: List[Dict[str, Any]] = []
            for (_, cname), matching in fk_grouped.get(key, {}).items():
                first = matching[0]
                foreign_keys.append(
                    {
                        "name": cname,
                        "columns": [str(r[3]) for r in matching],
                        "target_schema": str(first[4]),
                        "target_table": str(first[5]),
                        "target_columns": [str(r[6]) for r in matching],
                        "on_update": _map_fk_action(first[8]),
                        "on_delete": _map_fk_action(first[9]),
                    }
                )
        else:
            primary_keys = []
            unique_constraints = []
            foreign_keys = []

        primary_columns = {col for pk in primary_keys for col in pk.get("columns", [])}
        foreign_columns = {col for fk in foreign_keys for col in fk.get("columns", [])}
        unique_columns = {col for uq in unique_constraints for col in uq.get("columns", [])}

        columns = []
        for row in column_rows:
            col_name = str(row[0])
            raw_type = str(row[1] or "unknown")
            resolved_type = (
                formatted_types.get(col_name, raw_type)
                if raw_type.upper() in ("USER-DEFINED", "ARRAY", "UNKNOWN")
                else raw_type
            )
            columns.append(
                {
                    "name": col_name,
                    "data_type": resolved_type or "unknown",
                    "nullable": str(row[2]).upper() == "YES",
                    "default": row[3],
                    "ordinal_position": int(row[4]),
                    "comment": column_comments.get(col_name),
                    "primary_key": col_name in primary_columns,
                    "foreign_key": col_name in foreign_columns,
                    "unique": col_name in unique_columns,
                }
            )

        dependencies = (
            sorted(dict.fromkeys(deps_by_obj.get(key, [])))
            if object_type == "view"
            else []
        )
        indexes_list = list(indexes_by_obj.get(key, {}).values()) if object_type == "table" else []

        objects.append(
            {
                "schema": schema_name,
                "name": table_name,
                "comment": table_comment,
                "object_type": object_type,
                "approximate_row_count": approximate_row_count,
                "dependencies": dependencies,
                "columns": columns,
                "primary_keys": primary_keys,
                "foreign_keys": foreign_keys,
                "unique_constraints": unique_constraints,
                "indexes": indexes_list,
            }
        )

    if sample_categorical_values:
        # سقف 8 ثوانٍ لعيّنات القيم الفئوية حتى لا تبطّئ الاكتشاف عبر قواعد السحابة
        cat_cap = time.monotonic() + 8.0
        cat_deadline = min(deadline, cat_cap) if deadline is not None else cat_cap
        sample_objects_categorical_values(cursor, objects, deadline=cat_deadline)
    return objects


def read_postgresql_metadata(
    cursor: Any,
    schemas: Sequence[str],
    *,
    deadline: Optional[float] = None,
    max_objects: int = 1000,
    max_columns_per_object: int = 500,
    sample_categorical_values: bool = False,
    bulk_mode: bool = False,
) -> List[Dict[str, Any]]:
    """استخراج المخطط الخام الموحد من ``information_schema`` و``pg_catalog``.

    يدعم مخططاً واحداً، قائمة مخططات، أو ``("*",)`` لاكتشاف كل المخططات غير النظامية.
    ``sample_categorical_values`` (فهرس القيم الفئوية): تعزيز أعمدة الكائنات
    بعيّنة قيم مميزة محدودة — استعلام قراءة واحد لكل عمود مؤهل، وأي فشل
    فردي يُتخطى بلا تعطيل الاستبطان (راجع discovery/categorical.py).
    """

    def execute(query: str, params: tuple[Any, ...] = ()) -> None:
        if deadline is not None and time.monotonic() >= deadline:
            raise PostgresIntrospectionError(
                "metadata_timeout",
                "انتهت مهلة قراءة كتالوج metadata من PostgreSQL.",
                retryable=True,
            )
        cursor.execute(query, params)

    # فرض وضع القراءة فقط على الجلسة؛ رفض أي جلسة قابلة للكتابة.
    try:
        execute("SHOW transaction_read_only")
        ro_row = cursor.fetchone()
        if ro_row and str(ro_row[0]).strip().lower() not in ("on", "true", "1"):
            raise PostgresIntrospectionError(
                "read_only_required",
                "تم رفض جلسة PostgreSQL لأنها ليست في وضع القراءة فقط (transaction_read_only=on).",
            )
    except PostgresIntrospectionError:
        raise
    except Exception:
        pass

    target_schemas = list(schemas or ("public",))
    if target_schemas == ["*"]:
        execute(
            "SELECT schema_name FROM information_schema.schemata "
            "WHERE schema_name NOT IN ('pg_catalog', 'information_schema') "
            "AND schema_name NOT LIKE 'pg_toast%' "
            "AND schema_name NOT LIKE 'pg_temp_%' "
            "ORDER BY schema_name"
        )
        discovered_schemas = [str(row[0]) for row in cursor.fetchall() if row and row[0]]
        if not discovered_schemas:
            raise PostgresIntrospectionError(
                "empty_schema",
                "لا توجد مخططات غير نظامية قابلة للاكتشاف في قاعدة PostgreSQL.",
            )
        target_schemas = discovered_schemas

    target_schemas = [
        s
        for s in target_schemas
        if s not in SYSTEM_SCHEMAS and not s.startswith(("pg_toast", "pg_temp_"))
    ]
    if not target_schemas:
        raise PostgresIntrospectionError(
            "empty_schema",
            "لا توجد مخططات غير نظامية مسموح باكتشافها.",
        )

    if len(target_schemas) == 1:
        schema_clause = "table_schema = %s"
        schema_params: tuple[Any, ...] = (target_schemas[0],)
    else:
        schema_clause = "table_schema = ANY(%s)"
        schema_params = (target_schemas,)

    execute(
        f"SELECT table_schema, table_name, table_type FROM information_schema.tables "
        f"WHERE table_type IN ('BASE TABLE','VIEW') AND {schema_clause} "
        f"ORDER BY table_schema, table_type, table_name",
        schema_params,
    )
    table_rows = cursor.fetchall()
    if not table_rows:
        raise PostgresIntrospectionError(
            "empty_schema",
            "نجح الاتصال لكن المخطط المحدد لا يحتوي جداول أو مشاهد قابلة للاكتشاف.",
        )
    if len(table_rows) > max_objects:
        raise ValueError("عدد الجداول والمشاهد يتجاوز الحد المسموح به للاكتشاف.")

    if bulk_mode:
        return _read_postgresql_metadata_bulk(
            execute,
            cursor,
            target_schemas=target_schemas,
            table_rows=table_rows,
            max_columns_per_object=max_columns_per_object,
            deadline=deadline,
            sample_categorical_values=sample_categorical_values,
        )

    objects: List[Dict[str, Any]] = []
    for table_row in table_rows:
        schema_name, table_name = str(table_row[0]), str(table_row[1])
        if schema_name in SYSTEM_SCHEMAS:
            continue
        raw_table_type = str(table_row[2]).upper() if len(table_row) > 2 else "BASE TABLE"
        object_type = "view" if "VIEW" in raw_table_type else "table"

        execute(
            "SELECT column_name, data_type, is_nullable, column_default, ordinal_position "
            "FROM information_schema.columns WHERE table_schema = %s "
            "AND table_name = %s ORDER BY ordinal_position",
            (schema_name, table_name),
        )
        column_rows = cursor.fetchall()
        if len(column_rows) > max_columns_per_object:
            raise ValueError(f"عدد أعمدة الكائن {schema_name}.{table_name} يتجاوز الحد المسموح به.")

        execute(
            "SELECT a.attname, col_description(a.attrelid, a.attnum), "
            "pg_catalog.format_type(a.atttypid, a.atttypmod) "
            "FROM pg_catalog.pg_attribute a "
            "JOIN pg_catalog.pg_class c ON c.oid = a.attrelid "
            "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = %s AND c.relname = %s "
            "AND a.attnum > 0 AND NOT a.attisdropped",
            (schema_name, table_name),
        )
        column_comments: Dict[str, Optional[str]] = {}
        formatted_types: Dict[str, str] = {}
        for attr_row in cursor.fetchall():
            col_name = str(attr_row[0])
            column_comments[col_name] = attr_row[1] if len(attr_row) > 1 else None
            if len(attr_row) > 2 and attr_row[2]:
                formatted_types[col_name] = str(attr_row[2])

        execute(
            "SELECT obj_description(c.oid, 'pg_class') FROM pg_catalog.pg_class c "
            "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = %s AND c.relname = %s",
            (schema_name, table_name),
        )
        comment_rows = cursor.fetchall()
        table_comment = comment_rows[0][0] if comment_rows and comment_rows[0][0] else None

        approximate_row_count: Optional[int] = None
        if object_type == "table":
            execute(
                "SELECT CASE WHEN c.reltuples < 0 THEN NULL ELSE c.reltuples::bigint END "
                "FROM pg_catalog.pg_class c "
                "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = %s AND c.relname = %s",
                (schema_name, table_name),
            )
            count_rows = cursor.fetchall()
            if count_rows and count_rows[0][0] is not None:
                approximate_row_count = max(0, int(count_rows[0][0]))

        if object_type == "table":
            primary_keys = _fetch_key_constraints(
                execute,
                cursor,
                contype="p",
                schema_name=schema_name,
                table_name=table_name,
            )
            unique_constraints = _fetch_key_constraints(
                execute,
                cursor,
                contype="u",
                schema_name=schema_name,
                table_name=table_name,
            )
            foreign_keys = _fetch_foreign_keys(
                execute,
                cursor,
                schema_name=schema_name,
                table_name=table_name,
            )
        else:
            primary_keys = []
            unique_constraints = []
            foreign_keys = []

        primary_columns = {col for pk in primary_keys for col in pk.get("columns", [])}
        foreign_columns = {col for fk in foreign_keys for col in fk.get("columns", [])}
        unique_columns = {col for uq in unique_constraints for col in uq.get("columns", [])}

        columns = []
        for row in column_rows:
            col_name = str(row[0])
            raw_type = str(row[1] or "unknown")
            resolved_type = (
                formatted_types.get(col_name, raw_type)
                if raw_type.upper() in ("USER-DEFINED", "ARRAY", "UNKNOWN")
                else raw_type
            )
            columns.append(
                {
                    "name": col_name,
                    "data_type": resolved_type or "unknown",
                    "nullable": str(row[2]).upper() == "YES",
                    "default": row[3],
                    "ordinal_position": int(row[4]),
                    "comment": column_comments.get(col_name),
                    "primary_key": col_name in primary_columns,
                    "foreign_key": col_name in foreign_columns,
                    "unique": col_name in unique_columns,
                }
            )

        dependencies: List[str] = []
        if object_type == "view":
            dependencies = _fetch_view_dependencies(
                execute,
                cursor,
                schema_name=schema_name,
                table_name=table_name,
            )

        indexes: Dict[str, Dict[str, Any]] = {}
        if object_type == "table":
            execute(
                "SELECT i.relname, a.attname, ix.indisunique, ix.indisprimary, keys.ordinality "
                "FROM pg_catalog.pg_class t "
                "JOIN pg_catalog.pg_namespace n ON n.oid = t.relnamespace "
                "JOIN pg_catalog.pg_index ix ON t.oid = ix.indrelid "
                "JOIN pg_catalog.pg_class i ON i.oid = ix.indexrelid "
                "JOIN LATERAL unnest(ix.indkey) WITH ORDINALITY keys(attnum, ordinality) ON true "
                "JOIN pg_catalog.pg_attribute a ON a.attrelid = t.oid AND a.attnum = keys.attnum "
                "WHERE n.nspname = %s AND t.relname = %s AND a.attnum > 0 AND NOT a.attisdropped "
                "ORDER BY i.relname, keys.ordinality",
                (schema_name, table_name),
            )
            for index_name, column_name, is_unique, is_primary, _ in cursor.fetchall():
                index = indexes.setdefault(
                    str(index_name),
                    {
                        "name": str(index_name),
                        "columns": [],
                        "unique": bool(is_unique),
                        "primary": bool(is_primary),
                    },
                )
                index["columns"].append(str(column_name))

        objects.append(
            {
                "schema": schema_name,
                "name": table_name,
                "comment": table_comment,
                "object_type": object_type,
                "approximate_row_count": approximate_row_count,
                "dependencies": dependencies,
                "columns": columns,
                "primary_keys": primary_keys,
                "foreign_keys": foreign_keys,
                "unique_constraints": unique_constraints,
                "indexes": list(indexes.values()),
            }
        )

    if sample_categorical_values:
        sample_objects_categorical_values(cursor, objects, deadline=deadline)
    return objects


class PostgresIntrospector:
    """مستبطن PostgreSQL رسمي للقراءة فقط."""

    def __init__(self, connect_fn: Optional[Callable[..., Any]] = None):
        self._connect_fn = connect_fn

    def introspect(
        self,
        settings: PostgresConnectionSettings,
        *,
        sample_categorical_values: bool = False,
    ) -> List[Dict[str, Any]]:
        """استبطان المخطط؛ ``sample_categorical_values`` يفعّل عيّنة القيم الفئوية."""
        if self._connect_fn is None:
            try:
                import psycopg
            except ImportError as exc:
                raise PostgresIntrospectionError(
                    "driver_missing",
                    "موصل PostgreSQL غير مثبت على الخادم.",
                ) from exc
            connect = psycopg.connect
        else:
            connect = self._connect_fn

        deadline = time.monotonic() + max(1.0, settings.statement_timeout_ms / 1000.0)
        with connect(**settings.to_psycopg_kwargs()) as connection:
            try:
                with connection.cursor() as cursor:
                    return read_postgresql_metadata(
                        cursor,
                        settings.schemas,
                        deadline=deadline,
                        max_objects=settings.max_objects,
                        max_columns_per_object=settings.max_columns_per_object,
                        sample_categorical_values=sample_categorical_values,
                        bulk_mode=(self._connect_fn is None),
                    )
            finally:
                connection.rollback()
