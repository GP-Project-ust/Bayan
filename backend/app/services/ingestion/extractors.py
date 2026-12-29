"""استخراج متن DOCX وPDF دون فتح موارد خارجية أو استخراج ملفات إلى القرص."""

import re
import shutil
import subprocess
import zlib
from io import BytesIO
from xml.parsers import expat
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from app.services.ingestion.exceptions import (
    DocumentExtractionError,
    DocumentTooLargeError,
    EmptyDocumentError,
    UnsupportedDocumentTypeError,
)
from app.services.ingestion.normalizer import (
    normalize_arabic_presentation_forms,
    strip_bidi_and_control,
)
from app.services.ingestion.ocr import ocr_pdf_bytes

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PDF_MEDIA_TYPE = "application/pdf"
_MAX_DOCX_ENTRIES = 512
_MAX_DOCX_XML_BYTES = 8 * 1024 * 1024
_MAX_XML_DEPTH = 96
_MAX_TEXT_BYTES = 10 * 1024 * 1024
_MAX_PDF_PAGES = 150
# سقف نص الصفحة الواحدة — حماية إضافية ضد قنابل فك الضغط داخل PDF
_MAX_PDF_PAGE_TEXT_BYTES = 256 * 1024
_DOCUMENT_XML = "word/document.xml"
_WORD_NAMESPACES = frozenset(
    {
        "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
        "http://purl.oclc.org/ooxml/wordprocessingml/main",
    }
)

_CONTROL_CHAR_RE = re.compile(r"[\x01-\x08\x0e-\x1f\x7f-\x9f\ufffd\ue000-\uf8ff]")
_CID_ARTIFACT_RE = re.compile(r"\(cid:\d+\)")
# علامة تلف ترميز شائعة في ملفات PDF العربية: تنوين فتح ملتصق داخل كلمة عربية
_BROKEN_ARABIC_LIGATURE_RE = re.compile(r"اً[\u0621-\u064A]")
_FLIPPED_ARABIC_PARENS_RE = re.compile(r"\)\s*([0-9٠-٩A-Za-z]+)\s*\(")
_BIDI_COLON_PAREN_RE = re.compile(r"\(\s*([\u064B-\u065F]?)\s*:\s*\)\s*([0-9٠-٩A-Za-z]+)")
_BIDI_EMPTY_PAREN_RE = re.compile(r"\(\s+\)\s*([0-9٠-٩A-Za-z]+)")


def extract_docx_text(data: bytes) -> str:
    if not data.startswith(b"PK\x03\x04"):
        raise UnsupportedDocumentTypeError("محتوى الملف لا يطابق صيغة DOCX")
    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > _MAX_DOCX_ENTRIES:
                raise DocumentTooLargeError("يتجاوز عدد أجزاء DOCX الحد المسموح")
            matches = [entry for entry in entries if entry.filename == _DOCUMENT_XML]
            if len(matches) != 1:
                raise DocumentExtractionError("يجب أن يتضمن DOCX جزء متن واحداً")
            entry = matches[0]
            if entry.flag_bits & 1 or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
                raise DocumentExtractionError("جزء متن DOCX مشفر أو غير مدعوم")
            if entry.file_size > _MAX_DOCX_XML_BYTES:
                raise DocumentTooLargeError("حجم متن DOCX بعد فك الضغط يتجاوز الحد المسموح")
            # اقرأ العضو المحدد فقط؛ لا تتبع العلاقات ولا تستخدم extract أو extractall.
            with archive.open(entry) as stream:
                xml = stream.read(_MAX_DOCX_XML_BYTES + 1)
            if len(xml) > _MAX_DOCX_XML_BYTES:
                raise DocumentTooLargeError("حجم متن DOCX بعد فك الضغط يتجاوز الحد المسموح")
        return _extract_word_xml(xml)
    except (
        BadZipFile, EOFError, LookupError, OSError, RuntimeError, ValueError, expat.ExpatError,
        zlib.error,
    ) as exc:
        raise DocumentExtractionError("تعذر قراءة متن DOCX صالح") from exc


