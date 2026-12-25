"""اختبارات تحسينات التهيئة الذكية: البوابة الديناميكية، الجاهزية، والوضع التلقائي."""

from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from app.main import app
from app.services.ai_settings.runtime import RuntimeAIConfig, use_ai_config
from app.services.auth.repository import InMemoryAuthRepository
from app.services.auth.service import AuthService
from app.services.onboarding.semantics.ai_gateway import (
    OfficialLLMStructuredGateway,
    external_ai_enabled_by_default,
)
from app.services.onboarding.workflow.sync import get_activation_readiness


def test_ai_gateway_respects_tenant_runtime_ai_config(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    gateway = OfficialLLMStructuredGateway()

    cfg = RuntimeAIConfig(
        provider="openai",
        llm_model="google/gemini-2.5-flash",
        embedding_model="text-embedding-3-small",
        embedding_dimensions=1536,
        openai_base_url="https://openrouter.ai/api/v1",
        api_key="sk-test-tenant-override",
    )
    with use_ai_config(cfg):
        desc = gateway.describe_configuration()
        assert desc["provider"] == "openai"
        assert desc["model"] == "google/gemini-2.5-flash"
        assert desc["tenant_override_active"] is True
        assert external_ai_enabled_by_default() is True


def test_readiness_messages_not_phantom_when_discovery_not_run():
    class _StubService:
        def get_organization(self, org_id: str):
            return {
                "id": org_id,
                "status": "pending",
                "intake": {"approved": True},
                "data_sources": [{"id": "s1", "status": "connected"}],
                "discovery": {"status": "pending"},
                "physical_catalog": [],
                "domains": [],
                "concepts": [],
                "relationships": [],
                "escalations": [],
            }

    readiness = get_activation_readiness(_StubService(), "org-empty")
    assert readiness["ready"] is False
    by_code = {b["code"]: b["message"] for b in readiness["blockers"]}
    assert "domains_pending" in by_code
    assert "1 نطاقات" not in by_code["domains_pending"]
    assert "concepts_pending" in by_code
    assert "1 مفاهيم" not in by_code["concepts_pending"]


def test_auto_analyze_and_auto_activate_end_to_end(monkeypatch, tmp_path):
    monkeypatch.setenv("BAYAN_ENV", "test")
    monkeypatch.setenv("BAYAN_ONBOARDING_STATE_BACKEND", "memory")
    monkeypatch.delenv("BAYAN_ONBOARDING_USE_PGVECTOR", raising=False)
    monkeypatch.setenv("BAYAN_SQLITE_ROOT", str(tmp_path))

    db_path = tmp_path / "uni_auto.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE students (id INTEGER PRIMARY KEY, full_name TEXT, gpa REAL)"
    )
    conn.execute(
        "CREATE TABLE invoices ("
        "id INTEGER PRIMARY KEY, "
        "student_id INTEGER REFERENCES students(id), "
        "amount REAL)"
    )
    conn.execute(
        "CREATE VIEW v_students_invoices AS "
        "SELECT s.full_name, i.amount FROM students s "
        "LEFT JOIN invoices i ON s.id = i.student_id"
    )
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
                tenant_id="auto-uni",
                email="it-auto@uni.edu",
                display_name="مسؤول التقنية",
                password="StrongPassword!123",
            )
            login_res = client.post(
                "/api/v1/auth/login",
                json={"email": "it-auto@uni.edu", "password": "StrongPassword!123"},
            )
            assert login_res.status_code == 200, login_res.text
            token = (login_res.json().get("token") or login_res.json().get("access_token"))
            headers = {"Authorization": f"Bearer {token}"}

            # 1. إنشاء/ربط المؤسسة عبر bootstrap-current
            boot = client.post("/api/v1/onboarding/bootstrap-current", headers=headers, json={})
            assert boot.status_code == 200, boot.text
            org_id = boot.json()["organization_id"]
            org_headers = {**headers, "X-Bayan-Tenant-ID": org_id}

            # 2. إضافة مصدر SQLite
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
            sqlite_src_id = add_src.json()["data_sources"][-1]["id"]

            # 3. تشغيل الفحص والاكتشاف والتحليل بضغطة واحدة (auto-analyze)
            analyze_res = client.post(
                f"/api/v1/onboarding/organizations/{org_id}/auto-analyze",
                headers=org_headers,
                json={
                    "operator_name": "مسؤول التقنية",
                    "use_ai": False,
                    "source_ids": [sqlite_src_id],
                },
            )
            assert analyze_res.status_code == 200, analyze_res.text
            body = analyze_res.json()
            assert len(body["organization"]["physical_catalog"]) == 3
            assert len(body["organization"]["domains"]) >= 1
            assert len(body["organization"]["concepts"]) >= 2
            assert len(body["steps"]) >= 5

            # 4. الاعتماد والتفعيل بضغطة واحدة (auto-activate)
            act_res = client.post(
                f"/api/v1/onboarding/organizations/{org_id}/auto-activate",
                headers=org_headers,
                json={"operator_name": "مسؤول التقنية"},
            )
            assert act_res.status_code == 200, act_res.text
            act_body = act_res.json()
            assert act_body["organization"]["status"] == "active"
            assert act_body["catalog_count"] >= 1

            # 5. التحقق من البحث الدلالي بعد التفعيل
            search_res = client.get(
                f"/api/v1/onboarding/organizations/{org_id}/semantic-search",
                headers=org_headers,
                params={"q": "الطلاب"},
            )
            assert search_res.status_code == 200, search_res.text
            assert len(search_res.json()) >= 1
    finally:
        app.state.auth_service = orig_auth
        app.state.onboarding_workflow_service = orig_ob
        app.state.onboarding_semantic_bridge = orig_br
        app.state.onboarding_ai_gateway = orig_gw
