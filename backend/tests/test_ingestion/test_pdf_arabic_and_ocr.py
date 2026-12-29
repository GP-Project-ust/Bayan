"""اختبارات استخراج PDF العربي، تطبيع أشكال العرض، التقطيع بأرقام الصفحات، وخدمة OCR."""

from __future__ import annotations

from types import SimpleNamespace

from app.services.ingestion import extractors, ocr
from app.services.ingestion.chunker import ArabicDocumentChunker
from app.services.ingestion.loader import UploadDocumentLoader
from app.services.ingestion.normalizer import (
    normalize_arabic_presentation_forms,
    normalize_for_embedding,
)
from app.services.ingestion.tenant_scope import TenantScope
from tests.test_ingestion.conftest import make_pdf

SCOPE = TenantScope.trusted_all("tenant-arabic-ocr")


def test_arabic_presentation_forms_and_bidi_normalization():
    # أشكال عرض عربية (ﻻ + ﺍ + ﻟ) + محارف اتجاه خفية
    raw = "\u202b\ufefb\ufe8d\ufe91\u2066 المادّة \u20691\u202c"
    assert normalize_arabic_presentation_forms("\ufefb\ufe8d") == "لاا"
    cleaned = normalize_for_embedding(raw)
    assert "\u202b" not in cleaned and "\u2066" not in cleaned
    assert "المادّة" in cleaned


def test_corrupted_arabic_pdf_detection():
    garbled = "اً\x01 أكاديمياً جماًت برناًمعة اليمن الأهلية"
    assert extractors.is_pdf_text_corrupted(garbled) is True
    assert extractors.is_pdf_text_corrupted("(cid:1) نص مكسور") is True
    assert extractors.is_pdf_text_corrupted("لائحة القبول والتسجيل والتحويل.") is False


def test_chunker_detects_parenthesized_and_ordinal_articles_with_page_numbers():
    body = (
        "لائحة القبول والتسجيل\n\n"
        "المادة (1): تعريفات عامة للجامعة واللائحة.\n\n"
        "المادة الأولى: تسري أحكام هذه اللائحة على جميع الطلبة.\n"
        "\x0c\n"
        "المادة (2): يشترط للقبول الحصول على الشهادة الثانوية.\n"
        "\x0c\n"
        "المادة (3) - مدة الدراسة أربع سنوات."
    )
    loader = UploadDocumentLoader()
    document = loader.load_upload("لائحة.txt", body.encode("utf-8"), scope=SCOPE)
    chunks = ArabicDocumentChunker().chunk(document)

    article_map = {c.article_id: c for c in chunks if c.article_id}
    assert "المادة (1)" in article_map
    assert "المادة الأولى" in article_map
    assert "المادة (2)" in article_map
    assert "المادة (3)" in article_map

    assert article_map["المادة (1)"].page_number == 1
    assert article_map["المادة الأولى"].page_number == 1
    assert article_map["المادة (2)"].page_number == 2
    assert article_map["المادة (3)"].page_number == 3
    assert all("\x0c" not in c.content for c in chunks)


def test_scanned_pdf_triggers_gemini_ocr_and_produces_indexed_chunks(monkeypatch):
    scanned_pdf = make_pdf(image_only=True)

    monkeypatch.setenv("OCR_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")

    def fake_post(url, *, headers, json, timeout):
        assert ":generateContent" in url
        assert headers["x-goog-api-key"] == "test-gemini-key"
        parts = json["contents"][0]["parts"]
        assert parts[0]["inline_data"]["mime_type"] == "application/pdf"
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": (
                                        "[[PAGE:1]]\n"
                                        "المادة (1): تمنح الجامعة درجة البكالوريوس.\n"
                                        "[[PAGE:2]]\n"
                                        "المادة (2): الحد الأدنى لكلية الطب 80%."
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(ocr.httpx, "post", fake_post)
    monkeypatch.setattr(extractors, "_extract_with_pdftotext", lambda _data: None)

    loader = UploadDocumentLoader()
    doc = loader.load_upload(
        "لائحة_مصورة.pdf",
        scanned_pdf,
        scope=SCOPE,
        media_type=extractors.PDF_MEDIA_TYPE,
        security_level="عام",
    )
    chunks = ArabicDocumentChunker().chunk(doc)
    articles = {c.article_id: c for c in chunks if c.article_id}
    assert "المادة (1)" in articles and articles["المادة (1)"].page_number == 1
    assert "المادة (2)" in articles and articles["المادة (2)"].page_number == 2
    assert "80%" in articles["المادة (2)"].normalized_content


def test_corrupted_pypdf_falls_back_to_ocr_when_pdftotext_unavailable(monkeypatch):
    valid_pdf = make_pdf()
    monkeypatch.setattr(extractors, "is_pdf_text_corrupted", lambda _text: True)
    monkeypatch.setattr(extractors, "_extract_with_pdftotext", lambda _data: None)
    monkeypatch.setattr(
        extractors,
        "ocr_pdf_bytes",
        lambda _data, max_pages=150: "المادة (1): نص مستخرج بنجاح عبر OCR.",
    )
    result = extractors.extract_pdf_text(valid_pdf)
    assert "المادة (1): نص مستخرج بنجاح عبر OCR." == result