def _extract_word_xml(xml: bytes) -> str:
    parser = expat.ParserCreate(namespace_separator="|")
    stack: list[str] = []
    pieces: list[str] = []
    body_seen = False
    paragraph_depth = 0
    prefix = ""
    text_bytes = 0

    def append(value: str) -> None:
        nonlocal text_bytes
        text_bytes += len(value.encode("utf-8"))
        if text_bytes > _MAX_TEXT_BYTES:
            raise DocumentTooLargeError("حجم النص المستخرج من DOCX يتجاوز الحد المسموح")
        pieces.append(value)

    def reject_dtd(*_args):
        raise DocumentExtractionError("تعريفات DTD والكيانات الخارجية ممنوعة في DOCX")

    def inside_body() -> bool:
        return len(stack) > 1 and stack[1] == prefix + "body"

    def start(name: str, _attributes: dict[str, str]) -> None:
        nonlocal prefix, body_seen, paragraph_depth
        if not stack:
            namespace, _, local_name = name.rpartition("|")
            if namespace not in _WORD_NAMESPACES or local_name != "document":
                raise DocumentExtractionError("جزء متن DOCX غير صالح")
            prefix = namespace + "|"
        if len(stack) == 1 and name == prefix + "body":
            if body_seen:
                raise DocumentExtractionError("جزء متن DOCX مكرر")
            body_seen = True
        if len(stack) >= _MAX_XML_DEPTH:
            raise DocumentTooLargeError("تداخل عناصر DOCX يتجاوز الحد المسموح")
        stack.append(name)
        if inside_body():
            if name == prefix + "p":
                paragraph_depth += 1
            elif paragraph_depth and stack[-2] == prefix + "r":
                if name == prefix + "tab":
                    append("\t")
                elif name in (prefix + "br", prefix + "cr"):
                    append("\n")

    def end(name: str) -> None:
        nonlocal paragraph_depth
        if paragraph_depth and name == prefix + "p":
            append("\n\n")
            paragraph_depth -= 1
        stack.pop()

    def text(value: str) -> None:
        if paragraph_depth and stack[-1] == prefix + "t":
            append(value)

    parser.StartDoctypeDeclHandler = reject_dtd
    parser.ExternalEntityRefHandler = reject_dtd
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = text
    parser.Parse(xml, True)
    if not body_seen:
        raise DocumentExtractionError("جزء متن DOCX مفقود")
    extracted = "".join(pieces).strip()
    if not extracted:
        raise EmptyDocumentError("لا يحتوي DOCX نصاً قابلاً للفهرسة")
    return extracted


def is_pdf_text_corrupted(text: str) -> bool:
    """كشف تلف الترميز العربي في نص PDF (مثل محارف تحكم أو ترميز CMap مكسور)."""
    if not text or not text.strip():
        return True
    if _CONTROL_CHAR_RE.search(text):
        return True
    if _CID_ARTIFACT_RE.search(text):
        return True
    if len(_BROKEN_ARABIC_LIGATURE_RE.findall(text)) >= 3:
        return True
    return False


def _clean_pdf_text(text: str) -> str:
    """تنظيف نص PDF المستخرج مع الحفاظ على فواصل الصفحات (\\x0c)."""
    cleaned = normalize_arabic_presentation_forms(text)
    cleaned = strip_bidi_and_control(cleaned)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _BIDI_COLON_PAREN_RE.sub(r"(\2): \1", cleaned)
    cleaned = _BIDI_EMPTY_PAREN_RE.sub(r"(\1) ", cleaned)
    cleaned = _FLIPPED_ARABIC_PARENS_RE.sub(r"(\1)", cleaned)
    pages = [page.strip() for page in cleaned.split("\x0c")]
    # إزالة الصفحات الفارغة في النهاية فقط للحفاظ على ترقيم الصفحات
    while pages and not pages[-1]:
        pages.pop()
    if not pages:
        return ""
    if len(pages) == 1:
        return pages[0]
    return "\n\x0c\n".join(pages)


def _extract_with_pdftotext(data: bytes) -> str | None:
    """استخراج احتياطي عبر pdftotext (poppler) بالذاكرة بلا ملفات مؤقتة."""
    if not shutil.which("pdftotext"):
        return None
    try:
        proc = subprocess.run(
            ["pdftotext", "-enc", "UTF-8", "-", "-"],
            input=data,
            capture_output=True,
            timeout=15,
            check=False,
        )
        if proc.returncode != 0:
            return None
        text = proc.stdout.decode("utf-8", errors="replace")
        if "\x00" in text:
            return None
        cleaned = _clean_pdf_text(text)
        if not cleaned or is_pdf_text_corrupted(cleaned):
            return None
        if len(cleaned.encode("utf-8")) > _MAX_TEXT_BYTES:
            raise DocumentTooLargeError("حجم النص المستخرج من PDF يتجاوز الحد المسموح")
        return cleaned
    except DocumentTooLargeError:
        raise
    except Exception:  # noqa: BLE001
        return None


