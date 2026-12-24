"""نماذج بوابة التهيئة الأولية للنسخة المؤسسية الواحدة (Single-Tenant Setup)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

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
    """بيانات اتصال القراءة فقط بقاعدة بيانات المؤسسة (PostgreSQL / Odoo)."""

    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=5432, ge=1, le=65535)
    database: str = Field(min_length=1, max_length=128)
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(default="", max_length=256)
    sslmode: Literal["disable", "allow", "prefer", "require"] = "prefer"
    allowed_views: list[str] = Field(default_factory=list, max_length=64)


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
