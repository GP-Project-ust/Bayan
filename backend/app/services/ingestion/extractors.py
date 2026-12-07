"""استخراج متن DOCX وPDF دون فتح موارد خارجية أو استخراج ملفات إلى القرص."""

import zlib
from inspect import signature
from io import BytesIO
from xml.parsers import expat
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from app.services.ingestion.exceptions import (
    DocumentExtractionError,
    DocumentTooLargeError,
    EmptyDocumentError,
    UnsupportedDocumentTypeError,
)

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PDF_MEDIA_TYPE = "application/pdf"
_MAX_DOCX_ENTRIES = 512
_MAX_DOCX_XML_BYTES = 4 * 1024 * 1024
_MAX_XML_DEPTH = 96
_MAX_TEXT_BYTES = 2 * 1024 * 1024
_MAX_PDF_PAGES = 50
_MAX_PDF_XREF_ENTRIES = 4096
_MAX_PDF_STREAM_BYTES = 4 * 1024 * 1024
_DOCUMENT_XML = "word/document.xml"
_WORD_NAMESPACES = frozenset(
    {
        "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
        "http://purl.oclc.org/ooxml/wordprocessingml/main",
    }
)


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


def extract_pdf_text(data: bytes) -> str:
    if not data.startswith(b"%PDF-"):
        raise UnsupportedDocumentTypeError("محتوى الملف لا يطابق صيغة PDF")
    try:
        from pypdf import Configuration, PdfReader, apply_configuration
        from pypdf.errors import LimitReachedError
    except ImportError as exc:
        raise UnsupportedDocumentTypeError("قارئ PDF نصي متوافق غير متاح") from exc
    if "xref_stream_maximum_entries" not in signature(PdfReader).parameters:
        raise UnsupportedDocumentTypeError("نسخة قارئ PDF لا تدعم حدود الاستخراج المطلوبة")
    try:
        limits = Configuration(
            maximum_declared_stream_length=_MAX_PDF_STREAM_BYTES,
            array_based_stream_maximum_output_length=_MAX_PDF_STREAM_BYTES,
            brotli_maximum_output_length=_MAX_PDF_STREAM_BYTES,
            lzw_maximum_output_length=_MAX_PDF_STREAM_BYTES,
            run_length_maximum_output_length=_MAX_PDF_STREAM_BYTES,
            zlib_maximum_output_length=_MAX_PDF_STREAM_BYTES,
            stream_decoding_work_maximum_length=4 * _MAX_PDF_STREAM_BYTES,
            stream_parsing_work_maximum_count=250_000,
            page_tree_maximum_entries=512,
            page_tree_maximum_page_entries=_MAX_PDF_PAGES,
            xform_maximum_invocations_per_extraction=128,
            jbig2dec_binary=None,
        )
    except TypeError as exc:
        raise UnsupportedDocumentTypeError("نسخة قارئ PDF لا تدعم حدود الاستخراج المطلوبة") from exc

    try:
        # إعداد خاص بعملية الاستخراج فقط؛ لا نعدل الإعداد العام أو نستدعي قارئ صور خارجي.
        with (
            apply_configuration(limits),
            PdfReader(
                BytesIO(data), strict=True, xref_stream_maximum_entries=_MAX_PDF_XREF_ENTRIES
            ) as reader,
        ):
            if reader.is_encrypted:
                raise DocumentExtractionError("ملفات PDF المشفرة غير مدعومة")
            if len(reader.pages) > _MAX_PDF_PAGES:
                raise DocumentTooLargeError("عدد صفحات PDF يتجاوز الحد المسموح")
            pages: list[str] = []
            text_bytes = 0
            for page in reader.pages:
                value = page.extract_text().strip()
                if not value:
                    continue
                if "\x00" in value:
                    raise DocumentExtractionError("يتضمن PDF نصاً غير صالح")
                text_bytes += len(value.encode("utf-8")) + (2 if pages else 0)
                if text_bytes > _MAX_TEXT_BYTES:
                    raise DocumentTooLargeError("حجم النص المستخرج من PDF يتجاوز الحد المسموح")
                pages.append(value)
    except LimitReachedError as exc:
        raise DocumentTooLargeError("يتجاوز ملف PDF حدود الاستخراج النصي") from exc
    except (DocumentExtractionError, DocumentTooLargeError):
        raise
    except Exception as exc:  # حدود محلل ملفات خارجية؛ لا نكشف تفاصيله للمستخدم.
        raise DocumentExtractionError("تعذر استخراج نص من ملف PDF صالح") from exc
    if not pages:
        raise EmptyDocumentError("لا يحتوي PDF نصاً قابلاً للاستخراج؛ لا يُستخدم OCR")
    return "\n\n".join(pages)
