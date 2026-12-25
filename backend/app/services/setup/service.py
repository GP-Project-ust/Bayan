"""منطق التهيئة الأولية للنسخة المؤسسية الواحدة وحل رابط قاعدة البيانات المشفّر."""

from __future__ import annotations

import hmac
import threading
from typing import Any
from urllib.parse import quote

import psycopg

from app.core.config import get_settings
from app.core.crypto import build_aad, decrypt_secret, encrypt_secret, mask_secret
from app.core.logging import logger
from app.services.auth.roles import ORG_ADMIN_ROLES
from app.services.auth.service import AuthService
from app.services.ingestion.runtime import is_postgres_platform, normalize_postgres_dsn
from app.services.onboarding.governance.identity import Principal
from app.services.setup.models import (
    SetupDatabaseRequest,
    SetupDatabaseTestResult,
    SetupDatabaseView,
    SetupInstitutionRequest,
    SetupInstitutionResponse,
    SetupOwnerRequest,
    SetupStatusView,
)
from app.services.setup.repository import (
    InMemorySetupRepository,
    PostgresSetupRepository,
    SetupRepository,
)

_INSTITUTION_TYPE_AR = {
    "university": "جامعة",
    "college": "كلية",
    "institute": "معهد",
    "organization": "مؤسسة",
}

_bootstrap_lock = threading.Lock()


class SetupError(ValueError):
    """خطأ منضبط في خطوات التهيئة."""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class SetupLockedError(SetupError):
    """مسار التهيئة مقفل لأن الحساب المالك أو التهيئة اكتملت مسبقاً."""

    def __init__(self, message: str = "تم إعداد هذه النسخة مسبقاً — مسار التهيئة مغلق.") -> None:
        super().__init__("setup_locked", message, status_code=403)


def generate_institution_instructions(payload: SetupInstitutionRequest) -> str:
    """توليد مسودة أولية لتوجيهات الوكلاء مخصصة باسم المؤسسة ونوعها ونشاطها."""
    kind = _INSTITUTION_TYPE_AR.get(payload.institution_type, "مؤسسة")
    lines = [
        f"أنت المساعد المؤسسي الذكي «بيان» المخصص لـ {kind} «{payload.institution_name.strip()}».",
        "التزم باللغة العربية الفصحى الرسمية، وابدأ دائماً بالإجابة المباشرة "
        "الموثّقة بالمصادر والأرقام الفعلية.",
    ]
    desc = payload.institution_description.strip()
    if desc:
        lines.append(f"نبذة عن نطاق عمل المؤسسة: {desc}")
    lines.append(
        "عند طلب تقرير رسمي، اعرض العنوان والبيانات بوضوح مع الإشارة إلى اسم المؤسسة، "
        "ولا تخترع أي أرقام أو سياسات غير مسترجعة من المصادر المعتمدة."
    )
    return "\n".join(lines)


def _require_owner_or_admin(principal: Principal | None) -> Principal:
    if principal is None:
        raise SetupError("identity_required", "المصادقة مطلوبة.", status_code=401)
    if not (set(principal.roles) & ORG_ADMIN_ROLES):
        raise SetupError(
            "forbidden",
            "هذه العملية محصورة بمسؤول تقنية المعلومات أو مالك المؤسسة.",
            status_code=403,
        )
    return principal


def _default_record(tenant_id: str) -> dict[str, Any]:
    return {
        "tenant_id": tenant_id,
        "setup_completed": False,
        "institution_name": "",
        "institution_type": "university",
        "institution_logo_url": "",
        "institution_description": "",
        "ai_configured": False,
        "db_configured": False,
        "db_host": "",
        "db_port": 5432,
        "db_name": "",
        "db_user": "",
        "db_password_enc": "",
        "db_sslmode": "prefer",
        "allowed_views": [],
    }


def _build_pg_dsn(
    *, host: str, port: int, database: str, username: str, password: str, sslmode: str = "prefer"
) -> str:
    user_enc = quote(username, safe="")
    pass_enc = quote(password, safe="")
    db_enc = quote(database, safe="")
    auth = f"{user_enc}:{pass_enc}@" if password else f"{user_enc}@"
    return f"postgresql://{auth}{host}:{port}/{db_enc}?sslmode={sslmode}"


