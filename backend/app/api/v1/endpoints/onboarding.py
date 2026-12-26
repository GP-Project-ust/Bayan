"""نقاط نهاية API الرسمية لمسار التهيئة الذكية (المراحل 0–8) والفهرس الدلالي وكتالوج v2."""

from __future__ import annotations

import os
from dataclasses import asdict
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.api.v1.endpoints.auth import _get_auth_service
from app.core.config import get_settings
from app.services.auth.passwords import validate_password_policy
from app.services.onboarding.connectors import ConnectorSecurityError, DataSourceConnectionError
from app.services.onboarding.governance import (
    CATALOG_READ_PERMISSION,
    ONBOARDING_ADMIN_PERMISSION,
    ONBOARDING_RESET_PERMISSION,
    AuthorizationError,
    Principal,
    TenantPermissionAuthorizer,
    enforce_tenant_header,
    get_stage_reset_history,
    get_stage_reset_status,
    reset_stage,
)
from app.services.onboarding.indexing import (
    InMemorySemanticRepository,
    PgVectorSemanticRepository,
    SemanticIndexRepository,
)
from app.services.onboarding.persistence import create_state_repository
from app.services.onboarding.relationships import RelationshipValidationError
from app.services.onboarding.semantics import AIServiceError, OfficialLLMStructuredGateway
from app.services.onboarding.workflow import (
    OnboardingError,
    OnboardingWorkflowService,
    SemanticKnowledgeBridge,
    activate_organization,
    ai_activation_readiness,
    ai_changed_semantics,
    build_stage_manifest,
    decide_schema_change,
    get_activation_readiness,
    monitor_schema,
    start_async_monitoring,
    synchronize_semantic_catalog,
)
from app.services.scenes import list_organization_scenes

OrgId = str
MAX_ACTOR_LEN = 120


