"""Tests for Table-Card smart indexing, background API, and stale-entry cleanup."""

from __future__ import annotations

import sqlite3
import time

from fastapi.testclient import TestClient

from app.main import app
from app.services.auth.repository import InMemoryAuthRepository
from app.services.auth.service import AuthService
from app.services.onboarding.discovery.models import (
    CatalogCounts,
    DeclaredRelationshipMetadata,
    DescribedColumn,
    DescribedObject,
    DiscoveryReport,
    KeyConstraintMetadata,
)
from app.services.onboarding.indexing import (
    InMemorySemanticRepository,
    SemanticEntryBuilder,
    SemanticIndexer,
)


class _DeterministicTestEmbedder:
    def __init__(self) -> None:
        self.config_id = "test-embed-v1"
        self.dimensions = 4

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [[0.25, 0.25, 0.25, 0.25] for _ in texts]


def _make_obj(
    name: str,
    *,
    cols: list[str],
    row_count: int | None = 10,
    obj_type: str = "table",
) -> DescribedObject:
    obj_ref = f"src1::public.{name}"
    described_cols = tuple(
        DescribedColumn(
            object_ref=f'{obj_ref}.{c}',
            name=c,
            data_type="text" if c != "id" else "integer",
            nullable=c != "id",
            primary_key=c == "id",
            foreign_key=c.endswith("_id"),
            unique=c == "id",
            label_ar=f"حقل {c}",
            description_ar=f"وصف {c}",
            semantic_type="identifier" if c == "id" else "text",
            description_source="deterministic_template",
            fingerprint=f"fp-{name}-{c}",
            structural_fingerprint=f"sfp-{name}-{c}",
            categorical_values=("IT", "CS")
            if name == "op_course" and c == "status"
            else (),
        )
        for c in cols
    )
    return DescribedObject(
        object_ref=obj_ref,
        schema="public",
        name=name,
        schema_qualified_name=f"public.{name}",
        object_type=obj_type,  # type: ignore[arg-type]
        label_ar=f"جدول {name}",
        description_ar=f"بيانات {name}",
        entity_type="entity",
        description_source="deterministic_template",
        approximate_row_count=row_count,
        fingerprint=f"fp-{name}",
        columns=described_cols,
        primary_keys=(KeyConstraintMetadata(name=f"pk_{name}", columns=("id",)),)
        if "id" in cols
        else (),
        foreign_keys=(),
        unique_constraints=(),
        indexes=(),
        dependencies=(),
        structural_fingerprint=f"sfp-{name}",
    )


def _sample_report(include_many_empty: bool = False) -> DiscoveryReport:
    objs = [
        _make_obj("op_student", cols=["id", "name", "active"], row_count=500),
        _make_obj("op_course", cols=["id", "name", "status"], row_count=12),
        _make_obj(
            "op_student_course",
            cols=["id", "student_id", "course_id"],
            row_count=500,
        ),
    ]
    if include_many_empty:
        for i in range(70):
            objs.append(_make_obj(f"empty_module_{i}", cols=["id", "code"], row_count=0))
        objs.append(
            _make_obj(
                "v_student_summary",
                cols=["course_name", "total"],
                row_count=None,
                obj_type="view",
            )
        )

    rels = (
        DeclaredRelationshipMetadata(
            signature="public.op_student_course.student_id->public.op_student.id",
            constraint_name="fk_sc_student",
            source_table_ref="src1::public.op_student_course",
            source_table="public.op_student_course",
            source_columns=("student_id",),
            target_table_ref="src1::public.op_student",
            target_table="public.op_student",
            target_columns=("id",),
            business_label_ar="تسجيل الطالب",
            rationale_ar="يربط التسجيل بالطالب",
        ),
        DeclaredRelationshipMetadata(
            signature="public.op_student_course.course_id->public.op_course.id",
            constraint_name="fk_sc_course",
            source_table_ref="src1::public.op_student_course",
            source_table="public.op_student_course",
            source_columns=("course_id",),
            target_table_ref="src1::public.op_course",
            target_table="public.op_course",
            target_columns=("id",),
            business_label_ar="تخصص التسجيل",
            rationale_ar="يربط التسجيل بالتخصص",
        ),
    )
    table_count = sum(1 for o in objs if o.object_type == "table")
    view_count = sum(1 for o in objs if o.object_type == "view")
    col_count = sum(len(o.columns) for o in objs)
    return DiscoveryReport(
        rules_version="rules-v1",
        catalog_fingerprint="cat-fp-1",
        source_summary={
            "source_id": "src1",
            "source_name": "university",
            "engine": "postgresql",
            "database": "university",
        },
        schemas=("public",),
        counts=CatalogCounts(
            tables=table_count,
            views=view_count,
            total_objects=len(objs),
            columns=col_count,
            primary_keys=table_count,
            foreign_keys=2,
            unique_constraints=0,
            indexes=0,
            schemas=1,
        ),
        objects=tuple(objs),
        relationships=rels,
        structural_fingerprint="struct-fp-1",
    )