class SetupService:
    """خدمة إدارة تهيئة النسخة المؤسسية الواحدة والاعتمادات المشفّرة بـ AEAD."""

    def __init__(self, repository: SetupRepository) -> None:
        self._repository = repository

    def _safe_load(self) -> dict[str, Any] | None:
        try:
            return self._repository.load()
        except Exception as exc:  # noqa: BLE001
            logger.warning("تعذر قراءة حالة التهيئة: %s", type(exc).__name__)
            return None

    def _to_status_view(
        self, record: dict[str, Any] | None, *, users_count: int
    ) -> SetupStatusView:
        settings = get_settings()
        requires_token = bool((settings.setup_token or "").strip())
        # التوافق الخلفي: إذا وُجد مستخدمون مسبقاً دون سجل تهيئة فهذه نسخة قائمة بالفعل
        if record is None:
            completed = users_count > 0
            return SetupStatusView(
                initialized=users_count > 0,
                setup_completed=completed,
                requires_setup_token=requires_token,
                tenant_id=settings.admin_tenant_id or "institution-main",
                ai_configured=settings.llm_provider.strip().lower() != "mock",
                db_configured=bool(settings.odoo_db_dsn or settings.odoo_db_password),
            )
        return SetupStatusView(
            initialized=users_count > 0 or bool(record.get("institution_name")),
            setup_completed=bool(record.get("setup_completed", False)),
            requires_setup_token=requires_token,
            tenant_id=record.get("tenant_id") or settings.admin_tenant_id or "institution-main",
            institution_name=record.get("institution_name", ""),
            institution_type=record.get("institution_type", "university"),
            institution_logo_url=record.get("institution_logo_url", ""),
            institution_description=record.get("institution_description", ""),
            ai_configured=bool(record.get("ai_configured", False)),
            db_configured=bool(record.get("db_configured", False)),
            db_host_masked=mask_secret(record.get("db_host", "")) if record.get("db_host") else "",
            db_name=record.get("db_name", ""),
            allowed_views=list(record.get("allowed_views") or []),
        )

    def get_status(self, auth_service: AuthService) -> SetupStatusView:
        try:
            users_count = auth_service.count_users()
        except Exception as exc:  # noqa: BLE001
            logger.warning("تعذر عدّ المستخدمين أثناء فحص التهيئة: %s", type(exc).__name__)
            users_count = 0
        return self._to_status_view(self._safe_load(), users_count=users_count)

    def bootstrap_owner(
        self, auth_service: AuthService, payload: SetupOwnerRequest
    ) -> dict[str, Any]:
        settings = get_settings()
        expected_token = (settings.setup_token or "").strip()
        if expected_token and not hmac.compare_digest(
            payload.setup_token.strip(), expected_token
        ):
            raise SetupError(
                "invalid_setup_token",
                "رمز التهيئة غير صحيح — تحقق من قيمة SETUP_TOKEN في إعدادات الخادم.",
                status_code=403,
            )

        with _bootstrap_lock:
            if auth_service.count_users() > 0:
                raise SetupLockedError()
            tenant_id = (settings.admin_tenant_id or "institution-main").strip()
            login_result = auth_service.bootstrap_first_owner(
                tenant_id=tenant_id,
                email=payload.email.strip().lower(),
                display_name=payload.display_name.strip(),
                password=payload.password,
            )
            record = self._safe_load() or _default_record(tenant_id)
            record["tenant_id"] = tenant_id
            record["setup_completed"] = False
            saved = self._repository.save(record)
            status = self._to_status_view(saved, users_count=1)
            return {**login_result, "setup": status.model_dump()}

    def update_institution(
        self, principal: Principal | None, payload: SetupInstitutionRequest
    ) -> SetupInstitutionResponse:
        actor = _require_owner_or_admin(principal)
        record = self._safe_load() or _default_record(actor.tenant_id)
        record["tenant_id"] = actor.tenant_id
        record["institution_name"] = payload.institution_name.strip()
        record["institution_type"] = payload.institution_type
        record["institution_logo_url"] = payload.institution_logo_url.strip()
        record["institution_description"] = payload.institution_description.strip()
        saved = self._repository.save(record)

        draft = generate_institution_instructions(payload)
        try:
            from app.services.agent_instructions.models import AgentInstructionUpdate
            from app.services.agent_instructions.service import (
                update as update_agent_instruction,
            )

            instr_payload = AgentInstructionUpdate(instructions=draft)
            update_agent_instruction("supervisor", instr_payload, actor=actor.user_id)
            update_agent_instruction("reporter_agent", instr_payload, actor=actor.user_id)
        except Exception as exc:  # noqa: BLE001 — حفظ المسودة بذل جهد أفضل في وضع الاختبار
            logger.warning("تعذر حفظ مسودة توجيهات الوكلاء تلقائياً: %s", type(exc).__name__)

        return SetupInstitutionResponse(
            status=self._to_status_view(saved, users_count=1),
            generated_instructions=draft,
        )

    def mark_ai_configured(
        self, principal: Principal | None, configured: bool = True
    ) -> SetupStatusView:
        actor = _require_owner_or_admin(principal)
        record = self._safe_load() or _default_record(actor.tenant_id)
        record["tenant_id"] = actor.tenant_id
        record["ai_configured"] = bool(configured)
        saved = self._repository.save(record)
        return self._to_status_view(saved, users_count=1)

    def get_database_view(self, principal: Principal | None) -> SetupDatabaseView:
        _require_owner_or_admin(principal)
        record = self._safe_load()
        if not record or not record.get("db_configured"):
            return SetupDatabaseView(configured=False)
        has_pw = bool(record.get("db_password_enc"))
        return SetupDatabaseView(
            configured=True,
            host=record.get("db_host", ""),
            port=int(record.get("db_port", 5432)),
            database=record.get("db_name", ""),
            username=record.get("db_user", ""),
            has_password=has_pw,
            password_masked="••••••••" if has_pw else "",
            sslmode=record.get("db_sslmode", "prefer"),
            allowed_views=list(record.get("allowed_views") or []),
        )

    def save_database_config(
        self, principal: Principal | None, payload: SetupDatabaseRequest
    ) -> SetupDatabaseView:
        actor = _require_owner_or_admin(principal)
        record = self._safe_load() or _default_record(actor.tenant_id)
        tenant_id = actor.tenant_id
        record["tenant_id"] = tenant_id
        record["db_host"] = payload.host.strip()
        record["db_port"] = int(payload.port)
        record["db_name"] = payload.database.strip()
        record["db_user"] = payload.username.strip()
        record["db_sslmode"] = payload.sslmode
        record["allowed_views"] = [v.strip() for v in payload.allowed_views if v.strip()]
        if payload.password:
            aad = build_aad(tenant_id=tenant_id, purpose="db_password")
            record["db_password_enc"] = encrypt_secret(payload.password, aad=aad)
        record["db_configured"] = True
        saved = self._repository.save(record)
        try:
            from app.services.auth.security.gateway import invalidate_setup_schema_cache

            invalidate_setup_schema_cache(actor.tenant_id)
        except Exception:  # noqa: BLE001
            pass
        has_pw = bool(saved.get("db_password_enc"))
        return SetupDatabaseView(
            configured=True,
            host=saved["db_host"],
            port=saved["db_port"],
            database=saved["db_name"],
            username=saved["db_user"],
            has_password=has_pw,
            password_masked="••••••••" if has_pw else "",
            sslmode=saved["db_sslmode"],
            allowed_views=list(saved.get("allowed_views") or []),
        )

    def test_database_connection(
        self, principal: Principal | None, payload: SetupDatabaseRequest | None = None
    ) -> SetupDatabaseTestResult:
        actor = _require_owner_or_admin(principal)
        if payload is not None:
            password = payload.password
            if not password:
                existing = self._safe_load()
                if existing and existing.get("db_password_enc"):
                    aad = build_aad(tenant_id=actor.tenant_id, purpose="db_password")
                    password = decrypt_secret(existing["db_password_enc"], aad=aad)
            dsn = _build_pg_dsn(
                host=payload.host.strip(),
                port=int(payload.port),
                database=payload.database.strip(),
                username=payload.username.strip(),
                password=password,
                sslmode=payload.sslmode,
            )
        else:
            dsn = self.resolve_active_database_url(tenant_id=actor.tenant_id)

        try:
            with psycopg.connect(
                dsn,
                connect_timeout=4,
                options="-c default_transaction_read_only=on",
            ) as conn, conn.cursor() as cur:
                cur.execute("SELECT current_database(), current_user")
                db_name, db_user = cur.fetchone()
                cur.execute(
                    """
                    SELECT table_name, table_type
                    FROM information_schema.tables
                    WHERE table_schema = 'public'
                    ORDER BY table_name
                    LIMIT 100
                    """
                )
                rows = cur.fetchall()
            views = [r[0] for r in rows if r[1] == "VIEW"]
            tables = [r[0] for r in rows if r[1] == "BASE TABLE"]
            return SetupDatabaseTestResult(
                ok=True,
                message="تم الاتصال بقاعدة البيانات للقراءة فقط بنجاح.",
                database=str(db_name),
                current_user=str(db_user),
                discovered_views=views,
                discovered_tables=tables,
            )
        except Exception as exc:  # noqa: BLE001 — لا نعيد أبداً رابط الاتصال أو كلمة المرور
            return SetupDatabaseTestResult(
                ok=False,
                message=(
                    f"تعذر الاتصال بقاعدة البيانات ({type(exc).__name__}). "
                    "تحقق من المضيف والمنفذ وبيانات القراءة فقط."
                ),
            )

    def complete_setup(self, principal: Principal | None) -> SetupStatusView:
        actor = _require_owner_or_admin(principal)
        record = self._safe_load() or _default_record(actor.tenant_id)
        record["tenant_id"] = actor.tenant_id
        record["setup_completed"] = True
        saved = self._repository.save(record)
        return self._to_status_view(saved, users_count=1)

    def resolve_active_database_url(self, *, tenant_id: str | None = None) -> str:
        """إرجاع رابط قاعدة البيانات المشفّر للمؤسسة النشطة أو الارتداد إلى odoo_database_url."""
        record = self._safe_load()
        if (
            record
            and record.get("db_configured")
            and record.get("db_host")
            and record.get("db_name")
            and record.get("db_user")
        ):
            rec_tenant = tenant_id or record.get("tenant_id") or "institution-main"
            password = ""
            if record.get("db_password_enc"):
                aad = build_aad(tenant_id=rec_tenant, purpose="db_password")
                password = decrypt_secret(record["db_password_enc"], aad=aad)
            return _build_pg_dsn(
                host=record["db_host"],
                port=int(record.get("db_port", 5432)),
                database=record["db_name"],
                username=record["db_user"],
                password=password,
                sslmode=record.get("db_sslmode", "prefer"),
            )
        return get_settings().odoo_database_url


def create_setup_service(repository: SetupRepository | None = None) -> SetupService:
    """بناء خدمة التهيئة من PostgreSQL عند توفر قاعدة المنصة، أو من الذاكرة في الاختبارات."""
    if repository is not None:
        return SetupService(repository)
    settings = get_settings()
    if is_postgres_platform():
        return SetupService(PostgresSetupRepository(normalize_postgres_dsn(settings.database_url)))
    return SetupService(InMemorySetupRepository())


def resolve_active_database_url(*, tenant_id: str | None = None) -> str:
    """دالة مساعدة لوكيل SQL وبوابة الأمان وفحص الصحة لقراءة رابط القاعدة النشط."""
    try:
        return create_setup_service().resolve_active_database_url(tenant_id=tenant_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "تعذر حل رابط قاعدة البيانات المشفّر (%s) — ارتداد للافتراضي",
            type(exc).__name__,
        )
        return get_settings().odoo_database_url