def extract_pdf_text(data: bytes) -> str:
    """استخراج نص PDF العربي/الإنجليزي بحدود أمان صارمة مع دعم OCR التلقائي.

    مراحل الاستخراج:
      1. pypdf (strict=False) مع فحص التشفير وسقف الصفحات وسقف حجم النص.
      2. عند اكتشاف ملف مصوّر (بلا نص) أو ترميز عربي تالف:
         - pdftotext (poppler) إن كان متاحاً في النظام.
         - خدمة OCR متعددة المزوّدين (Gemini Native PDF / OpenAI Vision / Tesseract).
    """
    if not data.startswith(b"%PDF-"):
        raise UnsupportedDocumentTypeError("محتوى الملف لا يطابق صيغة PDF")
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError as exc:
        raise UnsupportedDocumentTypeError("قارئ PDF نصي متوافق غير متاح") from exc

    try:
        reader = PdfReader(BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise DocumentExtractionError("ملفات PDF المشفرة غير مدعومة")
        if len(reader.pages) > _MAX_PDF_PAGES:
            raise DocumentTooLargeError(
                f"عدد صفحات PDF يتجاوز الحد المسموح ({_MAX_PDF_PAGES} صفحة)"
            )

        raw_pages: list[str] = []
        has_any_text = False
        text_bytes = 0
        for page in reader.pages:
            value = (page.extract_text() or "").strip()
            if "\x00" in value:
                raise DocumentExtractionError("يتضمن PDF نصاً غير صالح")
            if value:
                has_any_text = True
                page_bytes = len(value.encode("utf-8"))
                if page_bytes > _MAX_PDF_PAGE_TEXT_BYTES:
                    raise DocumentTooLargeError("نص صفحة PDF يتجاوز الحد المسموح")
                text_bytes += page_bytes + (1 if raw_pages else 0)
                if text_bytes > _MAX_TEXT_BYTES:
                    raise DocumentTooLargeError("حجم النص المستخرج من PDF يتجاوز الحد المسموح")
            raw_pages.append(value)
    except (DocumentExtractionError, DocumentTooLargeError):
        raise
    except PdfReadError as exc:
        raise DocumentExtractionError("بنية ملف PDF غير صالحة للاستخراج النصي") from exc
    except Exception as exc:  # noqa: BLE001 — حدود محلل ملفات خارجية؛ لا نكشف تفاصيله للمستخدم
        raise DocumentExtractionError("تعذر استخراج نص PDF بشكل آمن") from exc

    pypdf_joined = (
        raw_pages[0] if len(raw_pages) == 1 else "\x0c".join(raw_pages)
    ) if has_any_text else ""

    if has_any_text and not is_pdf_text_corrupted(pypdf_joined):
        cleaned = _clean_pdf_text(pypdf_joined)
        if cleaned:
            return cleaned

    # الطبقة الاحتياطية 1: pdftotext (تعالج ملفات Word العربية ذات CMap المركّب)
    poppler_text = _extract_with_pdftotext(data)
    if poppler_text:
        return poppler_text

    # الطبقة الاحتياطية 2: خدمة OCR (للملفات المصوّرة أو التي تعذر فك ترميزها)
    ocr_raw = ocr_pdf_bytes(data, max_pages=_MAX_PDF_PAGES)
    if ocr_raw:
        ocr_cleaned = _clean_pdf_text(ocr_raw)
        if ocr_cleaned:
            if len(ocr_cleaned.encode("utf-8")) > _MAX_TEXT_BYTES:
                raise DocumentTooLargeError("حجم النص المستخرج عبر OCR يتجاوز الحد المسموح")
            return ocr_cleaned

    raise EmptyDocumentError(
        "لا يحتوي PDF نصاً قابلاً للفهرسة أو أن ترميزه العربي تالف — "
        "فعّل خدمة OCR (Gemini/OpenAI أو Tesseract العربية) لمعالجة المستندات المصوّرة"
    )
