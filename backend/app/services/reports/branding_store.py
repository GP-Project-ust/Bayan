"""التخزين الدائم لإعدادات هوية التقارير الرسمية (الترويسة والتذييل والشعار والألوان)."""

from __future__ import annotations

import base64
import io
import re
import threading
from dataclasses import dataclass
from typing import Any

import psycopg
from PIL import Image

from app.core.config import get_settings
from app.core.logging import logger
from app.services.reports.branding import ReportBranding, get_default_branding

_HEX_COLOR_RE = re.compile(r"^[0-9A-Fa-f]{6}$")
MAX_LOGO_BYTES = 2 * 1024 * 1024  # 2 MB
ALLOWED_LOGO_MIMES = frozenset({"image/png", "image/jpeg", "image/jpg", "image/webp"})

_DDL = """
CREATE TABLE IF NOT EXISTS report_branding_settings (
    tenant_id TEXT PRIMARY KEY,
    institution_name TEXT NOT NULL,
    report_subtitle TEXT NOT NULL,
    approval_footer TEXT NOT NULL,
    primary_navy_hex TEXT NOT NULL DEFAULT '0A2342',
    accent_teal_hex TEXT NOT NULL DEFAULT '007681',
    accent_gold_hex TEXT NOT NULL DEFAULT 'D29E2C',
    logo_bytes BYTEA,
    logo_mime_type TEXT,
    logo_width_mm DOUBLE PRECISION NOT NULL DEFAULT 18.0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
)
"""

_MEM_LOCK = threading.RLock()
_MEM_STORE: dict[str, dict[str, Any]] = {}


@dataclass(frozen=True)
class BrandingSettingsView:
    """التمثيل المقروء لإعدادات هوية التقرير لإرجاعه عبر API."""

    tenant_id: str
    institution_name: str
    report_subtitle: str
    approval_footer: str
    primary_navy_hex: str
    accent_teal_hex: str
    accent_gold_hex: str
    logo_width_mm: float
    has_logo: bool
    logo_data_url: str | None
    is_custom: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "tenant_id": self.tenant_id,
            "institution_name": self.institution_name,
            "report_subtitle": self.report_subtitle,
            "approval_footer": self.approval_footer,
            "primary_navy_hex": self.primary_navy_hex,
            "accent_teal_hex": self.accent_teal_hex,
            "accent_gold_hex": self.accent_gold_hex,
            "logo_width_mm": self.logo_width_mm,
            "has_logo": self.has_logo,
            "logo_data_url": self.logo_data_url,
            "is_custom": self.is_custom,
        }


def _clean_hex(value: str | None, default: str) -> str:
    raw = str(value or "").strip().lstrip("#").upper()
    if not raw:
        return default
    if not _HEX_COLOR_RE.fullmatch(raw):
        raise ValueError(f"قيمة اللون غير صالحة: {value}")
    return raw


def _db_url() -> str:
    url = str(get_settings().database_url or "").strip()
    return url if url.startswith(("postgresql://", "postgres://")) else ""