def test_table_card_mode_embeds_relationships_and_skips_empty_tables():
    report = _sample_report(include_many_empty=True)
    builder = SemanticEntryBuilder()
    cards = builder.build_from_report(
        report,
        tenant_id="tenant-uni",
        source_id="src1",
        embedding_config_id="test-embed-v1",
        table_card_mode=True,
        active_tables_only=True,
    )
    # Only the 3 populated tables + 1 view (70 empty tables skipped, zero column/concept bloat!)
    assert len(cards) == 4
    assert all(c.entry_type in ("table", "view") for c in cards)
    names = {c.technical_name for c in cards}
    assert names == {"op_student", "op_course", "op_student_course", "v_student_summary"}

    sc_card = next(c for c in cards if c.technical_name == "op_student_course")
    assert "public.op_student(id)" in sc_card.searchable_text
    assert "public.op_course(id)" in sc_card.searchable_text
    assert len(sc_card.metadata_payload["relationships"]) == 2

    course_card = next(c for c in cards if c.technical_name == "op_course")
    assert "IT" in course_card.searchable_text and "CS" in course_card.searchable_text


def test_reindexing_with_table_card_mode_purges_all_stale_legacy_entries():
    report = _sample_report(include_many_empty=False)
    repo = InMemorySemanticRepository(dimensions=4)
    indexer = SemanticIndexer(repository=repo, embedder=_DeterministicTestEmbedder())

    # 1. Legacy detailed indexing creates table + column + relationship + concept entries
    legacy_summary = indexer.index_report(
        report,
        tenant_id="tenant-uni",
        source_id="src1",
        table_card_mode=False,
    )
    assert legacy_summary.total_active > 10
    assert len(repo._records) == legacy_summary.total_active

    # 2. Re-index in Table-Card mode with purge_retired=True
    card_summary = indexer.index_report(
        report,
        tenant_id="tenant-uni",
        source_id="src1",
        table_card_mode=True,
        active_tables_only=True,
        purge_retired=True,
    )
    assert card_summary.total_active == 3
    assert card_summary.retired == legacy_summary.total_active - 3
    # Verify physical cleanup: ONLY the 3 active table cards remain in storage!
    assert len(repo._records) == 3
    assert all(
        rec.entry.indexing_state == "indexed" and rec.entry.entry_type == "table"
        for rec in repo._records.values()
    )


