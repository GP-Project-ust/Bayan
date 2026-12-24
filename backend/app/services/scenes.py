"""تعريف المشاهد الدلالية المشتركة بين التهيئة والمستخدمين والمساعد.

المشهد هو عرض SQL معتمد في مؤسسة، وعلاقته بالجداول الفيزيائية محفوظة في
اعتماديات الاكتشاف (``dependencies``) وتُنسخ إلى تعريف المفهوم عند توليد
المفاهيم. هذه الوحدة تقرأ السجل الرسمي فقط ولا تنشئ علاقات بديلة.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from app.services.auth.roles import resolve_allowed_views
from app.services.onboarding.governance.identity import AuthorizationError, Principal
from app.services.onboarding.indexing.models import SemanticEntry
from app.services.onboarding.indexing.repository import (
    InMemorySemanticRepository,
    PgVectorSemanticRepository,
    SemanticIndexRepository,
)

_ELIGIBLE_CLASSIFICATIONS = ("public", "masked", "restricted")


def _clean_dependency(value: Any) -> str:
    text = str(value or "").strip()
    return text


def _table_from_catalog(dependency: str, catalog: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    dep = _clean_dependency(dependency)
    items = list(catalog)
    match = next(
        (
            item
            for item in items
            if dep in {
                str(item.get("schema_qualified_name") or ""),
                str(item.get("qualified_name") or ""),
                str(item.get("name") or ""),
            }
        ),
        None,
    )
    if match is not None:
        return {
            "ref": str(match.get("object_ref") or dep),
            "name": str(match.get("name") or dep.split(".")[-1]),
            "schema_qualified_name": str(
                match.get("schema_qualified_name") or match.get("qualified_name") or dep
            ),
            "label_ar": str(match.get("label_ar") or match.get("name") or dep.split(".")[-1]),
        }
    name = dep.split(".")[-1]
    return {
        "ref": dep,
        "name": name,
        "schema_qualified_name": dep,
        "label_ar": name,
    }


def _scene_tables(
    dependencies: Iterable[Any], catalog: Iterable[Mapping[str, Any]] = (),
) -> list[dict[str, Any]]:
    seen: set[str] = set()
    tables: list[dict[str, Any]] = []
    for raw in dependencies:
        dep = _clean_dependency(raw)
        if not dep or dep in seen:
            continue
        seen.add(dep)
        tables.append(_table_from_catalog(dep, catalog))
    return tables


def list_organization_scenes(org: Mapping[str, Any]) -> list[dict[str, Any]]:
    """مشاهد المؤسسة المكتشفة مع حالتها وعلاقتها بالجداول وفق تعريف التهيئة."""
    catalog = list(org.get("physical_catalog") or [])
    concepts = list(org.get("concepts") or [])
    data_sources = list(org.get("data_sources") or [])
    sources_by_id = {
        str(src.get("id")): str(src.get("name") or src.get("database") or src.get("id"))
        for src in data_sources
        if src.get("id")
    }
    view_concepts = {
        str(c.get("physical_ref")): c
        for c in concepts
        if c.get("physical_ref") and c.get("source_type") == "view"
    }
    table_concepts = {
        str(c.get("physical_ref")): c
        for c in concepts
        if c.get("physical_ref") and c.get("source_type") == "table"
    }
    column_concepts = {
        str(c.get("physical_ref")): c
        for c in concepts
        if c.get("physical_ref") and c.get("source_type") == "column"
    }

    scenes: list[dict[str, Any]] = []
    for tbl in catalog:
        if tbl.get("object_type") != "view":
            continue
        ref = str(tbl.get("object_ref") or "")
        if not ref:
            continue
        concept = view_concepts.get(ref) or table_concepts.get(ref) or {}
        raw_dependencies = concept.get("dependencies")
        if not isinstance(raw_dependencies, list) or not raw_dependencies:
            raw_dependencies = list(tbl.get("dependencies") or [])
        tables = _scene_tables(raw_dependencies, catalog)

        columns: list[dict[str, Any]] = []
        for col in tbl.get("columns") or []:
            col_ref = str(col.get("object_ref") or "")
            col_concept = column_concepts.get(col_ref) or {}
            columns.append(
                {
                    "name": str(col.get("name") or ""),
                    "label_ar": str(
                        col_concept.get("name_ar") or col.get("label_ar") or col.get("name") or ""
                    ),
                    "data_type": str(col.get("data_type") or ""),
                    "semantic_type": str(
                        col_concept.get("semantic_type") or col.get("semantic_type") or ""
                    ),
                    "classification": str(
                        col_concept.get("classification") or col.get("classification") or "public"
                    ).lower(),
                }
            )

        source_id = str(tbl.get("source_id") or "")
        status = str(concept.get("status") or "pending")
        scenes.append(
            {
                "id": str(tbl.get("name") or ref),
                "scene_id": str(tbl.get("name") or ref),
                "technical_name": str(tbl.get("name") or ref),
                "name_ar": str(
                    concept.get("name_ar") or tbl.get("label_ar") or tbl.get("name") or ref
                ),
                "description": str(
                    concept.get("description")
                    or tbl.get("description_ar")
                    or tbl.get("description")
                    or tbl.get("name")
                    or ref
                ),
                "source_id": source_id,
                "source_name": sources_by_id.get(source_id)
                or str(tbl.get("source_name") or source_id or "—"),
                "schema_name": str(tbl.get("schema") or ""),
                "tables": tables,
                "table_names": [table["name"] for table in tables],
                "columns": columns,
                "classification": str(concept.get("classification") or "public").lower(),
                "status": status,
                "approved": status == "approved",
                "concept_id": concept.get("id"),
                "dependencies_missing": not bool(tables),
            }
        )
    scenes.sort(key=lambda item: (item["name_ar"], item["scene_id"]))
    return scenes


def _load_table_names(
    repository: SemanticIndexRepository, *, tenant_id: str,
) -> dict[str, dict[str, Any]]:
    """قراءة أسماء الجداول العرضية من الفهرس نفسه لإثراء أسماء الجداول."""
    rows: list[tuple[str, str, str, str]] = []
    if isinstance(repository, PgVectorSemanticRepository):
        try:
            with repository._connect() as conn, conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT schema_qualified_name, technical_name, label_ar, object_ref
                    FROM onboarding_semantic_entries
                    WHERE tenant_id = %s AND entry_type IN ('table', 'view')
                      AND indexing_state = 'indexed'
                    """,
                    (tenant_id,),
                )
                rows = [(str(r[0]), str(r[1]), str(r[2] or ""), str(r[3])) for r in cur.fetchall()]
        except Exception:  # noqa: BLE001 — الإثراء اختياري ولا يسقط قائمة المشاهد
            rows = []
    elif isinstance(repository, InMemorySemanticRepository):
        rows = [
            (
                record.entry.schema_qualified_name,
                record.entry.technical_name,
                record.entry.label_ar,
                record.entry.object_ref,
            )
            for record in repository._records.values()
            if record.entry.tenant_id == tenant_id
            and record.entry.entry_type in ("table", "view")
            and record.entry.indexing_state == "indexed"
        ]
    index: dict[str, dict[str, Any]] = {}
    for qualified, technical_name, label_ar, object_ref in rows:
        item = {
            "schema_qualified_name": qualified,
            "name": technical_name,
            "label_ar": label_ar or technical_name,
            "ref": object_ref,
        }
        index[qualified] = item
        index.setdefault(technical_name, item)
    return index