def _ensure_table(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(_DDL)
    conn.commit()


def _load_setup_institution_name() -> str:
    try:
        from app.services.setup.service import create_setup_service

        rec = create_setup_service()._safe_load()
        if rec and rec.get("institution_name"):
            return str(rec["institution_name"]).strip()
    except Exception:  # noqa: BLE001
        pass
    return ""


def _default_record(tenant_id: str) -> dict[str, Any]:
    base = get_default_branding()
    inst = _load_setup_institution_name() or base.institution_name
    subtitle = "التقرير المؤسسي الرسمي" if inst != base.institution_name else base.report_subtitle
    footer = f"صادر عن {inst}" if inst != base.institution_name else base.approval_footer
    return {
        "tenant_id": tenant_id,
        "institution_name": inst,
        "report_subtitle": subtitle,
        "approval_footer": footer,
        "primary_navy_hex": base.primary_navy_hex,
        "accent_teal_hex": base.accent_teal_hex,
        "accent_gold_hex": base.accent_gold_hex,
        "logo_bytes": None,
        "logo_mime_type": None,
        "logo_width_mm": 18.0,
        "is_custom": False,
    }


def _fetch_raw_record(tenant_id: str) -> dict[str, Any] | None:
    dsn = _db_url()
    if dsn:
        try:
            with psycopg.connect(dsn, connect_timeout=4) as conn:
                _ensure_table(conn)
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT institution_name, report_subtitle, approval_footer,
                               primary_navy_hex, accent_teal_hex, accent_gold_hex,
                               logo_bytes, logo_mime_type, logo_width_mm
                        FROM report_branding_settings
                        WHERE tenant_id = %s
                        """,
                        (tenant_id,),
                    )
                    row = cur.fetchone()
                if row:
                    logo = bytes(row[6]) if row[6] is not None else None
                    return {
                        "tenant_id": tenant_id,
                        "institution_name": str(row[0]),
                        "report_subtitle": str(row[1]),
                        "approval_footer": str(row[2]),
                        "primary_navy_hex": str(row[3]),
                        "accent_teal_hex": str(row[4]),
                        "accent_gold_hex": str(row[5]),
                        "logo_bytes": logo,
                        "logo_mime_type": str(row[7]) if row[7] else None,
                        "logo_width_mm": float(row[8] or 18.0),
                        "is_custom": True,
                    }
        except Exception as exc:  # noqa: BLE001
            logger.warning("تعذر قراءة هوية التقارير من قاعدة البيانات (%s)", type(exc).__name__)
    with _MEM_LOCK:
        cached = _MEM_STORE.get(tenant_id)
        return dict(cached) if cached else None


def _persist_raw_record(record: dict[str, Any]) -> None:
    tenant_id = record["tenant_id"]
    with _MEM_LOCK:
        _MEM_STORE[tenant_id] = dict(record)
    dsn = _db_url()
    if not dsn:
        return
    try:
        with psycopg.connect(dsn, connect_timeout=4) as conn:
            _ensure_table(conn)
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO report_branding_settings (
                        tenant_id, institution_name, report_subtitle, approval_footer,
                        primary_navy_hex, accent_teal_hex, accent_gold_hex,
                        logo_bytes, logo_mime_type, logo_width_mm, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                    ON CONFLICT (tenant_id) DO UPDATE SET
                        institution_name = EXCLUDED.institution_name,
                        report_subtitle = EXCLUDED.report_subtitle,
                        approval_footer = EXCLUDED.approval_footer,
                        primary_navy_hex = EXCLUDED.primary_navy_hex,
                        accent_teal_hex = EXCLUDED.accent_teal_hex,
                        accent_gold_hex = EXCLUDED.accent_gold_hex,
                        logo_bytes = EXCLUDED.logo_bytes,
                        logo_mime_type = EXCLUDED.logo_mime_type,
                        logo_width_mm = EXCLUDED.logo_width_mm,
                        updated_at = NOW()
                    """,
                    (
                        tenant_id,
                        record["institution_name"],
                        record["report_subtitle"],
                        record["approval_footer"],
                        record["primary_navy_hex"],
                        record["accent_teal_hex"],
                        record["accent_gold_hex"],
                        record.get("logo_bytes"),
                        record.get("logo_mime_type"),
                        float(record.get("logo_width_mm", 18.0)),
                    ),
                )
            conn.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("تعذر حفظ هوية التقارير في قاعدة البيانات (%s)", type(exc).__name__)


def _to_view(record: dict[str, Any]) -> BrandingSettingsView:
    logo = record.get("logo_bytes")
    mime = record.get("logo_mime_type") or "image/png"
    data_url = (
        f"data:{mime};base64,{base64.b64encode(logo).decode('ascii')}"
        if logo
        else None
    )
    return BrandingSettingsView(
        tenant_id=record["tenant_id"],
        institution_name=record["institution_name"],
        report_subtitle=record["report_subtitle"],
        approval_footer=record["approval_footer"],
        primary_navy_hex=record["primary_navy_hex"],
        accent_teal_hex=record["accent_teal_hex"],
        accent_gold_hex=record["accent_gold_hex"],
        logo_width_mm=float(record.get("logo_width_mm", 18.0)),
        has_logo=bool(logo),
        logo_data_url=data_url,
        is_custom=bool(record.get("is_custom")),
    )


def get_branding_settings(tenant_id: str) -> BrandingSettingsView:
    """إرجاع إعدادات الهوية الحالية للمستأجر (أو الافتراضية المؤسسية)."""
    rec = _fetch_raw_record(tenant_id) or _default_record(tenant_id)
    return _to_view(rec)


