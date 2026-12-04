"""طبقة المصادقة الحقيقية — دخول وجلسات وهوية Principal (بديل الهوية الافتتاحية)."""

from app.services.auth.passwords import hash_password, verify_password
from app.services.auth.repository import (
    InMemoryAuthRepository,
    PostgresAuthRepository,
)
from app.services.auth.service import (
    AuthenticationError,
    AuthService,
    build_principal,
    create_auth_service,
    resolve_permissions,
)

__all__ = [
    "AuthenticationError",
    "AuthService",
    "InMemoryAuthRepository",
    "PostgresAuthRepository",
    "build_principal",
    "create_auth_service",
    "hash_password",
    "resolve_permissions",
    "verify_password",
]
