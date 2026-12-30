"""اختبارات بوابة إعدادات الذكاء الموحّد (‎/api/v1/ai/settings — ADR-008).

التغطية: العرض العام بلا أسرار، حماية التعديل بدور مدير المنصة، التحقق
الصارم قبل الحفظ، والتطبيق الفوري بعد الحفظ الناجح.
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.endpoints import ai_settings
from app.core.config import get_settings
from app.services.ai_settings import service as ai_service
from app.services.auth import AuthService, InMemoryAuthRepository

BASE = "/api/v1/ai/settings"


class _RolePinningAuthRepository(InMemoryAuthRepository):
    """مستودع الذاكرة يمنح الجميع platform_admin — نثبّت دور القارئ صراحةً."""

    def find_valid_session(self, token):
        session = super().find_valid_session(token)
        if session and session["email"] == "viewer@example.test":
            return {**session, "roles": ["onboarding_operator"]}
        return session


@pytest.fixture()
def ai_settings_api(monkeypatch, pg_dsn):
    monkeypatch.setattr(
        ai_service,
        "_repository",
        lambda: ai_service.AISettingsRepository(pg_dsn),
    )
    auth_repository = _RolePinningAuthRepository()
    admin = auth_repository.create_user(
        email="admin@example.test",
        password_hash="unused",
        display_name="admin",
        tenant_id="university-demo",
    )
    viewer = auth_repository.create_user(
        email="viewer@example.test",
        password_hash="unused",
        display_name="viewer",
        tenant_id="university-demo",
    )
    headers = {}
    for name, user in (("admin", admin), ("viewer", viewer)):
        session = auth_repository.create_session(
            user_id=user["user_id"],
            tenant_id="university-demo",
            ttl_minutes=30,
        )
        headers[name] = {"Authorization": f"Bearer {session['token']}"}

    app = FastAPI()
    app.state.auth_service = AuthService(repository=auth_repository)
    app.include_router(ai_settings.router, prefix="/api/v1")
    with TestClient(app) as client:
        yield client, headers

    ai_service.reset_runtime_overrides()


def test_view_requires_auth_and_carries_no_secrets(ai_settings_api):
    client, headers = ai_settings_api
    assert client.get(BASE).status_code == 401
    response = client.get(BASE, headers=headers["viewer"])
    assert response.status_code == 200
    body = response.json()
    assert body["llm_provider"] == "mock"
    assert body["can_persist"] is True
    assert "supported_providers" in body and "provider_embedding_defaults" in body
    # المفتاح نفسه لا يُعاد؛ يجوز إرجاع علم وجوده دون كشف القيمة.
    assert "api_key_configured" in body
    assert "gemini_configured" in body
    assert "api_key\":\"" not in response.text.lower()


def test_update_requires_authentication_and_platform_admin_role(ai_settings_api):
    client, headers = ai_settings_api
    anonymous = client.put(BASE, json={"llm_model": "x"})
    assert anonymous.status_code == 401

    viewer = client.put(BASE, json={"llm_model": "x"}, headers=headers["viewer"])
    assert viewer.status_code == 403


def test_update_validates_and_applies_and_persists(ai_settings_api):
    client, headers = ai_settings_api
    settings = get_settings()

    # قيمة غير صالحة تُرفض 422 دون أي تغيير
    invalid = client.put(
        BASE, json={"llm_provider": "anthropic"}, headers=headers["admin"]
    )
    assert invalid.status_code == 422

    invalid_dims = client.put(
        BASE, json={"embedding_dimensions": 8}, headers=headers["admin"]
    )
    assert invalid_dims.status_code == 422
    assert settings.embedding_dimensions == 1024

    # تحديث صالح يُطبَّق فوراً ويُحفظ مع هويته
    valid = client.put(
        BASE,
        json={"llm_model": "qwen2.5:7b", "rag_score_threshold": 0.5},
        headers=headers["admin"],
    )
    assert valid.status_code == 200
    body = valid.json()
    assert body["llm_model"] == "qwen2.5:7b"
    assert body["updated_by"]  # هوية المُحدِّث محفوظة (audit_actor)
    assert settings.llm_model == "qwen2.5:7b"
    assert settings.rag_score_threshold == 0.5

    # التطبيق يعمم العرض العام
    assert client.get(BASE).json()["llm_model"] == "qwen2.5:7b"


def test_embedding_identity_change_requires_reindex_warning(ai_settings_api):
    client, headers = ai_settings_api
    response = client.put(
        BASE,
        json={"embedding_dimensions": 768},
        headers=headers["admin"],
    )
    assert response.status_code == 200
    assert response.json()["reindex_required"] is True


def test_connection_test_admin_only_and_reports_checks(ai_settings_api, monkeypatch):
    client, headers = ai_settings_api
    assert client.post(f"{BASE}/test").status_code == 401
    assert client.post(f"{BASE}/test", headers=headers["viewer"]).status_code == 403

    # مزوّد mock: كل الفحوص ناجحة دائماً — بلا أي سر في النتيجة
    result = client.post(f"{BASE}/test", headers=headers["admin"])
    assert result.status_code == 200
    body = result.json()
    assert body["all_ok"] is True
    assert {check["name"] for check in body["checks"]} >= {"mock", "embedding"}


def test_gemini_configuration_accepts_key_without_persisting_secret(ai_settings_api, monkeypatch):
    client, headers = ai_settings_api
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    missing = client.put("%s/gemini" % BASE, headers=headers["admin"], json={})
    assert missing.status_code == 422

    secret = "AIzaSy-test-key-not-persisted"
    configured = client.put(
        "%s/gemini" % BASE,
        headers=headers["admin"],
        json={"api_key": secret, "llm_model": "gemini-2.5-flash"},
    )
    assert configured.status_code == 200
    body = configured.json()
    assert body["llm_provider"] == "gemini"
    assert body["gemini_configured"] is True
    assert secret not in configured.text
    assert secret not in body.get("updated_by", "")

    ai_service.clear_runtime_gemini_key()
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
