"""تجزئة كلمات المرور والتحقق منها — PBKDF2-HMAC-SHA256 من المكتبة القياسية.

اختيار PBKDF2 عمداً بدل bcrypt/argon2:
  1) صفر اعتماديات جديدة على حزمة الدالة السحابية النحيفة (ADR: النحافة إلزامية)
  2) معيار NIST معتمد؛ OASP يوصي بـ PBKDF2-HMAC-SHA256 مع ≥ 240,000 تكرار
  3) ملح عشوائي 16 بايت لكل مستخدم — لا جدول قوس قزح ولا كلمة مرور مكررة

الصيغة المخزنة: pbkdf2_sha256$<iterations>$<salt_b64>$<hash_b64>
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

_ALGORITHM = "pbkdf2_sha256"
DEFAULT_ITERATIONS = 240_000
_SALT_BYTES = 16

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


def hash_password(password: str, *, iterations: int = DEFAULT_ITERATIONS) -> str:
    """تجزئة كلمة مرور بملح عشوائي — صيغة قابلة للتحقق لاحقاً بلا السر الخام."""
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise ValueError(
            f"طول كلمة المرور يجب أن يكون بين {MIN_PASSWORD_LENGTH} و{MAX_PASSWORD_LENGTH}."
        )
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return "$".join(
        (
            _ALGORITHM,
            str(iterations),
            base64.b64encode(salt).decode("ascii"),
            base64.b64encode(digest).decode("ascii"),
        )
    )


def verify_password(password: str, stored: str) -> bool:
    """تحقق ثابت الزمن (hmac.compare_digest) ضد الصيغة المخزنة.

    يعيد False لأي صيغة غير قابلة للتحليل بدل رفع استثناء — كي لا يميّز
    المهاجم بين «مستخدم غير موجود» و«كلمة مرور خاطئة» من شكل الرد.
    """
    try:
        algorithm, iterations_s, salt_b64, hash_b64 = stored.split("$")
        if algorithm != _ALGORITHM:
            return False
        iterations = int(iterations_s)
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
    except (ValueError, TypeError):
        return False
    candidate = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations
    )
    return hmac.compare_digest(candidate, expected)


def validate_password_policy(password: str) -> None:
    """سياسة الحد الأدنى لكلمة المرور: طول 8+ وحرف واحد على الأقل ورقم واحد."""
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise ValueError(
            f"طول كلمة المرور يجب أن يكون بين {MIN_PASSWORD_LENGTH} و{MAX_PASSWORD_LENGTH}."
        )
    if not any(ch.isalpha() for ch in password):
        raise ValueError("كلمة المرور يجب أن تتضمن حرفاً واحداً على الأقل.")
    if not any(ch.isdigit() for ch in password):
        raise ValueError("كلمة المرور يجب أن تتضمن رقماً واحداً على الأقل.")
