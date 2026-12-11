"""اختبارات استخراج صيغ الرفع الإضافية وحدودها دون اتصالات أو ملفات حقيقية."""

import sys
from io import BytesIO
from zipfile import ZipFile

import pytest

from app.services.ingestion import extractors
from app.services.ingestion.exceptions import (
    DocumentExtractionError,
    DocumentTooLargeError,
    EmptyDocumentError,
    UnsupportedDocumentTypeError,
)
from app.services.ingestion.identity import sha256_bytes
from app.services.ingestion.loader import UploadDocumentLoader
from app.services.ingestion.tenant_scope import TenantScope
from tests.test_ingestion.conftest import WORD_NAMESPACE, make_docx, make_pdf

SCOPE = TenantScope.trusted_all("tenant-upload-formats")


def test_docx_preserves_arabic_paragraphs_and_table_without_opening_other_parts(monkeypatch):
    data = make_docx(extra=(("../../untrusted.txt", b"never read"),))
    loader = UploadDocumentLoader()
    opened = []
    original_open = ZipFile.open

    def record_open(archive, member, *args, **kwargs):
        opened.append(member.filename)
        return original_open(archive, member, *args, **kwargs)

    monkeypatch.setattr(ZipFile, "open", record_open)
    document = loader.load_upload("لائحة.docx", data, scope=SCOPE)
    assert document.body_text == "المادة 1: وثيقة عربية.\n\nالرسم\tالقيمة\n\n١٠٠"
    assert document.file_hash == sha256_bytes(data) and document.raw_bytes == data
    assert document.metadata.tenant_id == SCOPE.tenant_id
    assert document.metadata.security_level == "داخلي"
    assert document.source_reference.startswith("uploads/") and document.path.suffix == ".docx"
    assert opened == ["word/document.xml"]


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_docx_dtd_is_rejected_before_entity_expansion(encoding):
    data = f"""<?xml version="1.0" encoding="{encoding}"?>
    <!DOCTYPE w:document [<!ENTITY outside SYSTEM "https://invalid.example.test/document">]>
    <w:document xmlns:w="{WORD_NAMESPACE}"><w:body>
      <w:p><w:r><w:t>&outside;</w:t></w:r></w:p>
    </w:body></w:document>""".encode(encoding)
    with pytest.raises(DocumentExtractionError, match="DTD"):
        extractors.extract_docx_text(make_docx(data))


@pytest.mark.parametrize(
    ("setting", "limit"),
    [
        ("_MAX_DOCX_ENTRIES", 0),
        ("_MAX_DOCX_XML_BYTES", 64),
        ("_MAX_XML_DEPTH", 4),
        ("_MAX_TEXT_BYTES", 10),
    ],
)
def test_docx_extraction_limits(setting, limit, monkeypatch):
    monkeypatch.setattr(extractors, setting, limit)
    with pytest.raises(DocumentTooLargeError):
        extractors.extract_docx_text(make_docx())


def test_docx_rejects_duplicate_document_xml():
    with pytest.warns(UserWarning, match="Duplicate name"):
        data = make_docx(extra=(("word/document.xml", b"second copy"),))
    with pytest.raises(DocumentExtractionError, match="جزء متن واحداً"):
        extractors.extract_docx_text(data)


def test_docx_malformed_or_empty_body_is_not_indexed():
    with pytest.raises(DocumentExtractionError):
        extractors.extract_docx_text(make_docx(b"not XML"))
    empty = f'<w:document xmlns:w="{WORD_NAMESPACE}"><w:body/></w:document>'
    with pytest.raises(EmptyDocumentError):
        extractors.extract_docx_text(make_docx(empty.encode()))


def test_pdf_embedded_unicode_extracts_arabic_and_identity_uses_original_bytes(pdf_reader):
    data = make_pdf()
    loader = UploadDocumentLoader()
    document = loader.load_upload(
        "رسوم.pdf", data, scope=SCOPE, media_type=extractors.PDF_MEDIA_TYPE
    )
    assert document.body_text == "لائحة"
    assert document.file_hash == sha256_bytes(data) and document.raw_bytes == data
    assert document.version_id == loader.load_upload("رسوم.pdf", data, scope=SCOPE).version_id


def test_pdf_image_only_is_rejected_and_no_ocr_is_attempted(pdf_reader):
    with pytest.raises(EmptyDocumentError, match="OCR"):
        extractors.extract_pdf_text(make_pdf(image_only=True))


def test_pdf_rejects_encryption(pdf_reader):
    writer = pdf_reader.PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.encrypt("test-password")
    output = BytesIO()
    writer.write(output)
    with pytest.raises(DocumentExtractionError, match="المشفرة"):
        extractors.extract_pdf_text(output.getvalue())


@pytest.mark.parametrize(
    ("limit", "value"),
    [
        ("_MAX_PDF_PAGES", 0),
        ("_MAX_PDF_PAGE_TEXT_BYTES", 0),
        ("_MAX_TEXT_BYTES", 0),
    ],
)
def test_pdf_limits_are_enforced_per_call_without_global_state(
    limit, value, monkeypatch, pdf_reader
):
    """الحدود تفرض داخل الاستدعاء — لا إعداد عالمي يتسرب بين الطلبات."""
    original = getattr(extractors, limit)
    monkeypatch.setattr(extractors, limit, value)
    with pytest.raises(DocumentTooLargeError):
        extractors.extract_pdf_text(make_pdf())
    # إعادة الحد إلى الأصل تجعل الاستخراج يعمل من جديد (لا حالة متبقية)
    monkeypatch.setattr(extractors, limit, original)
    assert extractors.extract_pdf_text(make_pdf())


def test_pdf_is_opt_in_at_runtime_without_a_required_import(monkeypatch):
    monkeypatch.setitem(sys.modules, "pypdf", None)
    with pytest.raises(UnsupportedDocumentTypeError, match="غير متاح"):
        extractors.extract_pdf_text(make_pdf())
