"""إعدادات الهوية المؤسسية والقالب الرسمي لتقارير «بيان» (فصل الهوية عن البيانات).

القواعد الحاكمة:
  - لا يُخترع اسم جامعة أو شعار رسمي أو ختم أو عبارة اعتماد غير معتمدة.
  - عند غياب الهوية المعتمدة تُستخدم هوية تجريبية موسومة بوضوح:
    «نموذج تجريبي — بانتظار الهوية المعتمدة».
  - يمكن استبدال الشعار والاسم والألوان والتذييل عبر تمرير ``ReportBranding``
    مختلف دون أي تعديل على محرك بناء Word.
"""

from __future__ import annotations

from dataclasses import dataclass

PLACEHOLDER_STATUS_TEXT = "نموذج تجريبي — بانتظار الهوية المعتمدة"


@dataclass(frozen=True)
class ReportBranding:
    """مواصفة الهوية البصرية والمؤسسية القابلة للتبديل للتقارير الرسمية."""

    institution_name: str
    report_subtitle: str
    approval_footer: str
    placeholder_notice: str = ""
    logo_bytes: bytes | None = None
    logo_width_mm: float = 16.0
    is_placeholder: bool = True

    # ألوان مستمدة مباشرة من نظام تصميم بيان (frontend/src/styles/bayan-tokens.css)
    primary_navy_hex: str = "0A2342"
    accent_teal_hex: str = "007681"
    accent_gold_hex: str = "D29E2C"
    header_text_hex: str = "FFFFFF"
    table_stripe_bg_hex: str = "F8FAFC"
    soft_callout_bg_hex: str = "EFFBFC"
    warn_callout_bg_hex: str = "FFFBEF"
    border_hex: str = "CBD5E1"
    text_primary_hex: str = "0F172A"
    text_muted_hex: str = "475569"


def get_default_branding() -> ReportBranding:
    """الهوية التجريبية الافتراضية لحين اعتماد الشعار والنص المؤسسي الرسمي."""
    return ReportBranding(
        institution_name="بيان — نموذج تجريبي",
        report_subtitle=PLACEHOLDER_STATUS_TEXT,
        approval_footer=PLACEHOLDER_STATUS_TEXT,
        placeholder_notice=(
            "تنبيه: أُنشئ هذا المستند باستخدام نموذج تجريبي — "
            "بانتظار الهوية المعتمدة والشعار الرسمي من إدارة المشروع."
        ),
        logo_bytes=None,
        is_placeholder=True,
    )
