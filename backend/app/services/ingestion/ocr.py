"""خدمة التعرف الضوئي على الحروف (OCR) لملفات PDF العربية المصوّرة أو التالفة الترميز.

تعمل بسلسلة أولوية ذكية بلا أي ملفات مؤقتة على القرص:
  1. Gemini Native PDF OCR (عبر REST مباشر بـ httpx — يقرأ PDF مباشرة دون الحاجة
     لأدوات نظام خارجية، بدقة عالية جداً للعربية والجداول والتشكيل).
  2. OpenAI / OpenRouter Vision OCR (عبر تحويل الصفحات إلى صور PNG بالذاكرة).
  3. Tesseract المحلي (عبر pypdfium2 + tesseract -l ara+eng عند توفره محلياً).

تحترم إعدادات المؤسسة الحالية (current_ai_config) ومتغير OCR_PROVIDER
(auto | gemini | openai | tesseract | none)، ولا تُجري أي اتصال خارجي
عندما يكون المزوّد ``mock``.
"""

from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
from io import BytesIO

import httpx

from app.core.config import get_settings
from app.core.logging import logger
from app.services.ai_settings.runtime import current_ai_config, runtime_key

_GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta"
_GEMINI_DEFAULT_OCR_MODEL = "gemini-2.5-flash"
_GEMINI_PAGES_PER_BATCH = 8
_OPENAI_PAGES_PER_BATCH = 4
_PAGE_MARKER_RE = re.compile(r"\[\[PAGE\s*:\s*\d+\]\]", re.IGNORECASE)

_OCR_PROMPT = (
    "استخرج النص الكامل من صفحات ملف PDF المرفق بدقة حرفية تامة باللغتين العربية والإنجليزية.\n"
    "قواعد صارمة:\n"
    "1. انقل كل كلمة ورقم وعنوان ومادة وجدول كما ورد في الصفحات دون تلخيص أو حذف أو إعادة صياغة.\n"
    "2. حافظ على ترتيب القراءة العربي الطبيعي وأقواس أرقام المواد مثل: المادة (1):\n"
    "3. حافظ على الجداول بصيغة نصية منظمة واضحة (كل صف في سطر مستقل).\n"
    "4. ضع السطر [[PAGE:N]] قبل بداية كل صفحة (حيث N رقم الصفحة يبدأ من 1).\n"
    "5. أخرج النص المستخرج فقط دون أي مقدمات أو تعليقات."
)


def _split_pdf_batches(
    data: bytes, *, pages_per_batch: int, max_pages: int
) -> list[tuple[int, bytes]]:
    """تقسيم ملف PDF إلى دفعات صفحات بالذاكرة لتجنب بتر مخرجات النموذج."""
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(BytesIO(data), strict=False)
    total = min(len(reader.pages), max_pages)
    if total <= pages_per_batch:
        return [(1, data)]

    batches: list[tuple[int, bytes]] = []
    for start in range(0, total, pages_per_batch):
        writer = PdfWriter()
        for idx in range(start, min(start + pages_per_batch, total)):
            writer.add_page(reader.pages[idx])
        buf = BytesIO()
        writer.write(buf)
        batches.append((start + 1, buf.getvalue()))
    return batches


def _markers_to_form_feeds(text: str) -> str:
    """تحويل علامات [[PAGE:N]] إلى فواصل صفحات قياسية (\\x0c)."""
    parts = [part.strip() for part in _PAGE_MARKER_RE.split(text) if part.strip()]
    if not parts:
        return text.strip()
    return "\x0c".join(parts)


def _resolve_gemini_config() -> tuple[str, str]:
    override = current_ai_config()
    api_key = ""
    model = _GEMINI_DEFAULT_OCR_MODEL
    if override is not None and override.provider.strip().lower() == "gemini":
        api_key = override.api_key.strip()
        if override.llm_model.strip().lower().startswith("gemini"):
            model = override.llm_model.strip()
    if not api_key:
        api_key = (
            runtime_key("gemini")
            or os.getenv("GEMINI_API_KEY", "").strip()
            or os.getenv("GOOGLE_API_KEY", "").strip()
        )
    if model == _GEMINI_DEFAULT_OCR_MODEL:
        env_model = get_settings().llm_model.strip()
        if env_model.lower().startswith("gemini"):
            model = env_model
    return api_key, model


