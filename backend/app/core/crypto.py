"""تشفير الاعتمادات السرية بـ AEAD (AES-256-GCM) لربط قواعد البيانات ومفاتيح المزوّدين.

القواعد الأمنية:
  - كل قيمة مشفّرة تُربط ببيانات مصاحبة موثّقة (AAD) تحتوي معرّف المؤسسة والغرض
    حتى لا يمكن نقل النص المشفّر بين مستأجرين أو حقول مختلفة.
  - لكل عملية تشفير رقم عشوائي فريد (nonce) بطول 96 بت (12 بايت).
  - صيغة التخزين: ``v1:<urlsafe_base64(nonce + ciphertext_and_tag)>``.
  - لا تُسجَّل ولا تُعاد القيمة الأصلية أبداً في السجلات أو استجابات API.
"""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings

_PREFIX = "v1:"
_NONCE_BYTES = 12


class CryptoError(ValueError):
    """خطأ منضبط في تشفير أو فك تشفير الاعتمادات."""


class CryptoConfigurationError(CryptoError):
    """مفتاح التشفير الرئيسي غير مضبوط أو غير صالح."""


def _derive_key(raw_key: str) -> bytes:
    """تحويل المفتاح النصي (hex 64 / base64url 32B / عبارة سرية) إلى مفتاح 256-bit."""
    cleaned = (raw_key or "").strip()
    if not cleaned:
        raise CryptoConfigurationError(
            "مفتاح التشفير الرئيسي BAYAN_MASTER_KEY غير مضبوط في متغيرات البيئة."
        )
    # 1) 64-char hex -> 32 bytes
    if len(cleaned) == 64:
        try:
            return bytes.fromhex(cleaned)
        except ValueError:
            pass
    # 2) base64url / base64 -> 32 bytes
    try:
        padded = cleaned + "=" * (-len(cleaned) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
        if len(decoded) == 32:
            return decoded
    except Exception:  # noqa: BLE001
        pass
    # 3) اشتقاق حتمي بطول 32 بايت من العبارة السرية مع فاصل نطاق
    return hashlib.sha256(b"bayan-aead-v1:" + cleaned.encode("utf-8")).digest()


def resolve_master_key(*, allow_dev_fallback: bool = True) -> bytes:
    """قراءة المفتاح الرئيسي من الإعدادات؛ مع ارتداد تطويري محلي فقط عند غيابه."""
    settings = get_settings()
    configured = (settings.bayan_master_key or "").strip()
    if configured:
        return _derive_key(configured)
    if allow_dev_fallback and (
        settings.llm_provider.strip().lower() == "mock" or settings.enable_playground
    ):
        seed = settings.database_url or "bayan-local-dev"
        return _derive_key(f"bayan-dev-fallback:{seed}")
    raise CryptoConfigurationError(
        "مفتاح التشفير الرئيسي BAYAN_MASTER_KEY مطلوب لحفظ الاعتمادات في بيئة الإنتاج."
    )


def build_aad(*, tenant_id: str, purpose: str) -> bytes:
    """بناء AAD قياسي يربط النص المشفّر بالمؤسسة والغرض."""
    t = (tenant_id or "").strip()
    p = (purpose or "").strip()
    if not t or not p:
        raise CryptoError("يلزم تحديد tenant_id وpurpose لبناء AAD.")
    return f"bayan:v1:tenant={t}:purpose={p}".encode("utf-8")


def encrypt_secret(
    plaintext: str,
    *,
    aad: bytes | str,
    master_key: str | bytes | None = None,
) -> str:
    """تشفير نص سري باستخدام AES-256-GCM وإرجاع سلسلة v1:<base64url>."""
    if not isinstance(plaintext, str):
        raise CryptoError("القيمة المطلوب تشفيرها يجب أن تكون نصية.")
    key = (
        master_key
        if isinstance(master_key, bytes) and len(master_key) == 32
        else (_derive_key(master_key) if isinstance(master_key, str) else resolve_master_key())
    )
    aad_bytes = aad.encode("utf-8") if isinstance(aad, str) else aad
    nonce = os.urandom(_NONCE_BYTES)
    ct = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), aad_bytes)
    encoded = base64.urlsafe_b64encode(nonce + ct).decode("ascii")
    return f"{_PREFIX}{encoded}"


def decrypt_secret(
    token: str,
    *,
    aad: bytes | str,
    master_key: str | bytes | None = None,
) -> str:
    """فك تشفير سلسلة v1:<base64url> مع التحقق الصارم من سلامة التوقيع والـ AAD."""
    if not isinstance(token, str) or not token.startswith(_PREFIX):
        raise CryptoError("صيغة النص المشفّر غير صالحة.")
    key = (
        master_key
        if isinstance(master_key, bytes) and len(master_key) == 32
        else (_derive_key(master_key) if isinstance(master_key, str) else resolve_master_key())
    )
    aad_bytes = aad.encode("utf-8") if isinstance(aad, str) else aad
    raw_b64 = token[len(_PREFIX) :]
    try:
        blob = base64.urlsafe_b64decode(raw_b64.encode("ascii"))
    except Exception as exc:  # noqa: BLE001
        raise CryptoError("تعذر فك ترميز النص المشفّر.") from exc
    if len(blob) <= _NONCE_BYTES + 16:
        raise CryptoError("طول النص المشفّر غير صالح.")
    nonce, ct = blob[:_NONCE_BYTES], blob[_NONCE_BYTES:]
    try:
        plain = AESGCM(key).decrypt(nonce, ct, aad_bytes)
    except InvalidTag as exc:
        raise CryptoError("فشل التحقق من سلامة الاعتماد المشفّر أو عدم تطابق السياق (AAD).") from exc
    return plain.decode("utf-8")


def mask_secret(value: str | None) -> str:
    """إخفاء القيمة السرية عند العرض دون كشف محتواها."""
    text = (value or "").strip()
    if not text:
        return ""
    if len(text) <= 4:
        return "••••"
    return f"••••{text[-4:]}"