class _Req(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SourceInput(_Req):
    name: str = Field(min_length=2, max_length=120)
    engine: str = Field(default="postgresql", min_length=2, max_length=32)
    host: Optional[str] = Field(default="localhost", max_length=255)
    port: Optional[int] = Field(default=None, ge=0, le=65535)
    database: str = Field(min_length=1, max_length=500)
    schema_name: Optional[str] = Field(default=None, alias="schema", max_length=120)
    username: Optional[str] = Field(default="", max_length=120)
    read_only: bool = True
    ssl_mode: Optional[str] = Field(default=None, max_length=32)


class CreateOrganizationReq(_Req):
    id: Optional[str] = Field(default=None, min_length=3, max_length=64, pattern=r"^[A-Za-z0-9-]+$")
    tenant_id: Optional[str] = Field(default=None, min_length=3, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    sector: str = Field(default="", max_length=120)
    country: str = Field(default="YE", max_length=16)
    owner_name: str = Field(default="", max_length=120)
    owner_email: str = Field(default="", max_length=160)
    initial_admin_name: str = Field(default="", max_length=200)
    initial_admin_email: str = Field(min_length=3, max_length=160)
    initial_admin_password: Optional[SecretStr] = Field(default=None, min_length=8, max_length=128)
    reuse_existing_admin: bool = False
    goals: str = Field(default="", max_length=1200)
    operator_name: str = Field(default="مشغل التهيئة", min_length=2, max_length=MAX_ACTOR_LEN)
    initial_source: Optional[SourceInput] = None


class ActorReq(_Req):
    operator_name: str = Field(default="مشغل التهيئة", min_length=2, max_length=MAX_ACTOR_LEN)


class TestSourceReq(_Req):
    operator_name: str = Field(default="مشغل التهيئة", min_length=2, max_length=MAX_ACTOR_LEN)
    password: str = Field(default="", max_length=256)


class DiscoveryStartReq(_Req):
    operator_name: str = Field(default="مشغل التهيئة", min_length=2, max_length=MAX_ACTOR_LEN)
    passwords: Dict[str, str] = Field(default_factory=dict)
    source_ids: Optional[List[str]] = Field(default=None, max_length=50)
    generate_ai_proposals: bool = False
    approve_external_ai: bool = False


class AnalyzeAIReq(_Req):
    operator_name: str = Field(default="مشغل التهيئة", min_length=2, max_length=MAX_ACTOR_LEN)
    use_ai: bool = False
    approve_external_ai: bool = False
    regenerate: bool = False


class ReviewDecisionReq(_Req):
    decision: str = Field(min_length=2, max_length=32)
    operator_name: str = Field(default="مشغل التهيئة", min_length=2, max_length=MAX_ACTOR_LEN)
    name_ar: Optional[str] = Field(default=None, max_length=160)
    description: Optional[str] = Field(default=None, max_length=1200)
    synonyms: Optional[List[str]] = None
    synonyms_en: Optional[List[str]] = None
    semantic_type: Optional[str] = Field(default=None, max_length=64)
    classification: Optional[str] = Field(default=None, max_length=32)
    domain_id: Optional[str] = Field(default=None, max_length=64)
    note: str = Field(default="", max_length=1000)


class MoveTableReq(_Req):
    table_ref: str = Field(min_length=3, max_length=600)
    target_domain_id: str = Field(min_length=2, max_length=64)
    operator_name: str = Field(default="مشغل التهيئة", min_length=2, max_length=MAX_ACTOR_LEN)


class MergeDomainsReq(_Req):
    domain_ids: List[str] = Field(min_length=2, max_length=20)
    name_ar: str = Field(min_length=2, max_length=160)
    description: str = Field(default="", max_length=1200)
    operator_name: str = Field(default="مشغل التهيئة", min_length=2, max_length=MAX_ACTOR_LEN)


class ManualRelationshipReq(_Req):
    source_column_refs: List[str] = Field(min_length=1, max_length=12)
    target_column_refs: List[str] = Field(min_length=1, max_length=12)
    cardinality: str = Field(default="many_to_one", max_length=32)
    label: str = Field(min_length=2, max_length=240)
    rationale: str = Field(default="علاقة عمل معتمدة يدوياً.", max_length=1200)
    operator_name: str = Field(default="مشغل التهيئة", min_length=2, max_length=MAX_ACTOR_LEN)


class EditRelationshipReq(_Req):
    label: Optional[str] = Field(default=None, max_length=240)
    rationale: Optional[str] = Field(default=None, max_length=1200)
    cardinality: Optional[str] = Field(default=None, max_length=32)
    operator_name: str = Field(default="مشغل التهيئة", min_length=2, max_length=MAX_ACTOR_LEN)


class StageResetReq(_Req):
    operator_name: str = Field(default="مشغل التهيئة", min_length=2, max_length=MAX_ACTOR_LEN)
    reason: str = Field(default="", max_length=1000)
    confirm: bool = True


class ActivateReq(_Req):
    operator_name: str = Field(default="مشغل التهيئة", min_length=2, max_length=MAX_ACTOR_LEN)
    handover_note: str = Field(default="", max_length=1200)


class MonitorReq(_Req):
    operator_name: str = Field(default="مشغل التهيئة", min_length=2, max_length=MAX_ACTOR_LEN)
    passwords: Dict[str, str] = Field(default_factory=dict)
    source_ids: List[str] = Field(default_factory=list, max_length=100)


class SchemaChangeDecisionReq(_Req):
    decision: str = Field(min_length=2, max_length=32)
    operator_name: str = Field(default="مشغل التهيئة", min_length=2, max_length=MAX_ACTOR_LEN)
    note: str = Field(default="", max_length=1000)
    updated_label_ar: Optional[str] = Field(default=None, max_length=160)


class AutoAnalyzeReq(_Req):
    operator_name: str = Field(default="مشغل التهيئة", min_length=2, max_length=MAX_ACTOR_LEN)
    use_ai: bool = True
    passwords: Dict[str, str] = Field(default_factory=dict)
    source_ids: Optional[List[str]] = Field(default=None, max_length=50)


class AutoActivateReq(_Req):
    operator_name: str = Field(default="مشغل التهيئة", min_length=2, max_length=MAX_ACTOR_LEN)
    handover_note: str = Field(
        default="اعتماد تلقائي عبر مسار التهيئة الذكية المبسط وتفعيل فهرس pgvector.",
        max_length=1200,
    )


def _get_workflow_runtime(
    request: Request,
) -> tuple[OnboardingWorkflowService, SemanticKnowledgeBridge, OfficialLLMStructuredGateway]:
    service = getattr(request.app.state, "onboarding_workflow_service", None)
    bridge = getattr(request.app.state, "onboarding_semantic_bridge", None)
    gateway = getattr(request.app.state, "onboarding_ai_gateway", None)
    if service is not None and bridge is not None and gateway is not None:
        return service, bridge, gateway

    settings = get_settings()
    env_mode = os.getenv("BAYAN_ENV", "development").strip().lower()
    db_url = str(settings.database_url or "").strip()
    is_postgres_url = db_url.lower().startswith(("postgresql://", "postgres://", "postgresql+"))
    in_test_mode = env_mode == "test" or bool(os.getenv("PYTEST_CURRENT_TEST"))

    explicit_pgvector = os.getenv("BAYAN_ONBOARDING_USE_PGVECTOR", "").strip().lower()
    if explicit_pgvector in {"1", "true", "yes"}:
        use_pg_index = True
    elif explicit_pgvector in {"0", "false", "no"}:
        use_pg_index = False
    else:
        use_pg_index = env_mode == "production" or (is_postgres_url and not in_test_mode)

    index_repo: SemanticIndexRepository
    if use_pg_index:
        index_repo = PgVectorSemanticRepository(
            database_url=settings.database_url,
            dimensions=settings.embedding_dimensions,
        )
    else:
        index_repo = InMemorySemanticRepository()

    gateway = OfficialLLMStructuredGateway()
    bridge = SemanticKnowledgeBridge(repository=index_repo)
    explicit_state = os.getenv("BAYAN_ONBOARDING_STATE_BACKEND", "").strip().lower()
    if explicit_state:
        state_backend = explicit_state
    elif env_mode == "production" or (is_postgres_url and not in_test_mode):
        state_backend = "postgres"
    else:
        state_backend = "memory"
    repo = create_state_repository(backend=state_backend, database_url=settings.database_url)
    service = OnboardingWorkflowService(repository=repo, ai_gateway=gateway, bridge=bridge)

    request.app.state.onboarding_ai_gateway = gateway
    request.app.state.onboarding_semantic_bridge = bridge
    request.app.state.onboarding_workflow_service = service
    request.app.state.onboarding_state_backend = state_backend
    request.app.state.onboarding_use_pgvector = use_pg_index
    return service, bridge, gateway


def get_onboarding_principal(request: Request) -> Principal:
    """اقرأ هوية سبق أن تحقق منها middleware موثوق؛ لا تقرأها من الطلب."""
    principal = getattr(request.state, "principal", None)
    if not isinstance(principal, Principal):
        raise HTTPException(
            status_code=401,
            detail={"code": "identity_required", "message": "المصادقة مطلوبة."},
        )
    if not all(
        (
            principal.user_id,
            principal.tenant_id,
            principal.membership_id,
            principal.session_id,
        )
    ):
        raise HTTPException(
            status_code=401,
            detail={"code": "identity_required", "message": "هوية أو عضوية الجلسة غير مكتملة."},
        )
    request.state.onboarding_principal = principal
    return principal


def authorize_onboarding_request(
    request: Request,
    principal: Principal = Depends(get_onboarding_principal),
) -> None:
    """فرض صلاحية الخادم وعضوية المستأجر على كل مسارات onboarding."""
    path = request.url.path.rstrip("/")
    # Platform governance sees operational summaries, never institution content.
    # Check this before loading an organization to avoid existence disclosure.
    technical = principal.roles & {"platform_admin", "onboarding_operator"}
    if technical:
        overview = (
            request.method == "GET" and path in {
                "/api/v1/onboarding/readiness", "/api/v1/onboarding/organizations",
            }
        )
        provision = (
            request.method == "POST" and path == "/api/v1/onboarding/organizations"
            and principal.roles == frozenset({"platform_admin"})
        )
        platform_roles = (
            frozenset({"platform_admin"}),
            frozenset({"onboarding_operator"}),
        )
        if principal.roles not in platform_roles or not (overview or provision):
            raise HTTPException(status_code=403, detail={
                "code": "institution_scope_required",
                "message": "إدارة المنصة لا تمنح الوصول إلى محتوى المؤسسات أو مصادرها.",
            })
        return
    if request.method == "POST" and path == "/api/v1/onboarding/organizations":
        raise HTTPException(status_code=403, detail={
            "code": "platform_role_required", "message": "إنشاء المؤسسات متاح لمدير المنصة فقط.",
        })
    if request.method == "GET" and (
        path.endswith("/catalog") or path.endswith("/semantic-search")
    ):
        permissions = (CATALOG_READ_PERMISSION,)
    elif path.endswith("/reset"):
        permissions = (ONBOARDING_ADMIN_PERMISSION, ONBOARDING_RESET_PERMISSION)
    else:
        permissions = (ONBOARDING_ADMIN_PERMISSION,)

    organization_id = request.path_params.get("organization_id")
    if organization_id:
        service, _, _ = _get_workflow_runtime(request)
        try:
            organization = service.get_organization(organization_id)
        except OnboardingError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"code": exc.code, "message": exc.message},
            ) from exc
        tenant_id = str(organization.get("tenant_id") or organization["id"])
    else:
        tenant_id = principal.tenant_id

    authorizer = TenantPermissionAuthorizer()
    for permission in permissions:
        try:
            authorizer.require(principal, tenant_id, permission)
        except AuthorizationError as exc:
            raise HTTPException(
                status_code=403,
                detail={"code": exc.code, "message": exc.message},
            ) from exc