def _ocr_with_gemini(data: bytes, *, max_pages: int) -> str | None:
    api_key, model = _resolve_gemini_config()
    if not api_key:
        return None

    batches = _split_pdf_batches(data, pages_per_batch=_GEMINI_PAGES_PER_BATCH, max_pages=max_pages)
    extracted_batches: list[str] = []
    for start_page, batch_bytes in batches:
        encoded = base64.b64encode(batch_bytes).decode("ascii")
        prompt = _OCR_PROMPT
        if start_page > 1:
            prompt += f"\nابدأ ترقيم [[PAGE:N]] من الصفحة {start_page}."
        payload = {
            "contents": [
                {
                    "parts": [
                        {"inline_data": {"mime_type": "application/pdf", "data": encoded}},
                        {"text": prompt},
                    ]
                }
            ],
            "generationConfig": {"temperature": 0.0, "maxOutputTokens": 8192},
        }
        try:
            response = httpx.post(
                f"{_GEMINI_ENDPOINT}/models/{model}:generateContent",
                headers={"x-goog-api-key": api_key},
                json=payload,
                timeout=90.0,
            )
            response.raise_for_status()
            body = response.json()
            candidates = body.get("candidates") or []
            if not candidates:
                continue
            parts = candidates[0].get("content", {}).get("parts", [])
            text = "".join(str(p.get("text") or "") for p in parts).strip()
            if text:
                extracted_batches.append(_markers_to_form_feeds(text))
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "تعذر تنفيذ OCR عبر Gemini للدفعة %d: %s", start_page, type(exc).__name__
            )
            return None

    joined = "\x0c".join(b for b in extracted_batches if b.strip()).strip()
    return joined or None