def load_custom_tenant_branding(tenant_id: str) -> ReportBranding | None:
    """إرجاع ReportBranding المخصص للمستأجر عند وجوده، أو None للاعتماد على الافتراضي."""
    rec = _fetch_raw_record(tenant_id)
    if not rec:
        return None
    return ReportBranding(
        institution_name=rec["institution_name"],
        report_subtitle=rec["report_subtitle"],
        approval_footer=rec["approval_footer"],
        placeholder_notice="",
        logo_bytes=rec.get("logo_bytes"),
        logo_width_mm=float(rec.get("logo_width_mm", 18.0)),
        is_placeholder=False,
        primary_navy_hex=rec["primary_navy_hex"],
        accent_teal_hex=rec["accent_teal_hex"],
        accent_gold_hex=rec["accent_gold_hex"],
    )


def save_branding_settings(
    tenant_id: str,
    *,
    institution_name: str,
    report_subtitle: str,
    approval_footer: str,
    primary_navy_hex: str | None = None,
    accent_teal_hex: str | None = None,
    accent_gold_hex: str | None = None,
    logo_width_mm: float = 18.0,
) -> BrandingSettingsView:
    """تحديث الترويسة والتذييل والألوان مع الاحتفاظ بالشعار المرفوع."""
    inst = str(institution_name or "").strip()
    sub = str(report_subtitle or "").strip()
    foot = str(approval_footer or "").strip()
    if not inst or len(inst) > 120:
        raise ValueError("اسم المؤسسة مطلوب ويجب ألا يتجاوز 120 حرفاً.")
    if len(sub) > 160:
        raise ValueError("العنوان الفرعي يجب ألا يتجاوز 160 حرفاً.")
    if len(foot) > 220:
        raise ValueError("نص التذييل يجب ألا يتجاوز 220 حرفاً.")
    width = max(8.0, min(45.0, float(logo_width_mm or 18.0)))

    existing = _fetch_raw_record(tenant_id) or _default_record(tenant_id)
    updated = {
        **existing,
        "tenant_id": tenant_id,
        "institution_name": inst,
        "report_subtitle": sub or "التقرير المؤسسي الرسمي",
        "approval_footer": foot or f"صادر عن {inst}",
        "primary_navy_hex": _clean_hex(primary_navy_hex, existing["primary_navy_hex"]),
        "accent_teal_hex": _clean_hex(accent_teal_hex, existing["accent_teal_hex"]),
        "accent_gold_hex": _clean_hex(accent_gold_hex, existing["accent_gold_hex"]),
        "logo_width_mm": width,
        "is_custom": True,
    }
    _persist_raw_record(updated)
    return _to_view(updated)


def save_branding_logo(
    tenant_id: str,
    raw_bytes: bytes,
    content_type: str | None = None,
) -> BrandingSettingsView:
    """التحقق من ملف الشعار وتحويله إلى PNG نظيف وحفظه للمستأجر."""
    if not raw_bytes:
        raise ValueError("ملف الشعار فارغ.")
    if len(raw_bytes) > MAX_LOGO_BYTES:
        raise ValueError("حجم الشعار يتجاوز الحد الأقصى المسموح (2 ميجابايت).")
    mime = str(content_type or "").split(";")[0].strip().lower()
    if mime and mime not in ALLOWED_LOGO_MIMES:
        raise ValueError("صيغة الشعار غير مدعومة. استخدم PNG أو JPG أو WebP.")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img.verify()
        with Image.open(io.BytesIO(raw_bytes)) as img:
            if img.width > 1200 or img.height > 1200:
                img.thumbnail((1200, 1200))
            converted = img.convert("RGBA")
            buf = io.BytesIO()
            converted.save(buf, format="PNG", optimize=True)
            png_bytes = buf.getvalue()
    except Exception as exc:  # noqa: BLE001
        raise ValueError("تعذر قراءة الصورة؛ تأكد من رفع ملف صورة سليم.") from exc

    existing = _fetch_raw_record(tenant_id) or _default_record(tenant_id)
    updated = {
        **existing,
        "tenant_id": tenant_id,
        "logo_bytes": png_bytes,
        "logo_mime_type": "image/png",
        "is_custom": True,
    }
    _persist_raw_record(updated)
    return _to_view(updated)


def delete_branding_logo(tenant_id: str) -> BrandingSettingsView:
    """حذف الشعار المرفوع مع الإبقاء على بقية إعدادات الترويسة والتذييل."""
    existing = _fetch_raw_record(tenant_id) or _default_record(tenant_id)
    updated = {
        **existing,
        "tenant_id": tenant_id,
        "logo_bytes": None,
        "logo_mime_type": None,
        "is_custom": True,
    }
    _persist_raw_record(updated)
    return _to_view(updated)