router = APIRouter(
    prefix="/onboarding",
    tags=["onboarding"],
    dependencies=[Depends(authorize_onboarding_request)],
)


def _request_principal(request: Request) -> Principal:
    principal = getattr(request.state, "onboarding_principal", None)
    if not isinstance(principal, Principal):
        raise HTTPException(status_code=401, detail={"code": "identity_required"})
    return principal


def _exec(fn: Callable[[], Any]) -> Any:
    try:
        return fn()
    except AuthorizationError as exc:
        status = 401 if exc.code in {"identity_required", "tenant_header_required"} else 403
        raise HTTPException(
            status_code=status,
            detail={"code": exc.code, "message": exc.message, "retryable": False},
        ) from exc
    except OnboardingError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message, "retryable": False},
        ) from exc
    except (ConnectorSecurityError, RelationshipValidationError, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error", "message": str(exc), "retryable": False},
        ) from exc
    except DataSourceConnectionError as exc:
        raise HTTPException(
            status_code=400 if not exc.retryable else 502,
            detail={"code": exc.code, "message": exc.message, "retryable": exc.retryable},
        ) from exc
    except AIServiceError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message, "retryable": exc.retryable},
        ) from exc
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "not_found", "message": str(exc), "retryable": False},
        ) from exc


def _with_tenant_ai(request: Request, fn: Callable[[], Any]) -> Any:
    """تنفيذ دالة ضمن إعدادات الذكاء الاصطناعي الديناميكية للمؤسسة (/setup / ai_settings)."""
    from app.services.ai_settings.runtime import use_ai_config
    from app.services.ai_settings.tenant_service import tenant_runtime_config

    principal = getattr(request.state, "onboarding_principal", None)
    effective = None
    if isinstance(principal, Principal) and principal.tenant_id:
        try:
            effective = tenant_runtime_config(principal.tenant_id)
        except Exception:
            effective = None
    with use_ai_config(effective):
        return fn()


@router.get("/readiness")
def system_readiness(request: Request) -> Dict[str, Any]:
    _, _, gateway = _get_workflow_runtime(request)
    settings = get_settings()

    def _build() -> Dict[str, Any]:
        ai_cfg = gateway.describe_configuration()
        return {
            "status": "ready",
            "env": os.getenv("BAYAN_ENV", "development"),
            "state_backend": getattr(request.app.state, "onboarding_state_backend", "memory"),
            "pgvector_enabled": bool(getattr(request.app.state, "onboarding_use_pgvector", False)),
            "ai_gateway": ai_cfg,
            "catalog_provider_active": os.getenv("CATALOG_PROVIDER", "legacy"),
            # المزوّد الموحّد (ADR-008): نفس LLM_PROVIDER يخدم الدردشة والتضمين
            "embedding_provider": ai_cfg.get("provider") or settings.llm_provider,
            "embedding_model": settings.effective_embedding_model,
        }

    return _with_tenant_ai(request, _build)


@router.get("/organizations")
def list_organizations(
    request: Request,
    include_archived: bool = Query(default=False),
) -> List[Dict[str, Any]]:
    service, _, _ = _get_workflow_runtime(request)
    principal = _request_principal(request)
    return _exec(
        lambda: [
            organization
            for organization in service.list_organizations(include_archived=include_archived)
            if principal.roles in (
                frozenset({"platform_admin"}), frozenset({"onboarding_operator"}),
            )
            or organization.get("tenant_id") == principal.tenant_id
        ]
    )




def _get_setup_service_for_onboarding(request: Request):
    from app.services.setup import create_setup_service

    svc = getattr(request.app.state, "setup_service", None)
    if svc is None:
        svc = create_setup_service()
        request.app.state.setup_service = svc
    return svc


def _resolve_setup_db_password_for_source(
    request: Request,
    principal: Principal,
    source: Dict[str, Any],
) -> str:
    """استرجاع كلمة مرور قاعدة البيانات المشفّرة من /setup عند تطابق المصدر مع إعدادات المؤسسة."""
    try:
        from urllib.parse import unquote, urlparse

        setup_service = _get_setup_service_for_onboarding(request)
        dsn = setup_service.resolve_active_database_url(tenant_id=principal.tenant_id)
        if not dsn:
            return ""
        parsed = urlparse(dsn)
        src_host = str(source.get("host") or "").strip().lower()
        src_db = str(source.get("database") or "").strip().lower()
        if (
            parsed.hostname
            and parsed.hostname.strip().lower() == src_host
            and parsed.path.lstrip("/").strip().lower() == src_db
            and parsed.password
        ):
            return unquote(parsed.password)
    except Exception:
        return ""
    return ""