def _render_pdf_pages_png(data: bytes, *, max_pages: int, scale: float = 2.5) -> list[bytes]:
    """تصيير صفحات PDF إلى صور PNG بالذاكرة عبر pypdfium2."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(data)
    images: list[bytes] = []
    try:
        total = min(len(doc), max_pages)
        for idx in range(total):
            page = doc[idx]
            bitmap = page.render(scale=scale)
            pil_image = bitmap.to_pil()
            buf = BytesIO()
            pil_image.save(buf, format="PNG")
            images.append(buf.getvalue())
    finally:
        doc.close()
    return images


def _resolve_openai_config() -> tuple[str, str, str]:
    settings = get_settings()
    override = current_ai_config()
    api_key = ""
    base_url = ""
    model = "gpt-4o-mini"
    if override is not None and override.provider.strip().lower() == "openai":
        api_key = override.api_key.strip()
        base_url = override.openai_base_url.strip().rstrip("/")
        if override.llm_model.strip():
            model = override.llm_model.strip()
    if not api_key:
        api_key = runtime_key("openai") or os.getenv("OPENAI_API_KEY", "").strip()
    if not base_url:
        base_url = (
            os.getenv("OPENAI_BASE_URL", "").strip().rstrip("/")
            or settings.openai_base_url.strip().rstrip("/")
            or "https://api.openai.com/v1"
        )
    if (
        model == "gpt-4o-mini"
        and settings.llm_provider.strip().lower() == "openai"
        and settings.llm_model.strip()
    ):
        model = settings.llm_model.strip()
    return api_key, base_url, model


def _ocr_with_openai(data: bytes, *, max_pages: int) -> str | None:
    api_key, base_url, model = _resolve_openai_config()
    if not api_key:
        return None
    try:
        page_images = _render_pdf_pages_png(data, max_pages=max_pages, scale=2.0)
    except Exception as exc:  # noqa: BLE001
        logger.warning("تعذر تصيير صفحات PDF لـ OpenAI Vision OCR: %s", type(exc).__name__)
        return None
    if not page_images:
        return None

    extracted_batches: list[str] = []
    for start in range(0, len(page_images), _OPENAI_PAGES_PER_BATCH):
        batch = page_images[start : start + _OPENAI_PAGES_PER_BATCH]
        content: list[dict[str, object]] = [
            {
                "type": "text",
                "text": _OCR_PROMPT + f"\nابدأ ترقيم [[PAGE:N]] من الصفحة {start + 1}.",
            }
        ]
        for png in batch:
            b64 = base64.b64encode(png).decode("ascii")
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{b64}"},
                }
            )
        try:
            response = httpx.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": model,
                    "temperature": 0.0,
                    "max_tokens": 4096,
                    "messages": [{"role": "user", "content": content}],
                },
                timeout=90.0,
            )
            response.raise_for_status()
            choices = response.json().get("choices") or []
            if not choices:
                continue
            text = str(choices[0].get("message", {}).get("content") or "").strip()
            if text:
                extracted_batches.append(_markers_to_form_feeds(text))
        except Exception as exc:  # noqa: BLE001
            logger.warning("تعذر تنفيذ OCR عبر OpenAI Vision: %s", type(exc).__name__)
            return None

    joined = "\x0c".join(b for b in extracted_batches if b.strip()).strip()
    return joined or None


def _available_tesseract_lang() -> str | None:
    if not shutil.which("tesseract"):
        return None
    try:
        proc = subprocess.run(
            ["tesseract", "--list-langs"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        raw_langs = (proc.stdout + "\n" + proc.stderr).splitlines()
        langs = {line.strip() for line in raw_langs if line.strip()}
        if "ara" in langs and "eng" in langs:
            return "ara+eng"
        if "ara" in langs:
            return "ara"
        if "eng" in langs:
            return "eng"
    except Exception:  # noqa: BLE001
        return None
    return None


def _ocr_with_tesseract(data: bytes, *, max_pages: int) -> str | None:
    lang = _available_tesseract_lang()
    if not lang:
        return None
    try:
        page_images = _render_pdf_pages_png(data, max_pages=max_pages, scale=3.0)
    except Exception as exc:  # noqa: BLE001
        logger.warning("تعذر تصيير صفحات PDF لـ Tesseract OCR: %s", type(exc).__name__)
        return None

    pages: list[str] = []
    for png in page_images:
        try:
            proc = subprocess.run(
                ["tesseract", "stdin", "stdout", "-l", lang, "--oem", "1", "--psm", "6"],
                input=png,
                capture_output=True,
                timeout=30,
                check=False,
            )
            if proc.returncode == 0:
                text = proc.stdout.decode("utf-8", errors="ignore").strip()
                if text:
                    pages.append(text)
        except Exception as exc:  # noqa: BLE001
            logger.warning("فشل Tesseract على إحدى الصفحات: %s", type(exc).__name__)
            continue
    return "\x0c".join(pages) if pages else None


def ocr_pdf_bytes(data: bytes, *, max_pages: int = 150) -> str | None:
    """استخراج نص PDF عبر أنسب محرك OCR متاح دون كتابة ملفات مؤقتة."""
    mode = os.getenv("OCR_PROVIDER", "auto").strip().lower()
    if mode == "none":
        return None

    override = current_ai_config()
    active_provider = (
        override.provider.strip().lower()
        if override is not None
        else get_settings().llm_provider.strip().lower()
    )

    if mode == "gemini":
        return _ocr_with_gemini(data, max_pages=max_pages)
    if mode == "openai":
        return _ocr_with_openai(data, max_pages=max_pages)
    if mode == "tesseract":
        return _ocr_with_tesseract(data, max_pages=max_pages)

    # الوضع التلقائي (auto):
    # - لا اتصالات خارجية عندما يكون المزوّد mock (بيئة الاختبارات وCI).
    if active_provider == "mock":
        return None

    if active_provider == "gemini":
        result = _ocr_with_gemini(data, max_pages=max_pages)
        if result:
            return result
    elif active_provider == "openai":
        result = _ocr_with_openai(data, max_pages=max_pages)
        if result:
            return result
    else:
        # ollama أو مزوّد محلي: جرّب أي مفتاح سحابي إن وُجد ثم Tesseract المحلي
        result = _ocr_with_gemini(data, max_pages=max_pages) or _ocr_with_openai(
            data, max_pages=max_pages
        )
        if result:
            return result

    return _ocr_with_tesseract(data, max_pages=max_pages)
