"""نماذج بوابة التهيئة الأولية للنسخة المؤسسية الواحدة (Single-Tenant Setup)."""

from __future__ import annotations

from typing import Literal
from urllib.parse import parse_qs, unquote, urlparse

from pydantic import BaseModel, Field, model_validator

InstitutionType = Literal["university", "college", "institute", "organization"]


class SetupStatusView(BaseModel):
    """الحالة العامة للنسخة — عامة وآمنة بلا أي أسرار."""

    initialized: bool = False
    setup_completed: bool = False
    requires_setup_token: bool = False
    tenant_id: str = "institution-main"
    institution_name: str = ""
    institution_type: InstitutionType = "university"
    institution_logo_url: str = ""
    institution_description: str = ""
    ai_configured: bool = False
    db_configured: bool = False
    db_host_masked: str = ""
    db_name: str = ""
    allowed_views: list[str] = Field(default_factory=list)


class SetupOwnerRequest(BaseModel):
    """إنشاء أول حساب مالك (مسؤول تقنية المعلومات) عند أول تشغيل."""

    display_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=3, max_length=160)
    password: str = Field(min_length=8, max_length=128)
    setup_token: str = Field(default="", max_length=256)


class SetupInstitutionRequest(BaseModel):
    """بيانات هوية المؤسسة لتخصيص الواجهة وتوليد مسودة توجيهات الوكلاء."""

    institution_name: str = Field(min_length=2, max_length=160)
    institution_type: InstitutionType = "university"
    institution_logo_url: str = Field(default="", max_length=500)
    institution_description: str = Field(default="", max_length=1000)


class SetupInstitutionResponse(BaseModel):
    """استجابة حفظ هوية المؤسسة مع مسودة توجيهات الوكلاء المولّدة."""

    status: SetupStatusView
    generated_instructions: str


class SetupDatabaseRequest(BaseModel):
    """بيانات اتصال القراءة فقط لأي قاعدة PostgreSQL (سحابية مثل Neon أو محلية).

    يدعم لصق رابط الاتصال الكامل ``dsn`` مباشرةً أو إدخال الحقول المنفصلة.
    """

    dsn: str = Field(default="", max_length=1000)
    host: str = Field(default="", max_length=255)
    port: int = Field(default=5432, ge=1, le=65535)
    database: str = Field(default="", max_length=128)
    username: str = Field(default="", max_length=128)
    password: str = Field(default="", max_length=256)
    sslmode: Literal["disable", "allow", "prefer", "require"] = "prefer"
    allowed_views: list[str] = Field(default_factory=list, max_length=64)

    @model_validator(mode="after")
    def _resolve_dsn_or_fields(self) -> SetupDatabaseRequest:
        raw_dsn = (self.dsn or "").strip()
        if raw_dsn:
            parsed = urlparse(raw_dsn)
            if parsed.scheme not in ("postgres", "postgresql"):
                raise ValueError("رابط الاتصال يجب أن يبدأ بـ postgresql:// أو postgres://")
            if not parsed.hostname or not parsed.path.lstrip("/") or not parsed.username:
                raise ValueError("رابط الاتصال غير مكتمل (يلزم المضيف واسم القاعدة واسم المستخدم).")
            self.host = parsed.hostname
            self.port = int(parsed.port or 5432)
            self.database = unquote(parsed.path.lstrip("/"))
            self.username = unquote(parsed.username)
            if parsed.password is not None:
                self.password = unquote(parsed.password)
            qs = parse_qs(parsed.query)
            ssl_vals = qs.get("sslmode")
            if ssl_vals and ssl_vals[0] in ("disable", "allow", "prefer", "require"):
                self.sslmode = ssl_vals[0]  # type: ignore[assignment]
            elif "neon.tech" in self.host.lower():
                self.sslmode = "require"
            return self
        if not self.host.strip() or not self.database.strip() or not self.username.strip():
            raise ValueError("أدخل رابط الاتصال (DSN) أو المضيف واسم القاعدة واسم المستخدم.")
        return self


class SetupDatabaseView(BaseModel):
    """عرض آمن لإعدادات قاعدة البيانات دون كشف كلمة المرور."""

    configured: bool
    host: str = ""
    port: int = 5432
    database: str = ""
    username: str = ""
    has_password: bool = False
    password_masked: str = ""
    sslmode: str = "prefer"
    allowed_views: list[str] = Field(default_factory=list)


class SetupDatabaseTestResult(BaseModel):
    """نتيجة اختبار الاتصال بقاعدة بيانات المؤسسة للقراءة فقط."""

    ok: bool
    message: str
    database: str = ""
    current_user: str = ""
    discovered_views: list[str] = Field(default_factory=list)
    discovered_tables: list[str] = Field(default_factory=list)