def _resolve_source_passwords(
    request: Request,
    principal: Principal,
    service: OnboardingWorkflowService,
    organization_id: str,
    provided: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    """دمج كلمات المرور المرسلة مع كلمة مرور /setup المشفّرة تلقائياً لكل مصدر مطابق."""
    effective_passwords = dict(provided or {})
    try:
        org = service.get_organization(organization_id)
        for src in org.get("data_sources") or []:
            sid = str(src.get("id") or "")
            if sid and not str(effective_passwords.get(sid) or "").strip():
                resolved = _resolve_setup_db_password_for_source(request, principal, src)
                if resolved:
                    effective_passwords[sid] = resolved
    except Exception:
        pass
    return effective_passwords


@router.post("/bootstrap-current")
def bootstrap_current_institution_onboarding(request: Request) -> Dict[str, Any]:
    """تهيئة وربط مؤسسة مسؤول تقنية المعلومات الحالي وقاعدة بياناته المضافة في /setup تلقائياً."""
    service, _, _ = _get_workflow_runtime(request)
    principal = _request_principal(request)
    setup_service = _get_setup_service_for_onboarding(request)
    record = setup_service._safe_load() or {}

    tenant_id = principal.tenant_id
    operator = principal.audit_actor

    # 1. البحث عن مؤسسة قائمة لهذا المستأجر أو إنشاؤها
    existing = [
        org
        for org in service.list_organizations(include_archived=False)
        if str(org.get("tenant_id") or "") == tenant_id
    ]
    already_existed = bool(existing)
    if existing:
        org_id = str(existing[0]["id"])
        org_detail = _exec(lambda: service.get_organization(org_id))
    else:
        inst_name = str(record.get("institution_name") or "").strip() or f"مؤسسة {tenant_id}"
        inst_type = str(record.get("institution_type") or "university").strip()
        sector_map = {
            "university": "التعليم العالي",
            "college": "التعليم العالي",
            "institute": "التدريب والتعليم",
            "organization": "قطاع مؤسسي",
        }
        payload = {
            "name": inst_name,
            "tenant_id": tenant_id,
            "sector": sector_map.get(inst_type, inst_type),
            "country": "YE",
            "owner_name": principal.display_name or operator,
            "owner_email": getattr(principal, "email", "") or "",
            "goals": str(record.get("institution_description") or "").strip(),
            "operator_name": operator,
        }
        org_detail = _exec(lambda: service.create_organization(payload))
        org_id = str(org_detail["id"])
        try:
            org_detail = service.approve_intake(org_id, operator)
        except OnboardingError:
            pass

    # 2. ربط قاعدة البيانات المحفوظة في /setup تلقائياً كمصدر قراءة فقط إذا لم تكن مضافة بعد
    source_id: Optional[str] = None
    source_attached = False
    db_host = str(record.get("db_host") or "").strip()
    db_name = str(record.get("db_name") or "").strip()
    db_user = str(record.get("db_user") or "").strip()
    db_port = int(record.get("db_port") or 5432)
    db_sslmode = str(record.get("db_sslmode") or "prefer").strip()

    if record.get("db_configured") and db_host and db_name:
        sources = list(org_detail.get("data_sources") or [])
        matched = next(
            (
                s
                for s in sources
                if str(s.get("host") or "").strip().lower() == db_host.lower()
                and str(s.get("database") or "").strip().lower() == db_name.lower()
            ),
            None,
        )
        if matched:
            source_id = str(matched.get("id") or "")
        else:
            src_payload = {
                "name": f"قاعدة بيانات {db_name}",
                "engine": "postgresql",
                "host": db_host,
                "port": db_port,
                "database": db_name,
                "schema": "public",
                "username": db_user,
                "read_only": True,
                "ssl_mode": db_sslmode,
            }
            org_detail = _exec(lambda: service.add_data_source(org_id, src_payload))
            sources_after = list(org_detail.get("data_sources") or [])
            if sources_after:
                source_id = str(sources_after[-1].get("id") or "")
                source_attached = True

    return {
        "organization_id": org_id,
        "data_source_id": source_id,
        "already_existed": already_existed,
        "source_attached": source_attached,
        "organization": org_detail,
    }


@router.post("/organizations", status_code=201)
def create_organization(request: Request, req: CreateOrganizationReq) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    principal = _request_principal(request)
    if req.initial_source is not None:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "institution_scope_required",
                "message": "تُضاف المصادر بواسطة مسؤول المؤسسة فقط.",
            },
        )
    # A new institution has its own namespace. Never attach it to the platform tenant.
    if req.tenant_id == principal.tenant_id:
        raise HTTPException(status_code=422, detail={
            "code": "invalid_tenant", "message": "اختر نطاق المؤسسة وليس نطاق منصة التشغيل.",
        })
    auth_service = _get_auth_service(request)
    admin_email = req.initial_admin_email.strip().lower()
    existing_admin = auth_service.account_summary(admin_email)
    admin_password = (
        req.initial_admin_password.get_secret_value()
        if req.initial_admin_password is not None else ""
    )
    if req.reuse_existing_admin:
        if (
            existing_admin is None
            or not existing_admin["is_active"]
            or existing_admin["tenant_id"] != req.tenant_id
            or existing_admin["roles"] != ["admin"]
        ):
            raise HTTPException(status_code=409, detail={
                "code": "existing_admin_scope_mismatch",
                "message": "الحساب غير نشط أو ليس مسؤولًا في نطاق المؤسسة المحدد.",
            })
        admin_name = existing_admin["display_name"]
    else:
        if existing_admin is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "account_exists",
                    "message": "البريد مستخدم لحساب قائم؛ اختر استخدام المسؤول الموجود في نطاقه.",
                },
            )
        if not req.initial_admin_name.strip() or not admin_password:
            raise HTTPException(status_code=422, detail={
                "code": "initial_admin_required",
                "message": "أدخل اسم مسؤول التقنية وكلمة مروره الأولية.",
            })
        try:
            validate_password_policy(admin_password)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail={
                "code": "weak_password", "message": str(exc),
            }) from exc
        admin_name = req.initial_admin_name.strip()
    existing_tenants = {
        str(item.get("tenant_id") or item.get("id"))
        for item in service.list_organizations(include_archived=True)
    }
    if req.tenant_id and req.tenant_id in existing_tenants:
        raise HTTPException(status_code=409, detail={
            "code": "tenant_exists", "message": "نطاق المؤسسة مستخدم بالفعل.",
        })

    payload = req.model_dump(by_alias=True, exclude_none=True)
    payload.pop("initial_admin_name", None)
    payload.pop("initial_admin_email", None)
    payload.pop("initial_admin_password", None)
    payload.pop("reuse_existing_admin", None)
    payload["operator_name"] = principal.audit_actor
    created = _exec(lambda: service.create_organization(payload))
    if req.reuse_existing_admin:
        admin = existing_admin
    else:
        try:
            admin = auth_service.provision_institution_admin(
                tenant_id=str(created.get("tenant_id") or created["id"]),
                email=admin_email,
                display_name=admin_name,
                password=admin_password,
            )
        except ValueError as exc:
            # The remaining expected failure is a concurrent account creation.
            raise HTTPException(status_code=409, detail={
                "code": "admin_provisioning_conflict",
                "message": "تعذّر إنشاء حساب مسؤول التقنية. راجع البريد وأعد المحاولة.",
            }) from exc
    # Do not return the institution's source/catalog/intake detail to platform actors.
    summary = next(item for item in service.list_organizations() if item["id"] == created["id"])
    return {
        "organization": summary,
        "initial_admin": {
            "user_id": admin["user_id"],
            "email": admin["email"],
            "display_name": admin["display_name"],
            "role_label": "مسؤول تقنية المعلومات",
            "reused_existing": req.reuse_existing_admin,
        },
    }


