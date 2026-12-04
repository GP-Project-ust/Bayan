"""اختبارات المصادقة الحقيقية — الجلسات وبناء الهوية والفشل المغلق.

تغطي: تجزئة PBKDF2، دورة الدخول/الجلسة/الخروج، تغيير كلمة المرور،
حقن الهوية عبر middleware وأثرها على مسارات التهيئة المحمية (عقد
governance: بلا توكن صالح = 401 كما صُمم — بلا هويات وهمية).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.auth import (
    AuthenticationError,
    AuthService,
    InMemoryAuthRepository,
    hash_password,
    resolve_permissions,
    verify_password,
)
from app.services.onboarding.governance.identity import Principal

EMAIL = "bayan@admin.com"
PASSWORD = "Ahmed1234"
NEW_PASSWORD = "Secure4567"


def _service() -> AuthService:
    repository = InMemoryAuthRepository()
    repository.create_user(
        email=EMAIL,
        password_hash=hash_password(PASSWORD),
        display_name="مدير منصة بيان",
        tenant_id="test-tenant",
    )
    return AuthService(repository=repository, session_ttl_minutes=60)


def _client(service: AuthService) -> TestClient:
    app = create_app()
    app.state.auth_service = service
    return TestClient(app)


# ----------------------------------------------------------------- التجزئة

def test_password_hash_roundtrip_and_wrong_password() -> None:
    stored = hash_password(PASSWORD)
    assert stored.startswith("pbkdf2_sha256$")
    assert verify_password(PASSWORD, stored)
    assert not verify_password("wrong-password", stored)
    assert not verify_password(PASSWORD, "not-a-valid-format")


def test_password_policy_rejects_weak_passwords() -> None:
    from app.services.auth.passwords import validate_password_policy

    with pytest.raises(ValueError):
        validate_password_policy("short1")  # أقصر من 8
    with pytest.raises(ValueError):
        validate_password_policy("1234567890")  # بلا حروف
    with pytest.raises(ValueError):
        validate_password_policy("abcdefghij")  # بلا أرقام
    validate_password_policy(PASSWORD)


def test_hash_is_salted_unique_per_call() -> None:
    assert hash_password(PASSWORD) != hash_password(PASSWORD)


# -------------------------------------------------------------------- الدخول

def test_login_returns_token_and_principal() -> None:
    service = _service()
    result = service.login(email=EMAIL, password=PASSWORD)
    assert result["token"]
    principal = result["principal"]
    assert isinstance(principal, Principal)
    assert principal.user_id
    assert principal.tenant_id == "test-tenant"
    assert "onboarding.admin" in principal.permissions
    assert principal.membership_id and principal.session_id


def test_login_wrong_password_and_unknown_email_unified_error() -> None:
    service = _service()
    with pytest.raises(AuthenticationError) as wrong:
        service.login(email=EMAIL, password="not-the-password")
    with pytest.raises(AuthenticationError) as unknown:
        service.login(email="ghost@nowhere.com", password=PASSWORD)
    assert wrong.value.message == unknown.value.message  # رد موحد لا يكشف السبب


# --------------------------------------------------------------- نقاط الـ API

def test_auth_me_requires_valid_token() -> None:
    with _client(_service()) as client:
        assert client.get("/api/v1/auth/me").status_code == 401
        assert (
            client.get(
                "/api/v1/auth/me", headers={"Authorization": "Bearer garbage.token"}
            ).status_code
            == 401
        )


def test_auth_login_logout_me_flow() -> None:
    with _client(_service()) as client:
        response = client.post(
            "/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD}
        )
        assert response.status_code == 200
        token = response.json()["token"]
        assert response.json()["principal"]["permissions"]

        me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200
        assert me.json()["principal"]["user_id"]

        out = client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {token}"})
        assert out.status_code == 200
        assert out.json()["revoked"] is True

        after = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert after.status_code == 401  # الجلسة أُبطلت فعلاً


def test_auth_change_password_revokes_other_sessions() -> None:
    service = _service()
    first = service.login(email=EMAIL, password=PASSWORD)
    second = service.login(email=EMAIL, password=PASSWORD)
    principal = service.validate_token(second["token"])
    assert principal is not None
    service.change_password(
        principal=principal, current_password=PASSWORD, new_password=NEW_PASSWORD
    )
    # الجلسة الحالية تبقى صالحة؛ الجلسات الأخرى أُبطلت
    assert service.validate_token(second["token"]) is not None
    assert service.validate_token(first["token"]) is None
    # كلمة المرور الجديدة تعمل والقديمة مرفوضة
    assert service.login(email=EMAIL, password=NEW_PASSWORD)["token"]
    with pytest.raises(AuthenticationError):
        service.login(email=EMAIL, password=PASSWORD)


# ------------------------------------- الفشل المغلق على مسارات التهيئة

def test_onboarding_still_fail_closed_without_token() -> None:
    with _client(_service()) as client:
        response = client.get(
            "/api/v1/onboarding/readiness",
            headers={"X-Bayan-Tenant-ID": "test-tenant"},
        )
        assert response.status_code == 401
        assert response.json()["detail"]["code"] == "identity_required"


def test_middleware_injects_real_identity_into_onboarding() -> None:
    service = _service()
    token = service.login(email=EMAIL, password=PASSWORD)["token"]
    with _client(service) as client:
        response = client.get(
            "/api/v1/onboarding/readiness",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "ready"


def test_role_permissions_mapping() -> None:
    assert "onboarding.admin" in resolve_permissions(["platform_admin"])
    assert "onboarding.admin" not in resolve_permissions(["onboarding_operator"])
    assert "onboarding.catalog.read" in resolve_permissions(["onboarding_operator"])
    assert resolve_permissions(["ghost_role"]) == frozenset()
