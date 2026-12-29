"""تطبيع غير هدّام للنص العربي/الإنجليزي المخصص للتضمين."""

import re
import unicodedata

_ARABIC_PRESENTATION_FORMS = re.compile(r"[\uFB50-\uFDFF\uFE70-\uFEFF]+")
_BIDI_AND_CONTROL_CHARS = re.compile(
    r"[\u200e\u200f\u202a-\u202e\u2066-\u2069\x01-\x08\x0b\x0e-\x1f\x7f-\x9f]"
)
_HORIZONTAL_WHITESPACE = re.compile(r"[^\S\r\n]+")
_SPACES_AROUND_NEWLINE = re.compile(r" *\n *")
_EXCESSIVE_BLANK_LINES = re.compile(r"\n{3,}")


def normalize_arabic_presentation_forms(text: str) -> str:
    """تحويل أشكال العرض العربية (Presentation Forms) إلى حروف عربية قياسية.

    تُطبّق NFKC حصراً على نطاقي FB50-FDFF وFE70-FEFF دون المساس بالهمزات أو
    التشكيل أو التاء المربوطة في النص القياسي.
    """
    return _ARABIC_PRESENTATION_FORMS.sub(
        lambda match: unicodedata.normalize("NFKC", match.group(0)),
        text,
    )


def strip_bidi_and_control(text: str) -> str:
    """إزالة محارف التحكم الخفية وعلامات الاتجاه (BiDi isolates) من النص."""
    return _BIDI_AND_CONTROL_CHARS.sub("", text)


def normalize_for_embedding(text: str) -> str:
    """إنتاج نص مستقر للتضمين مع حفظ البنية والمعنى.

    لا تُحذف التشكيلات ولا تُوحَّد الهمزات أو التاء المربوطة، لأن ذلك قد يغير
    المصطلح القانوني. يحتفظ نموذج المقطع بالنص الأصلي منفصلاً للاستشهاد.
    """

    normalized = normalize_arabic_presentation_forms(text)
    normalized = strip_bidi_and_control(normalized)
    normalized = unicodedata.normalize("NFC", normalized)
    normalized = normalized.replace("\x0c", "\n\n")
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
    normalized = normalized.replace("\ufeff", "").replace("\u00a0", " ")
    normalized = _HORIZONTAL_WHITESPACE.sub(" ", normalized)
    normalized = _SPACES_AROUND_NEWLINE.sub("\n", normalized)
    normalized = _EXCESSIVE_BLANK_LINES.sub("\n\n", normalized)
    return normalized.strip()