@router.get("/organizations/{organization_id}")
def get_organization(
    request: Request,
    organization_id: str = Path(min_length=3, max_length=64),
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            service.get_organization(organization_id),
        )[1]
    )


@router.post("/organizations/{organization_id}/intake/approve")
def approve_intake(
    request: Request,
    organization_id: str,
    req: ActorReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            service.approve_intake(organization_id, _request_principal(request).audit_actor),
        )[1]
    )


@router.post("/organizations/{organization_id}/sources")
def add_source(
    request: Request,
    organization_id: str,
    req: SourceInput,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    payload = req.model_dump(by_alias=True, exclude_none=True)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            service.add_data_source(organization_id, payload),
        )[1]
    )


@router.delete("/organizations/{organization_id}/sources/{source_id}")
def delete_source(
    request: Request,
    organization_id: str,
    source_id: str,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            service.remove_data_source(organization_id, source_id),
        )[1]
    )


@router.post("/organizations/{organization_id}/sources/{source_id}/test")
def test_source(
    request: Request,
    organization_id: str,
    source_id: str,
    req: TestSourceReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    principal = _request_principal(request)
    effective_password = req.password
    if not str(effective_password or "").strip():
        try:
            org = service.get_organization(organization_id)
            src = next(
                (s for s in (org.get("data_sources") or []) if str(s.get("id")) == source_id),
                None,
            )
            if src:
                effective_password = _resolve_setup_db_password_for_source(request, principal, src)
        except Exception:
            pass
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            service.test_data_source(
                organization_id,
                source_id,
                password=effective_password,
                operator_name=principal.audit_actor,
            ),
        )[1]
    )


@router.post("/organizations/{organization_id}/discovery/start")
def start_discovery(
    request: Request,
    organization_id: str,
    req: DiscoveryStartReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    principal = _request_principal(request)
    effective_passwords = _resolve_source_passwords(
        request, principal, service, organization_id, req.passwords
    )
    return _exec(
        lambda: _with_tenant_ai(
            request,
            lambda: (
                enforce_tenant_header(organization_id, x_bayan_tenant_id),
                service.run_discovery(
                    organization_id,
                    operator_name=principal.audit_actor,
                    passwords=effective_passwords,
                    source_ids=req.source_ids,
                    generate_ai_proposals=req.generate_ai_proposals,
                    approve_external_ai=req.approve_external_ai,
                ),
            )[1],
        )
    )


@router.post("/organizations/{organization_id}/domains/analyze")
def analyze_domains(
    request: Request,
    organization_id: str,
    req: AnalyzeAIReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: _with_tenant_ai(
            request,
            lambda: (
                enforce_tenant_header(organization_id, x_bayan_tenant_id),
                service.analyze_domains(
                    organization_id,
                    operator_name=_request_principal(request).audit_actor,
                    use_ai=req.use_ai,
                    approve_external_ai=req.approve_external_ai,
                ),
            )[1],
        )
    )


@router.post("/organizations/{organization_id}/domains/{domain_id}/review")
def review_domain(
    request: Request,
    organization_id: str,
    domain_id: str,
    req: ReviewDecisionReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            service.review_domain(
                organization_id,
                domain_id,
                decision=req.decision,
                operator_name=_request_principal(request).audit_actor,
                name_ar=req.name_ar,
                description=req.description,
                note=req.note,
            ),
        )[1]
    )


@router.post("/organizations/{organization_id}/domains/move-table")
def move_table(
    request: Request,
    organization_id: str,
    req: MoveTableReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            service.move_table_to_domain(
                organization_id,
                table_ref=req.table_ref,
                target_domain_id=req.target_domain_id,
                operator_name=_request_principal(request).audit_actor,
            ),
        )[1]
    )


@router.post("/organizations/{organization_id}/domains/merge")
def merge_domains(
    request: Request,
    organization_id: str,
    req: MergeDomainsReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            service.merge_domains(
                organization_id,
                domain_ids=req.domain_ids,
                name_ar=req.name_ar,
                description=req.description,
                operator_name=_request_principal(request).audit_actor,
            ),
        )[1]
    )


@router.post("/organizations/{organization_id}/concepts/generate")
def generate_concepts(
    request: Request,
    organization_id: str,
    req: AnalyzeAIReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: _with_tenant_ai(
            request,
            lambda: (
                enforce_tenant_header(organization_id, x_bayan_tenant_id),
                service.generate_concepts(
                    organization_id,
                    operator_name=_request_principal(request).audit_actor,
                    regenerate=req.regenerate,
                    use_ai=req.use_ai,
                    approve_external_ai=req.approve_external_ai,
                ),
            )[1],
        )
    )


