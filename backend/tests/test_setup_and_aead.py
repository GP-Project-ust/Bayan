"""اختبارات التشفير AEAD ومعالج التهيئة الأولية للنسخة المؤسسية الواحدة (Sprint 4)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.crypto import (
    CryptoError,
    build_aad,
    decrypt_secret,
    encrypt_secret,
    mask_secret,
)
from app.main import app
from app.services.ai_settings.tenant_service import clear_tenant_keys
from app.services.auth import AuthService, InMemoryAuthRepository
from app.services.setup import InMemorySetupRepository, SetupService


def _isolated_client(monkeypatch, *, setup_token: str = ""):
    clear_tenant_keys()
    auth_repo = InMemoryAuthRepository()
    auth_service = AuthService(repository=auth_repo)
    setup_repo = InMemorySetupRepository()
    setup_service = SetupService(repository=setup_repo)

    fake_settings = SimpleNamespace(
        llm_provider="mock",
        enable_playground=True,
        database_url="postgresql://bayan:bayan@localhost:5432/bayan",
        bayan_master_key="0" * 64,
        setup_token=setup_token,
        admin_tenant_id="inst-single",
        odoo_database_url="postgresql://bayan_reader:@localhost:5433/university",
        odoo_db_dsn="",
        odoo_db_password="",
    )
    monkeypatch.setattr("app.services.setup.service.get_settings", lambda: fake_settings)
    monkeypatch.setattr("app.core.crypto.get_settings", lambda: fake_settings)
    monkeypatch.setattr("app.services.ai_settings.service._repository", lambda: None)

    app.state.auth_service = auth_service
    app.state.setup_service = setup_service
    return TestClient(app), setup_service, setup_repo


# ---------------------------------------------------------------------------
# 1. اختبارات التشفير AEAD (AES-256-GCM)
# ---------------------------------------------------------------------------


def test_aead_roundtrip_and_aad_binding():
    key = "a" * 64
    aad_a = build_aad(tenant_id="tenant-a", purpose="db_password")
    aad_b = build_aad(tenant_id="tenant-b", purpose="db_password")

    token = encrypt_secret("S3cr3t!Pass", aad=aad_a, master_key=key)
    assert token.startswith("v1:")
    assert "S3cr3t" not in token
    assert decrypt_secret(token, aad=aad_a, master_key=key) == "S3cr3t!Pass"

    # نقل النص المشفّر لمستأجر آخر يجب أن يفشل
    with pytest.raises(CryptoError):
        decrypt_secret(token, aad=aad_b, master_key=key)

    # العبث بأي حرف في النص المشفّر يجب أن يفشل
    tampered = token[:-2] + ("AA" if not token.endswith("AA") else "BB")
    with pytest.raises(CryptoError):
        decrypt_secret(tampered, aad=aad_a, master_key=key)


def test_mask_secret_never_exposes_short_values():
    assert mask_secret("") == ""
    assert mask_secret("1234") == "••••"
    assert mask_secret("my-secret-9876") == "••••9876"


# ---------------------------------------------------------------------------
# 2. اختبارات بوابة /api/v1/setup/* وتأمين الـ Bootstrap
# ---------------------------------------------------------------------------


def test_fresh_instance_full_setup_flow_and_lockout(monkeypatch):
    client, setup_service, setup_repo = _isolated_client(monkeypatch, setup_token="init-secret-123")

    # 1) الحالة الابتدائية لنسخة فارغة
    st = client.get("/api/v1/setup/status")
    assert st.status_code == 200
    body = st.json()
    assert body["initialized"] is False
    assert body["setup_completed"] is False
    assert body["requires_setup_token"] is True

    # 2) رفض رمز تهيئة خاطئ بـ 403
    bad = client.post(
        "/api/v1/setup/owner",
        json={
            "display_name": "مسؤول IT",
            "email": "it@ust.edu",
            "password": "StrongPassword!2026",
            "setup_token": "wrong-token",
        },
    )
    assert bad.status_code == 403

    # 3) إنشاء أول حساب مالك بنجاح + تسجيل دخول فوري
    ok = client.post(
        "/api/v1/setup/owner",
        json={
            "display_name": "أحمد المتوكل",
            "email": "it@ust.edu",
            "password": "StrongPassword!2026",
            "setup_token": "init-secret-123",
        },
    )
    assert ok.status_code == 201
    owner_data = ok.json()
    token = owner_data["token"]
    assert token
    assert set(owner_data["user"]["roles"]) & {"owner", "admin"}
    headers = {"Authorization": f"Bearer {token}"}

    # 4) محاولة إنشاء مالك ثانٍ تُرفض بـ 403 (قفل الـ Bootstrap)
    second = client.post(
        "/api/v1/setup/owner",
        json={
            "display_name": "متسلل",
            "email": "attacker@evil.com",
            "password": "StrongPassword!2026",
            "setup_token": "init-secret-123",
        },
    )
    assert second.status_code == 403

    # 5) حفظ هوية المؤسسة وتوليد مسودة توجيهات الوكلاء
    inst = client.put(
        "/api/v1/setup/institution",
        headers=headers,
        json={
            "institution_name": "جامعة العلوم والتكنولوجيا",
            "institution_type": "university",
            "institution_description": "جامعة يمنية رائدة في الهندسة والطب والحوسبة.",
        },
    )
    assert inst.status_code == 200
    inst_body = inst.json()
    assert inst_body["status"]["institution_name"] == "جامعة العلوم والتكنولوجيا"
    assert "جامعة العلوم والتكنولوجيا" in inst_body["generated_instructions"]

    # 6) حفظ اتصال قاعدة البيانات المشفّر بـ AEAD (بدون إرجاع كلمة المرور)
    db_res = client.put(
        "/api/v1/setup/database",
        headers=headers,
        json={
            "host": "pg.ust.internal",
            "port": 5432,
            "database": "odoo_ust",
            "username": "bayan_ro",
            "password": "UltraSecretDbPassword!",
            "sslmode": "require",
            "allowed_views": ["v_student_profile"],
        },
    )
    assert db_res.status_code == 200
    db_view = db_res.json()
    assert db_view["configured"] is True
    assert db_view["has_password"] is True
    assert "UltraSecretDbPassword" not in str(db_view)

    # التحقق من أن المخزن يحفظ نصاً مشفّراً v1:... وليس كلمة المرور الصريحة
    raw_stored = setup_repo.load()
    assert raw_stored["db_password_enc"].startswith("v1:")
    assert "UltraSecretDbPassword" not in raw_stored["db_password_enc"]

    # والتحقق من أن resolve_active_database_url يفك التشفير بدقة
    resolved_dsn = setup_service.resolve_active_database_url(tenant_id="inst-single")
    assert "pg.ust.internal:5432/odoo_ust" in resolved_dsn
    assert "UltraSecretDbPassword" in resolved_dsn
    assert "sslmode=require" in resolved_dsn

    # 7) إغلاق التهيئة الأولية نهائياً
    done = client.post("/api/v1/setup/complete", headers=headers)
    assert done.status_code == 200
    assert done.json()["setup_completed"] is True

    final_st = client.get("/api/v1/setup/status").json()
    assert final_st["setup_completed"] is True
    assert final_st["db_configured"] is True
    assert "UltraSecretDbPassword" not in str(final_st)


def test_setup_database_accepts_neon_dsn_and_encrypts_password(monkeypatch):
    """لصق رابط PostgreSQL/Neon DSN كامل يستخرج كلمة المرور ويشفّرها بـ AEAD."""
    client, setup_service, setup_repo = _isolated_client(monkeypatch)
    owner = client.post(
        "/api/v1/setup/owner",
        json={
            "display_name": "مسؤول التقنية",
            "email": "admin@college.edu",
            "password": "StrongPassword!2026",
        },
    )
    assert owner.status_code == 201
    headers = {"Authorization": f"Bearer {owner.json()['token']}"}

    # إعداد نموذج محلي (Ollama) أثناء التهيئة
    ai_res = client.put(
        "/api/v1/setup/ai",
        headers=headers,
        json={
            "llm_provider": "ollama",
            "llm_model": "qwen2.5:14b",
            "ollama_base_url": "http://localhost:11434",
        },
    )
    assert ai_res.status_code == 200
    assert ai_res.json()["setup"]["ai_configured"] is True

    # ربط قاعدة بيانات عامة عبر لصق رابط Neon DSN مباشر
    dsn = "postgresql://bayan_ro:NeonPass!99@ep-square-123.us-east-2.aws.neon.tech:5432/college_db?sslmode=require"
    db_res = client.put("/api/v1/setup/database", headers=headers, json={"dsn": dsn})
    assert db_res.status_code == 200
    view = db_res.json()
    assert view["host"] == "ep-square-123.us-east-2.aws.neon.tech"
    assert view["database"] == "college_db"
    assert view["username"] == "bayan_ro"
    assert view["sslmode"] == "require"
    assert "NeonPass" not in str(view)

    stored = setup_repo.load()
    assert stored["db_password_enc"].startswith("v1:")
    assert "NeonPass" not in stored["db_password_enc"]

    resolved = setup_service.resolve_active_database_url(tenant_id="inst-single")
    assert "ep-square-123.us-east-2.aws.neon.tech:5432/college_db" in resolved
    assert "sslmode=require" in resolved
