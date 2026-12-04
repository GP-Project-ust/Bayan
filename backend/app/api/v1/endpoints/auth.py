"""نقاط نهاية المصادقة الحقيقية — /api/v1/auth (دخول، جلسة، خروج، كلمة مرور).

التصميم: النقاط لا تعرف شيئاً عن التخزين — كل شيء عبر AuthService الموحد.
الـ middleware في main.py يحقن request.state.principal من نفس الخدمة،
فتمشي مسارات التهيئة المحمية (عقد governance) ونقاط /auth من مصدر واحد.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.services.auth import AuthenticationError, AuthService, create_auth_service

router = APIRouter(prefix="/auth", tags=["المصادقة"])


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=160)
    password: str = Field(min_length=1, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)


def _get_auth_service(request: Request) -> AuthService:
    """خدمة مصادقة واحدة مشتركة لكل دورة حياة التطبيق (تُبنى مرة واحدة)."""
    service = getattr(request.app.state, "auth_service", None)
    if not isinstance(service, AuthService):
        service = create_auth_service()
        request.app.state.auth_service = service
    return service


def _bearer_token(request: Request) -> str:
    header = (request.headers.get("authorization") or "").strip()
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return ""


def _require_principal(request: Request):
    """الرفض الافتراضي: بلا توكن صالح = 401 بنفس شكل حوكمة التهيئة."""
    token = _bearer_token(request)
    principal = _get_auth_service(request).validate_token(token) if token else None
    if principal is None:
        raise HTTPException(
            status_code=401,
            detail={"code": "identity_required", "message": "المصادقة مطلوبة."},
        )
    request.state.principal = principal
    return principal


def _principal_payload(principal) -> dict:
    return {
        "user_id": principal.user_id,
        "tenant_id": principal.tenant_id,
        "display_name": principal.display_name,
        "roles": sorted(principal.roles),
        "permissions": sorted(principal.permissions),
        "membership_id": principal.membership_id,
        "session_id": principal.session_id,
    }


@router.post("/login")
def login(payload: LoginRequest, request: Request) -> dict:
    try:
        result = _get_auth_service(request).login(
            email=payload.email, password=payload.password
        )
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=401,
            detail={"code": "invalid_credentials", "message": exc.message},
        ) from exc
    return {
        "token": result["token"],
        "token_type": result["token_type"],
        "expires_at": result["expires_at"].isoformat(),
        "user": result["user"],
        "principal": _principal_payload(result["principal"]),
    }


@router.get("/me")
def me(request: Request) -> dict:
    principal = _require_principal(request)
    return {"principal": _principal_payload(principal)}


@router.post("/logout")
def logout(request: Request) -> dict:
    principal = _require_principal(request)
    token = _bearer_token(request)
    revoked = _get_auth_service(request).logout(token)
    return {"revoked": revoked, "user_id": principal.user_id}


@router.post("/change-password")
def change_password(payload: ChangePasswordRequest, request: Request) -> dict:
    principal = _require_principal(request)
    try:
        _get_auth_service(request).change_password(
            principal=principal,
            current_password=payload.current_password,
            new_password=payload.new_password,
        )
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=401,
            detail={"code": "password_rejected", "message": exc.message},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "weak_password", "message": str(exc)},
        ) from exc
    return {"changed": True, "user_id": principal.user_id}