def scene_from_entry(
    entry: SemanticEntry,
    *,
    table_names: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    payload = dict(entry.metadata_payload or {})
    dependencies = [str(dep) for dep in (payload.get("dependencies") or []) if str(dep).strip()]
    catalog = list((table_names or {}).values())
    tables = _scene_tables(dependencies, catalog)
    columns = []
    for col in payload.get("columns") or []:
        if not isinstance(col, Mapping):
            continue
        name = str(col.get("name") or "")
        if not name:
            continue
        columns.append(
            {
                "name": name,
                "label_ar": str(col.get("label_ar") or name),
                "data_type": str(col.get("data_type") or ""),
                "semantic_type": str(col.get("semantic_type") or ""),
                "classification": str(col.get("classification") or "public").lower(),
            }
        )
    return {
        "id": entry.technical_name,
        "scene_id": entry.technical_name,
        "technical_name": entry.technical_name,
        "name_ar": entry.label_ar or entry.technical_name,
        "description": entry.description_ar or entry.label_ar or entry.technical_name,
        "source_id": entry.source_id,
        "source_name": entry.source_id,
        "schema_name": entry.schema_name,
        "tables": tables,
        "table_names": [table["name"] for table in tables],
        "columns": columns,
        "classification": entry.classification.lower(),
        "status": "approved",
        "approved": True,
        "concept_id": None,
        "dependencies_missing": not bool(tables),
    }


def _restricted_granted(
    entry: SemanticEntry,
    *,
    context: Any,
    grant_store: Any,
) -> bool:
    if entry.classification.lower() != "restricted" or context is None or grant_store is None:
        return entry.classification.lower() != "restricted"
    try:
        from app.services.auth.security.models import ResourcePolicy

        access = grant_store.load(context, source_id=entry.source_id)
        return bool(access.permits(context, ResourcePolicy.from_entry(entry)))
    except Exception:  # noqa: BLE001 — الرفض الافتراضي عند تعذر التحقق
        return False


def list_available_scenes(
    principal: Principal,
    *,
    repository: SemanticIndexRepository | None = None,
    context: Any = None,
    grant_store: Any = None,
) -> list[dict[str, Any]]:
    """المشاهد المعتمدة والمتاحة للعضوية في مؤسستها فقط."""
    tenant_id = str(getattr(principal, "tenant_id", "") or "").strip()
    if not tenant_id:
        return []
    try:
        allowed = resolve_allowed_views(
            list(principal.roles), list(principal.allowed_views)
        )
    except Exception:  # noqa: BLE001
        allowed = []
    if allowed == []:
        return []
    try:
        repo = repository or PgVectorSemanticRepository()
        entries = repo.list_active_views(
            tenant_id=tenant_id,
            allowed_views=allowed,
            allowed_classifications=_ELIGIBLE_CLASSIFICATIONS,
        )
    except Exception:  # noqa: BLE001 — لا مشاهد عند تعذر الفهرس؛ لا نكشف الخطأ
        return []
    table_index = _load_table_names(repo, tenant_id=tenant_id)
    scenes: list[dict[str, Any]] = []
    for entry in entries:
        if (
            entry.tenant_id != tenant_id
            or entry.entry_type != "view"
            or entry.indexing_state != "indexed"
            or entry.classification.lower() == "blacklist"
        ):
            continue
        if allowed is not None and entry.technical_name not in allowed:
            continue
        if not _restricted_granted(entry, context=context, grant_store=grant_store):
            continue
        scenes.append(scene_from_entry(entry, table_names=table_index))
    scenes.sort(key=lambda item: (item["name_ar"], item["technical_name"]))
    return scenes


def resolve_scene_for_principal(
    principal: Principal,
    scene_id: str,
    *,
    repository: SemanticIndexRepository | None = None,
) -> dict[str, Any]:
    """تحقق صارم من إتاحة المشهد المختار للمؤسسة والعضوية."""
    wanted = str(scene_id or "").strip()
    if not wanted or len(wanted) > 200 or not wanted.isprintable():
        raise AuthorizationError("scene_access_denied", "المشهد المطلوب غير صالح.")
    tenant_id = str(getattr(principal, "tenant_id", "") or "").strip()
    allowed = resolve_allowed_views(list(principal.roles), list(principal.allowed_views))
    if not tenant_id or allowed == [] or (allowed is not None and wanted not in allowed):
        raise AuthorizationError(
            "scene_access_denied",
            "المشهد غير متاح لحسابك أو سُحبت إتاحته؛ اختر مشهدًا متاحًا.",
        )
    try:
        repo = repository or PgVectorSemanticRepository()
        entries = repo.list_active_views(
            tenant_id=tenant_id,
            allowed_views=[wanted],
            allowed_classifications=_ELIGIBLE_CLASSIFICATIONS,
        )
    except Exception as exc:  # noqa: BLE001
        raise AuthorizationError(
            "scene_access_denied",
            "تعذر التحقق من إتاحة المشهد؛ اختر مشهدًا متاحًا.",
        ) from exc
    matches = [
        entry
        for entry in entries
        if entry.tenant_id == tenant_id
        and entry.entry_type == "view"
        and entry.technical_name == wanted
        and entry.indexing_state == "indexed"
        and entry.classification.lower() != "blacklist"
    ]
    if len(matches) != 1:
        raise AuthorizationError(
            "scene_access_denied",
            "المشهد غير متاح لحسابك أو سُحبت إتاحته؛ اختر مشهدًا متاحًا.",
        )
    table_index = _load_table_names(repo, tenant_id=tenant_id)
    return scene_from_entry(matches[0], table_names=table_index)