@router.post("/organizations/{organization_id}/concepts/{concept_id}/review")
def review_concept(
    request: Request,
    organization_id: str,
    concept_id: str,
    req: ReviewDecisionReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            service.review_concept(
                organization_id,
                concept_id,
                decision=req.decision,
                operator_name=_request_principal(request).audit_actor,
                name_ar=req.name_ar,
                description=req.description,
                synonyms=req.synonyms,
                synonyms_en=req.synonyms_en,
                semantic_type=req.semantic_type,
                classification=req.classification,
                domain_id=req.domain_id,
                note=req.note,
            ),
        )[1]
    )


@router.post("/organizations/{organization_id}/stages/{stage}/approve-all")
def bulk_approve(
    request: Request,
    organization_id: str,
    stage: str,
    req: ActorReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            service.bulk_approve_stage(
                organization_id, stage=stage, operator_name=_request_principal(request).audit_actor
            ),
        )[1]
    )


@router.get("/organizations/{organization_id}/relationships/summary")
def relationship_summary(
    request: Request,
    organization_id: str,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            service.relationship_service.get_summary(organization_id),
        )[1]
    )


@router.post("/organizations/{organization_id}/relationships/analyze")
def analyze_relationships(
    request: Request,
    organization_id: str,
    req: AnalyzeAIReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: _with_tenant_ai(
            request,
            lambda: (
                enforce_tenant_header(organization_id, x_bayan_tenant_id),
                service.relationship_service.generate_candidates(
                    organization_id,
                    operator_name=_request_principal(request).audit_actor,
                    use_ai=req.use_ai,
                    approve_external_ai=req.approve_external_ai,
                ),
            )[1],
        )
    )


@router.post("/organizations/{organization_id}/relationships/{relationship_id}/review")
def review_relationship(
    request: Request,
    organization_id: str,
    relationship_id: str,
    req: ReviewDecisionReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            service.relationship_service.review_relationship(
                organization_id,
                relationship_id,
                decision=req.decision,
                operator_name=_request_principal(request).audit_actor,
                note=req.note,
            ),
        )[1]
    )


@router.post("/organizations/{organization_id}/relationships/manual")
def manual_relationship(
    request: Request,
    organization_id: str,
    req: ManualRelationshipReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            service.relationship_service.create_manual_relationship(
                organization_id,
                source_column_refs=req.source_column_refs,
                target_column_refs=req.target_column_refs,
                cardinality=req.cardinality,
                label=req.label,
                rationale=req.rationale,
                operator_name=_request_principal(request).audit_actor,
            ),
        )[1]
    )


@router.patch("/organizations/{organization_id}/relationships/{relationship_id}")
def edit_relationship(
    request: Request,
    organization_id: str,
    relationship_id: str,
    req: EditRelationshipReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            service.relationship_service.edit_relationship(
                organization_id,
                relationship_id,
                label=req.label,
                rationale=req.rationale,
                cardinality=req.cardinality,
                operator_name=_request_principal(request).audit_actor,
            ),
        )[1]
    )


@router.post("/organizations/{organization_id}/escalations/{escalation_id}/resolve")
def resolve_escalation(
    request: Request,
    organization_id: str,
    escalation_id: str,
    req: ReviewDecisionReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            service.resolve_escalation(
                organization_id,
                escalation_id,
                decision=req.decision,
                operator_name=_request_principal(request).audit_actor,
                note=req.note,
            ),
        )[1]
    )


@router.get("/organizations/{organization_id}/stages/reset-status")
def stage_reset_status(
    request: Request,
    organization_id: str,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            get_stage_reset_status(service, organization_id),
        )[1]
    )


@router.get("/organizations/{organization_id}/stages/reset-history")
def stage_reset_history(
    request: Request,
    organization_id: str,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> List[Dict[str, Any]]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            get_stage_reset_history(service, organization_id),
        )[1]
    )


@router.post("/organizations/{organization_id}/stages/{stage_ref}/reset")
def reset_stage_endpoint(
    request: Request,
    organization_id: str,
    stage_ref: str,
    req: StageResetReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            reset_stage(
                service,
                organization_id,
                stage_ref,
                _request_principal(request).audit_actor,
                reason=req.reason,
                confirm=req.confirm,
            ),
        )[1]
    )


@router.get("/organizations/{organization_id}/activation/readiness")
def activation_readiness(
    request: Request,
    organization_id: str,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            get_activation_readiness(service, organization_id),
        )[1]
    )


