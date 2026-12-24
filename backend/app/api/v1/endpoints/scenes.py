"""بوابة المشاهد الدلالية المعتمدة والمتاحة للمستخدم داخل مؤسسته."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.v1.endpoints.auth import _get_auth_service, _require_principal
from app.services.auth.tenant_scope import TenantContext
from app.services.onboarding.governance.identity import AuthorizationError, Principal
from app.services.scenes import list_available_scenes

router = APIRouter(prefix="/scenes", tags=["المشاهد الدلالية"])

PrincipalDep = Annotated[Principal, Depends(_require_principal)]


@router.get("")
def get_available_scenes(request: Request, principal: PrincipalDep) -> list[dict[str, Any]]:
    """إرجاع المشاهد المعتمدة التي تستطيع العضوية الحالية العمل عليها."""
    try:
        auth_service = _get_auth_service(request)
        grants = auth_service.restricted_grants()
        context = TenantContext.from_principal(principal)
        return list_available_scenes(
            principal,
            context=context,
            grant_store=grants,
        )
    except AuthorizationError as exc:
        status = 401 if exc.code == "identity_required" else 403
        raise HTTPException(
            status_code=status,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
