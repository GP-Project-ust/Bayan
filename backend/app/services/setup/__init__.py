"""حزمة التهيئة الأولية للنسخة المؤسسية الواحدة (Single-Tenant Setup + AEAD)."""

from app.services.setup.models import (
    SetupDatabaseRequest,
    SetupDatabaseTestResult,
    SetupDatabaseView,
    SetupInstitutionRequest,
    SetupInstitutionResponse,
    SetupOwnerRequest,
    SetupStatusView,
)
from app.services.setup.repository import InMemorySetupRepository, PostgresSetupRepository
from app.services.setup.service import (
    SetupError,
    SetupLockedError,
    SetupService,
    create_setup_service,
    generate_institution_instructions,
    resolve_active_database_url,
)

__all__ = [
    "InMemorySetupRepository",
    "PostgresSetupRepository",
    "SetupDatabaseRequest",
    "SetupDatabaseTestResult",
    "SetupDatabaseView",
    "SetupError",
    "SetupInstitutionRequest",
    "SetupInstitutionResponse",
    "SetupLockedError",
    "SetupOwnerRequest",
    "SetupService",
    "SetupStatusView",
    "create_setup_service",
    "generate_institution_instructions",
    "resolve_active_database_url",
]