@router.post("/organizations/{organization_id}/activation/ai-readiness")
def activation_ai_advice(
    request: Request,
    organization_id: str,
    req: AnalyzeAIReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, gateway = _get_workflow_runtime(request)
    return _exec(
        lambda: _with_tenant_ai(
            request,
            lambda: (
                enforce_tenant_header(organization_id, x_bayan_tenant_id),
                ai_activation_readiness(
                    service,
                    organization_id,
                    ai_gateway=gateway,
                    approve_external_ai=req.approve_external_ai,
                ),
            )[1],
        )
    )


@router.post("/organizations/{organization_id}/activate")
def activate_org(
    request: Request,
    organization_id: str,
    req: ActivateReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, bridge, _ = _get_workflow_runtime(request)
    def _run() -> Dict[str, Any]:
        enforce_tenant_header(organization_id, x_bayan_tenant_id)
        org = activate_organization(
            service,
            organization_id,
            operator_name=_request_principal(request).audit_actor,
            handover_note=req.handover_note,
            bridge=bridge,
        )
        from app.services.auth.security.gateway import invalidate_setup_schema_cache

        invalidate_setup_schema_cache(str(org.get("tenant_id") or org["id"]))
        return org

    return _exec(lambda: _with_tenant_ai(request, _run))


@router.get("/organizations/{organization_id}/manifest")
def stage_manifest(
    request: Request,
    organization_id: str,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            build_stage_manifest(service.get_organization(organization_id)),
        )[1]
    )


@router.get("/organizations/{organization_id}/catalog")
def approved_catalog_v2(
    request: Request,
    organization_id: str,
    allowed_views: Optional[List[str]] = Query(default=None),
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> List[Dict[str, Any]]:
    service, bridge, _ = _get_workflow_runtime(request)

    def _run():
        enforce_tenant_header(organization_id, x_bayan_tenant_id)
        org = service.get_organization(organization_id)
        tenant_id = str(org.get("tenant_id") or org["id"])
        entries = bridge.get_official_catalog(tenant_id=tenant_id, allowed_views=allowed_views)
        return [asdict(e) for e in entries]

    return _exec(_run)


@router.get("/organizations/{organization_id}/scenes")
def organization_scenes(
    request: Request,
    organization_id: str,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> List[Dict[str, Any]]:
    """??????? ???????? ?? ??????? ?? ??????? ???????? ????? ????????."""
    service, _, _ = _get_workflow_runtime(request)

    def _run():
        enforce_tenant_header(organization_id, x_bayan_tenant_id)
        return list_organization_scenes(service.get_organization(organization_id))

    return _exec(_run)


@router.get("/organizations/{organization_id}/semantic-search")
def semantic_search_endpoint(
    request: Request,
    organization_id: str,
    q: str = Query(min_length=2, max_length=200),
    limit: int = Query(default=8, ge=1, le=25),
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> List[Dict[str, Any]]:
    service, bridge, _ = _get_workflow_runtime(request)

    def _run():
        enforce_tenant_header(organization_id, x_bayan_tenant_id)
        org = service.get_organization(organization_id)
        tenant_id = str(org.get("tenant_id") or org["id"])
        results = bridge.search(q, tenant_id=tenant_id, limit=limit)
        return [asdict(r) for r in results]

    return _exec(_run)


@router.post("/organizations/{organization_id}/monitor")
def monitor_org(
    request: Request,
    organization_id: str,
    req: MonitorReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    principal = _request_principal(request)
    effective_passwords = _resolve_source_passwords(
        request, principal, service, organization_id, req.passwords
    )
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            monitor_schema(
                service,
                organization_id,
                operator_name=principal.audit_actor,
                passwords=effective_passwords,
                source_ids=req.source_ids,
            ),
        )[1]
    )


@router.post("/organizations/{organization_id}/monitoring/start")
def start_async_monitor_org(
    request: Request,
    organization_id: str,
    req: MonitorReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    principal = _request_principal(request)
    effective_passwords = _resolve_source_passwords(
        request, principal, service, organization_id, req.passwords
    )
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            start_async_monitoring(
                service,
                organization_id,
                operator_name=principal.audit_actor,
                passwords=effective_passwords,
                source_ids=req.source_ids,
            ),
        )[1]
    )


@router.post("/organizations/{organization_id}/schema-changes/{change_id}/decision")
def schema_change_decision(
    request: Request,
    organization_id: str,
    change_id: str,
    req: SchemaChangeDecisionReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            decide_schema_change(
                service,
                organization_id,
                change_id,
                decision=req.decision,
                operator_name=_request_principal(request).audit_actor,
                note=req.note,
                updated_label_ar=req.updated_label_ar,
            ),
        )[1]
    )


@router.post("/organizations/{organization_id}/schema-changes/ai-proposals")
def schema_change_ai_proposals(
    request: Request,
    organization_id: str,
    req: AnalyzeAIReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, gateway = _get_workflow_runtime(request)
    return _exec(
        lambda: _with_tenant_ai(
            request,
            lambda: (
                enforce_tenant_header(organization_id, x_bayan_tenant_id),
                ai_changed_semantics(
                    service,
                    organization_id,
                    ai_gateway=gateway,
                    approve_external_ai=req.approve_external_ai,
                ),
            )[1],
        )
    )


@router.post("/organizations/{organization_id}/sync")
def sync_org_catalog(
    request: Request,
    organization_id: str,
    req: ActorReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, bridge, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            synchronize_semantic_catalog(
                service,
                organization_id,
                operator_name=_request_principal(request).audit_actor,
                bridge=bridge,
            ),
        )[1]
    )


@router.post("/organizations/{organization_id}/archive")
def archive_org(
    request: Request,
    organization_id: str,
    req: ActorReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    service, _, _ = _get_workflow_runtime(request)
    return _exec(
        lambda: (
            enforce_tenant_header(organization_id, x_bayan_tenant_id),
            service.archive_organization(organization_id, _request_principal(request).audit_actor),
        )[1]
    )


@router.post("/organizations/{organization_id}/auto-analyze")
def auto_analyze_organization(
    request: Request,
    organization_id: str,
    req: AutoAnalyzeReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    """تشغيل خطوات الفحص والاكتشاف والتحليل الذكي بضغطة واحدة (المراحل 0 ← 5)."""
    service, _, gateway = _get_workflow_runtime(request)
    principal = _request_principal(request)
    operator = principal.audit_actor

    def _run() -> Dict[str, Any]:
        enforce_tenant_header(organization_id, x_bayan_tenant_id)
        steps: List[Dict[str, Any]] = []
        warnings: List[str] = []

        org = service.get_organization(organization_id)
        ai_cfg = gateway.describe_configuration()
        ai_provider = str(ai_cfg.get("provider") or "mock")
        ai_model = str(ai_cfg.get("model") or ai_provider)
        use_ai = bool(req.use_ai and ai_provider != "mock")

        # 1. اعتماد الاستلام تلقائياً إن لم يكن معتمداً
        if not org.get("intake", {}).get("approved"):
            org = service.approve_intake(organization_id, operator)
            steps.append({"step": "intake", "status": "done", "message": "تم اعتماد ملف المؤسسة."})

        # 2. استرجاع كلمات المرور المشفّرة من /setup واختبار المصادر غير المتصلة
        effective_passwords = _resolve_source_passwords(
            request, principal, service, organization_id, req.passwords
        )
        sources = list(org.get("data_sources") or [])
        target_ids = set(req.source_ids or [str(s.get("id") or "") for s in sources])
        tested_count = 0
        for src in sources:
            sid = str(src.get("id") or "")
            if not sid or sid not in target_ids:
                continue
            if src.get("status") != "connected":
                res = service.test_data_source(
                    organization_id,
                    sid,
                    password=effective_passwords.get(sid, ""),
                    operator_name=operator,
                )
                org = res["organization"]
                tested_count += 1
        steps.append(
            {
                "step": "connection",
                "status": "done",
                "message": (
                    f"تم التحقق من اتصال {tested_count} مصدر بيانات."
                    if tested_count
                    else "مصادر البيانات متصلة وجاهزة."
                ),
            }
        )

        # 3. الاكتشاف الفيزيائي الحتمي
        selected_source_ids = [
            str(s.get("id") or "")
            for s in (org.get("data_sources") or [])
            if str(s.get("id") or "") in target_ids and s.get("status") == "connected"
        ]
        try:
            org = service.run_discovery(
                organization_id,
                operator_name=operator,
                passwords=effective_passwords,
                source_ids=selected_source_ids or None,
                generate_ai_proposals=use_ai,
                approve_external_ai=use_ai,
            )
        except AIServiceError as exc:
            warnings.append(
                f"تعذر الإثراء الذكي أثناء الاكتشاف ({exc.message})؛ "
                "تم إكمال الاكتشاف الحتمي."
            )
            org = service.run_discovery(
                organization_id,
                operator_name=operator,
                passwords=effective_passwords,
                source_ids=selected_source_ids or None,
                generate_ai_proposals=False,
                approve_external_ai=False,
            )
            use_ai = False
        steps.append(
            {
                "step": "discovery",
                "status": "done",
                "message": f"تم اكتشاف {len(org.get('physical_catalog') or [])} جدول/مشهد.",
            }
        )

        # 4. النطاقات
        if not (org.get("domains") or []):
            try:
                org = service.analyze_domains(
                    organization_id,
                    operator_name=operator,
                    use_ai=use_ai,
                    approve_external_ai=use_ai,
                )
            except AIServiceError as exc:
                warnings.append(f"استُخدم التصنيف الحتمي للنطاقات ({exc.message}).")
                org = service.analyze_domains(
                    organization_id,
                    operator_name=operator,
                    use_ai=False,
                    approve_external_ai=False,
                )
        steps.append(
            {
                "step": "domains",
                "status": "done",
                "message": f"تم تجهيز {len(org.get('domains') or [])} نطاقاً دلالياً.",
            }
        )

        # 5. المفاهيم
        if not (org.get("concepts") or []):
            try:
                org = service.generate_concepts(
                    organization_id,
                    operator_name=operator,
                    regenerate=False,
                    use_ai=use_ai,
                    approve_external_ai=use_ai,
                )
            except AIServiceError as exc:
                warnings.append(f"استُخدم التوصيف الحتمي للمفاهيم ({exc.message}).")
                org = service.generate_concepts(
                    organization_id,
                    operator_name=operator,
                    regenerate=False,
                    use_ai=False,
                    approve_external_ai=False,
                )
        steps.append(
            {
                "step": "concepts",
                "status": "done",
                "message": f"تم توليد {len(org.get('concepts') or [])} مفهوماً عربياً.",
            }
        )

        # 6. العلاقات
        try:
            service.relationship_service.generate_candidates(
                organization_id,
                operator_name=operator,
                use_ai=use_ai,
                approve_external_ai=use_ai,
            )
        except AIServiceError as exc:
            warnings.append(f"استُخدم تحليل العلاقات الحتمي ({exc.message}).")
            service.relationship_service.generate_candidates(
                organization_id,
                operator_name=operator,
                use_ai=False,
                approve_external_ai=False,
            )
        org = service.get_organization(organization_id)
        steps.append(
            {
                "step": "relationships",
                "status": "done",
                "message": f"تم استخراج {len(org.get('relationships') or [])} علاقة بين الجداول.",
            }
        )

        readiness = get_activation_readiness(service, organization_id)
        return {
            "organization": org,
            "readiness": readiness,
            "steps": steps,
            "ai_used": use_ai,
            "ai_provider": ai_provider,
            "ai_model": ai_model,
            "warnings": warnings,
        }

    return _exec(lambda: _with_tenant_ai(request, _run))


@router.post("/organizations/{organization_id}/auto-activate")
def auto_activate_organization(
    request: Request,
    organization_id: str,
    req: AutoActivateReq,
    x_bayan_tenant_id: Optional[str] = Header(default=None, alias="X-Bayan-Tenant-ID"),
) -> Dict[str, Any]:
    """اعتماد النطاقات والمفاهيم والعلاقات دفعة واحدة وتفعيل الكتالوج وفهرس pgvector."""
    service, bridge, _ = _get_workflow_runtime(request)
    principal = _request_principal(request)
    operator = principal.audit_actor

    def _run() -> Dict[str, Any]:
        enforce_tenant_header(organization_id, x_bayan_tenant_id)
        org = service.get_organization(organization_id)

        if org.get("domains"):
            org = service.bulk_approve_stage(
                organization_id, stage="domains", operator_name=operator
            )
        if org.get("concepts"):
            org = service.bulk_approve_stage(
                organization_id, stage="concepts", operator_name=operator
            )
        if org.get("relationships"):
            org = service.bulk_approve_stage(
                organization_id, stage="relationships", operator_name=operator
            )

        org = activate_organization(
            service,
            organization_id,
            operator_name=operator,
            handover_note=req.handover_note,
            bridge=bridge,
        )
        tenant_id = str(org.get("tenant_id") or org["id"])
        from app.services.auth.security.gateway import invalidate_setup_schema_cache

        invalidate_setup_schema_cache(tenant_id)
        entries = bridge.get_official_catalog(tenant_id=tenant_id)
        readiness = get_activation_readiness(service, organization_id)
        return {
            "organization": org,
            "readiness": readiness,
            "catalog_count": len(entries),
            "pgvector_enabled": bool(getattr(request.app.state, "onboarding_use_pgvector", False)),
            "state_backend": getattr(request.app.state, "onboarding_state_backend", "memory"),
        }

    return _exec(lambda: _with_tenant_ai(request, _run))
