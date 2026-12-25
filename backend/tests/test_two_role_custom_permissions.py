"""اختبارات نظام الدورين (admin + user) والصلاحيات المخصصة لكل مستخدم."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.auth.repository import InMemoryAuthRepository
from app.services.auth.roles import (
    DEFAULT_USER_PERMISSIONS,
    PERMISSION_CHAT_USE,
    PERMISSION_DOCUMENTS_READ,
    PERMISSION_DOCUMENTS_UPLOAD,
    PERMISSION_MEMBERS_MANAGE,
    PERMISSION_REPORTS_CREATE,
    ROLE_ADMIN,
    ROLE_USER,
    USER_GRANTABLE_PERMISSIONS,
    resolve_membership_permissions,
    validate_user_permissions,
)
from app.services.auth.service import AuthService


def _build_client_with_admin() -> tuple[TestClient, str]:
    repo = InMemoryAuthRepository()
    auth = AuthService(repository=repo)
    auth.bootstrap_first_owner(
        tenant_id="tenant-uni",
        email="it@uni.edu",
        display_name="مسؤول تقنية المعلومات",
        password="AdminPassword123!",
    )
    login = auth.login(email="it@uni.edu", password="AdminPassword123!")
    app.state.auth_service = auth
    client = TestClient(app)
    return client, login["token"]


def test_validate_user_permissions_rejects_admin_permissions():
    assert validate_user_permissions(["chat.use", "reports.create"]) == (
        "chat.use",
        "reports.create",
    )
    with pytest.raises(ValueError):
        validate_user_permissions(["chat.use", PERMISSION_MEMBERS_MANAGE])
    with pytest.raises(ValueError):
        validate_user_permissions(["settings.manage"])
    with pytest.raises(ValueError):
        validate_user_permissions(["audit.read"])


def test_resolve_membership_permissions_for_user_and_admin():
    assert resolve_membership_permissions([ROLE_USER], None) == frozenset(
        DEFAULT_USER_PERMISSIONS
    )
    assert resolve_membership_permissions(
        [ROLE_USER], [PERMISSION_CHAT_USE, PERMISSION_DOCUMENTS_UPLOAD]
    ) == frozenset({PERMISSION_CHAT_USE, PERMISSION_DOCUMENTS_UPLOAD})
    admin_perms = resolve_membership_permissions([ROLE_ADMIN], None)
    assert PERMISSION_MEMBERS_MANAGE in admin_perms
    assert PERMISSION_CHAT_USE in admin_perms


def test_admin_creates_and_updates_user_with_custom_permissions():
    client, admin_token = _build_client_with_admin()
    headers = {"Authorization": f"Bearer {admin_token}"}

    # 1. Permissions catalog accessible to admin
    cat_res = client.get("/api/v1/users/permissions-catalog", headers=headers)
    assert cat_res.status_code == 200
    cat_ids = [item["id"] for item in cat_res.json()]
    assert cat_ids == list(USER_GRANTABLE_PERMISSIONS)

    # 2. Admin creates a regular user with restricted permissions
    create_res = client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "staff@uni.edu",
            "display_name": "موظف القبول",
            "password": "UserPassword123!",
            "role": "user",
            "permissions": [PERMISSION_CHAT_USE, PERMISSION_DOCUMENTS_READ],
            "allowed_views": [],
        },
    )
    assert create_res.status_code == 201, create_res.text
    member = create_res.json()
    assert member["role"] == "user"
    assert sorted(member["permissions"]) == sorted(
        [PERMISSION_CHAT_USE, PERMISSION_DOCUMENTS_READ]
    )

    # 3. User logs in and /auth/me reflects exact custom permissions
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": "staff@uni.edu", "password": "UserPassword123!"},
    )
    assert login_res.status_code == 200
    user_token = login_res.json()["token"]
    user_headers = {"Authorization": f"Bearer {user_token}"}

    me_res = client.get("/api/v1/auth/me", headers=user_headers)
    assert me_res.status_code == 200
    assert sorted(me_res.json()["principal"]["permissions"]) == sorted(
        [PERMISSION_CHAT_USE, PERMISSION_DOCUMENTS_READ]
    )

    # 4. User cannot access admin endpoints
    assert client.get("/api/v1/users", headers=user_headers).status_code == 403
    assert client.get("/api/v1/users/permissions-catalog", headers=user_headers).status_code == 403

    # 5. Admin updates user's custom permissions to add documents.upload & reports.create
    upd_res = client.patch(
        f"/api/v1/users/{member['user_id']}",
        headers=headers,
        json={
            "permissions": [
                PERMISSION_CHAT_USE,
                PERMISSION_DOCUMENTS_READ,
                PERMISSION_DOCUMENTS_UPLOAD,
                PERMISSION_REPORTS_CREATE,
            ]
        },
    )
    assert upd_res.status_code == 200, upd_res.text
    assert PERMISSION_DOCUMENTS_UPLOAD in upd_res.json()["permissions"]

    # Takes effect immediately on existing session!
    me_after = client.get("/api/v1/auth/me", headers=user_headers)
    assert me_after.status_code == 200
    assert PERMISSION_DOCUMENTS_UPLOAD in me_after.json()["principal"]["permissions"]
    assert PERMISSION_REPORTS_CREATE in me_after.json()["principal"]["permissions"]


def test_admin_cannot_grant_admin_permissions_to_user_role():
    client, admin_token = _build_client_with_admin()
    headers = {"Authorization": f"Bearer {admin_token}"}

    bad_res = client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "escalate@uni.edu",
            "display_name": "محاولة تصعيد",
            "password": "UserPassword123!",
            "role": "user",
            "permissions": [PERMISSION_CHAT_USE, PERMISSION_MEMBERS_MANAGE],
            "allowed_views": [],
        },
    )
    assert bad_res.status_code == 422


def test_it_admin_can_bootstrap_smart_onboarding_but_regular_user_is_denied(monkeypatch):
    from app.main import app
    from app.services.auth.members import MemberService
    from app.services.setup import InMemorySetupRepository, create_setup_service

    monkeypatch.setenv("ENABLE_PLAYGROUND", "true")
    auth_repo = InMemoryAuthRepository()
    auth_service = AuthService(repository=auth_repo)
    orig_auth = getattr(app.state, "auth_service", None)
    orig_mrepo = getattr(app.state, "member_repository", None)
    orig_msvc = getattr(app.state, "member_service", None)
    orig_setup = getattr(app.state, "setup_service", None)
    orig_ob = getattr(app.state, "onboarding_workflow_service", None)

    app.state.auth_service = auth_service
    app.state.member_repository = auth_repo
    app.state.member_service = MemberService(auth_repo)
    app.state.setup_service = create_setup_service(repository=InMemorySetupRepository())
    app.state.onboarding_workflow_service = None

    try:
        owner = auth_service.bootstrap_first_owner(
            tenant_id="uni-it-admin",
            email="it@uni.test",
            display_name="مسؤول تقنية المعلومات",
            password="StrongPassword#2026",
        )
        owner_headers = {"Authorization": f"Bearer {owner['token']}"}

        client = TestClient(app)
        res_boot = client.post("/api/v1/onboarding/bootstrap-current", headers=owner_headers)
        assert res_boot.status_code == 200, res_boot.text
        body = res_boot.json()
        assert body["organization_id"]
        assert body["organization"]["tenant_id"] == "uni-it-admin"

        # Regular user with chat-only permissions must be denied (403)
        res_u = client.post(
            "/api/v1/users",
            headers=owner_headers,
            json={
                "display_name": "مستخدم عادي",
                "email": "regular@uni.test",
                "password": "UserPassword#2026",
                "role": "user",
                "permissions": ["chat.use"],
                "allowed_views": [],
            },
        )
        assert res_u.status_code == 201
        user_login = client.post(
            "/api/v1/auth/login",
            json={"email": "regular@uni.test", "password": "UserPassword#2026"},
        ).json()
        user_headers = {"Authorization": f"Bearer {user_login['token']}"}
        res_denied = client.post("/api/v1/onboarding/bootstrap-current", headers=user_headers)
        assert res_denied.status_code == 403
    finally:
        app.state.auth_service = orig_auth
        app.state.member_repository = orig_mrepo
        app.state.member_service = orig_msvc
        app.state.setup_service = orig_setup
        app.state.onboarding_workflow_service = orig_ob