def test_smart_index_background_job_and_stale_cleanup_api(monkeypatch, tmp_path):
    monkeypatch.setenv("BAYAN_ENV", "test")
    monkeypatch.setenv("BAYAN_ONBOARDING_STATE_BACKEND", "memory")
    monkeypatch.delenv("BAYAN_ONBOARDING_USE_PGVECTOR", raising=False)
    monkeypatch.setenv("BAYAN_SQLITE_ROOT", str(tmp_path))

    db_path = tmp_path / "uni_cards.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE students (id INTEGER PRIMARY KEY, full_name TEXT, status TEXT)")
    conn.execute("CREATE TABLE courses (id INTEGER PRIMARY KEY, title TEXT)")
    conn.execute(
        "CREATE TABLE enrollments ("
        "id INTEGER PRIMARY KEY, "
        "student_id INTEGER REFERENCES students(id), "
        "course_id INTEGER REFERENCES courses(id))"
    )
    conn.execute("CREATE TABLE temp_legacy_table (id INTEGER PRIMARY KEY, note TEXT)")
    conn.execute("INSERT INTO students VALUES (1, 'أحمد', 'active')")
    conn.execute("INSERT INTO courses VALUES (1, 'تقنية معلومات')")
    conn.execute("INSERT INTO enrollments VALUES (1, 1, 1)")
    conn.execute("INSERT INTO temp_legacy_table VALUES (1, 'old')")
    conn.commit()
    conn.close()

    orig_auth = getattr(app.state, "auth_service", None)
    orig_ob = getattr(app.state, "onboarding_workflow_service", None)
    orig_br = getattr(app.state, "onboarding_semantic_bridge", None)
    orig_gw = getattr(app.state, "onboarding_ai_gateway", None)

    auth_svc = AuthService(repository=InMemoryAuthRepository())
    app.state.auth_service = auth_svc
    app.state.onboarding_workflow_service = None
    app.state.onboarding_semantic_bridge = None
    app.state.onboarding_ai_gateway = None

    try:
        with TestClient(app) as client:
            auth_svc.provision_institution_admin(
                tenant_id="cards-uni",
                email="it-cards@uni.edu",
                display_name="مسؤول الفهرسة",
                password="StrongPassword!123",
            )
            login_res = client.post(
                "/api/v1/auth/login",
                json={"email": "it-cards@uni.edu", "password": "StrongPassword!123"},
            )
            assert login_res.status_code == 200, login_res.text
            token = login_res.json().get("token") or login_res.json().get("access_token")
            headers = {"Authorization": f"Bearer {token}"}

            boot = client.post("/api/v1/onboarding/bootstrap-current", headers=headers, json={})
            assert boot.status_code == 200, boot.text
            org_id = boot.json()["organization_id"]
            org_headers = {**headers, "X-Bayan-Tenant-ID": org_id}

            add_src = client.post(
                f"/api/v1/onboarding/organizations/{org_id}/sources",
                headers=org_headers,
                json={
                    "name": "قاعدة الجامعة",
                    "engine": "sqlite",
                    "database": str(db_path),
                    "read_only": True,
                },
            )
            assert add_src.status_code == 200, add_src.text
            src_id = add_src.json()["data_sources"][-1]["id"]

            def _run_and_poll() -> dict:
                start_res = client.post(
                    f"/api/v1/onboarding/organizations/{org_id}/smart-index",
                    headers=org_headers,
                    json={"operator_name": "مسؤول الفهرسة", "source_ids": [src_id]},
                )
                assert start_res.status_code == 200, start_res.text
                deadline = time.time() + 15.0
                last_body: dict = {}
                while time.time() < deadline:
                    st_res = client.get(
                        f"/api/v1/onboarding/organizations/{org_id}/smart-index/status",
                        headers=org_headers,
                    )
                    assert st_res.status_code == 200, st_res.text
                    last_body = st_res.json()
                    if last_body["status"] in ("completed", "failed"):
                        return last_body
                    time.sleep(0.05)
                raise AssertionError(f"Smart index job timed out: {last_body}")

            # 1. First smart-index run indexes all 4 tables as compact Table Cards
            first = _run_and_poll()
            assert first["status"] == "completed", f"error={first.get('error')} body={first}"
            assert first["cards_indexed"] == 4
            card_names = {c["technical_name"] for c in first["cards"]}
            assert card_names == {"students", "courses", "enrollments", "temp_legacy_table"}

            # 2. Drop temp_legacy_table and re-run smart-index: stale card must be purged!
            conn = sqlite3.connect(db_path)
            conn.execute("DROP TABLE temp_legacy_table")
            conn.commit()
            conn.close()

            second = _run_and_poll()
            assert second["status"] == "completed", second
            assert second["cards_indexed"] == 3
            assert second["retired_cleaned"] >= 1
            card_names_after = {c["technical_name"] for c in second["cards"]}
            assert card_names_after == {"students", "courses", "enrollments"}
            assert "temp_legacy_table" not in card_names_after
    finally:
        app.state.auth_service = orig_auth
        app.state.onboarding_workflow_service = orig_ob
        app.state.onboarding_semantic_bridge = orig_br
        app.state.onboarding_ai_gateway = orig_gw
