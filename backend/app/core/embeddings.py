"""مصنع التضمين الموحّد — البوابة الوحيدة في بيان لتضمين النصوص (ADR-008).

قاعدة دستورية توازي مصنع النماذج (ADR-002): لا يستورد أي وكيل أو خدمة
SDK تضميناً مباشرة — الجميع يمر من هنا:

  - get_embeddings(texts) — تضمين دفعي عبر LLM_PROVIDER الموحّد
    (mock | ollama | openai | gemini): مزوّد واحد يخدم الدردشة والتضمين.

المزوّدون:
  mock   — افتراضي التطوير وCI: متجهات حتمية من SHA-256 بلا أي اتصال
           (نفس النص ← نفس المتجه دائماً — قابلة للاختبار والفهرسة)
  ollama — bge-m3 المحلي (1024 بعداً) عبر /api/embed — بلا مفاتيح
  openai — REST مباشر بلا SDK (text-embedding-3-small بأبعاد مضبوطة)؛
           يدعم OpenRouter وأي مزوّد متوافق عبر OPENAI_BASE_URL. المفتاح
           من OPENAI_API_KEY حصراً.
  gemini — السحابي الرسمي للنشر (REST بلا SDK): gemini-embedding-001 عبر
           batchEmbedContents مع outputDimensionality من EMBEDDING_DIMENSIONS؛
           المفتاح من GEMINI_API_KEY/GOOGLE_API_KEY حصراً.

المفاتيح لا تُخزَّن أبداً في قاعدة البيانات — بيئة تشغيل حصراً.
"""

import hashlib
import os
import threading
import time
from collections import OrderedDict

import httpx

from app.core.config import PROVIDER_EMBEDDING_DEFAULTS, get_settings
from app.services.ai_settings.runtime import current_ai_config, runtime_key

# حد دفعة batchEmbedContents — محافظ عمداً (طلبات أقل أثقل معنىً لحدود المعدل)
_GEMINI_BATCH_LIMIT = 8
_GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta"
# تراجع تصاعدي عند 429/5xx (ثوانٍ): حدود المعدل تُصفَّر عادة خلال دقيقة
_GEMINI_BACKOFF_SECONDS = (10, 20, 40, 60)
# تمهيل بسيط بين الدفعات — يبقي الطلب بعيداً عن حد الطلبات في الدقيقة
_GEMINI_INTER_BATCH_SLEEP = 3.0

# نفس حدود Gemini للتوحيد — حدود المعدل المشتركة بين المزوّدين السحابيين
_OPENAI_BATCH_LIMIT = 64
_OPENAI_MAX_RETRIES = 2
_OPENAI_BACKOFF_SECONDS = (2.0, 5.0)


def _gemini_api_key() -> str:
    """مفتاح Gemini — من ذاكرة الإعداد أو بيئة التشغيل حصراً (لا يُخزَّن أبداً)."""
    return (
        runtime_key("gemini")
        or os.getenv("GEMINI_API_KEY", "").strip()
        or os.getenv("GOOGLE_API_KEY", "").strip()
    )


def _openai_credentials() -> tuple[str, str]:
    """(المفتاح، نقطة النهاية) — من بيئة التشغيل حصراً."""
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    base_url = (
        os.getenv("OPENAI_BASE_URL", "").strip().rstrip("/")
        or get_settings().openai_base_url.strip().rstrip("/")
        or "https://api.openai.com/v1"
    )
    return api_key, base_url


def _gemini_embed_batch(
    texts: list[str],
    *,
    model: str,
    dimensions: int,
    api_key_override: str = "",
) -> list[list[float]]:
    """تضمين دفعة عبر REST — بلا أي SDK إضافي (يبقي الحزمة النحيفة نحيفة).

    تراجع تصاعدي عند 429/5xx: إعادة الفهرسة الأولى (211 مدخلاً) قد تلامس
    حدود المعدل للطبقة المجانية، فيُعاد الطلب بعد انتظار يتصاعد بدل فشل البناء.
    """
    api_key = api_key_override.strip() or _gemini_api_key()
    if not api_key:
        raise ValueError(
            "مزوّد التضمين gemini يتطلب GEMINI_API_KEY أو GOOGLE_API_KEY في البيئة."
        )
    requests = [
        {
            "model": f"models/{model}",
            "content": {"parts": [{"text": text}]},
            "taskType": "RETRIEVAL_DOCUMENT",
            "outputDimensionality": dimensions,
        }
        for text in texts
    ]
    response = None
    for attempt, backoff in enumerate((*_GEMINI_BACKOFF_SECONDS, 0)):
        response = httpx.post(
            f"{_GEMINI_ENDPOINT}/models/{model}:batchEmbedContents",
            headers={"x-goog-api-key": api_key},
            json={"requests": requests},
            timeout=90,
        )
        if response.status_code not in (429, 500, 502, 503, 504):
            break
        # تسجيل جسم خطأ الحصة — يشرح نوعها (دقيقة/يوم) وتأخير إعادة المحاولة
        from app.core.logging import logger

        logger.warning(
            "تضمين Gemini %s (دفعة %d نصاً، محاولة %d): %s",
            response.status_code,
            len(texts),
            attempt + 1,
            response.text[:300],
        )
        if backoff <= 0:
            break
        time.sleep(backoff)
    assert response is not None  # الحلقة تدور مرة واحدة على الأقل
    response.raise_for_status()
    embeddings = response.json().get("embeddings", [])
    if len(embeddings) != len(texts):
        raise ValueError(
            f"المزوّد أعاد {len(embeddings)} متجهاً لـ {len(texts)} نصاً — عدد غير متطابق"
        )
    vectors = [list(map(float, item.get("values", []))) for item in embeddings]
    for i, vector in enumerate(vectors):
        if len(vector) != dimensions:
            raise ValueError(
                f"المتجه {i} بطول {len(vector)} والمتوقع {dimensions} "
                f"(راجع EMBEDDING_DIMENSIONS واسم النموذج EMBEDDING_MODEL)"
            )
    return vectors


def _openai_embed_batch(
    texts: list[str],
    *,
    model: str,
    dimensions: int,
    api_key_override: str = "",
    base_url_override: str = "",
) -> list[list[float]]:
    """تضمين دفعة عبر REST متوافق مع OpenAI (يشمل OpenRouter) — بلا أي SDK.

    text-embedding-3-* يدعم معامل dimensions فيقتصر الطول عند المطلوب؛
    أي مزوّد آخر لا يدعمه يجب أن يعيد الأبعاد نفسها وإلا رُفضت النتيجة.
    """
    api_key, base_url = _openai_credentials()
    if api_key_override.strip():
        api_key = api_key_override.strip()
    if base_url_override.strip():
        base_url = base_url_override.strip().rstrip("/")
    if not api_key:
        raise ValueError("مزوّد التضمين openai يتطلب OPENAI_API_KEY في البيئة.")
    payload = {
        "model": model,
        "input": texts,
        "dimensions": dimensions,
    }
    response = None
    for _attempt, backoff in enumerate((*_OPENAI_BACKOFF_SECONDS, 0.0)):
        response = httpx.post(
            f"{base_url}/embeddings",
            headers={"Authorization": f"Bearer {api_key}"},
            json=payload,
            timeout=90,
        )
        if response.status_code not in (429, 500, 502, 503, 504):
            break
        if backoff <= 0:
            break
        time.sleep(backoff)
    assert response is not None
    response.raise_for_status()
    items = response.json().get("data", [])
    if len(items) != len(texts):
        raise ValueError(
            f"المزوّد أعاد {len(items)} متجهاً لـ {len(texts)} نصاً — عدد غير متطابق"
        )
    ordered = sorted(items, key=lambda item: int(item.get("index", 0)))
    vectors = [list(map(float, item.get("embedding", []))) for item in ordered]
    for i, vector in enumerate(vectors):
        if len(vector) != dimensions:
            raise ValueError(
                f"المتجه {i} بطول {len(vector)} والمتوقع {dimensions} "
                f"(راجع EMBEDDING_DIMENSIONS واسم النموذج EMBEDDING_MODEL)"
            )
    return vectors


def _mock_vector(text: str, dimensions: int) -> list[float]:
    """متجه حتمي من SHA-256: نفس النص ← نفس المتجه دائمًا (بلا أي اتصال).

    الغرض وحده يهم في mock: أبعاد صحيحة + حتمية + قيم محدودة (finite) دائمًا
    وتوزيع متنوع بما يكفي لتمييز النصوص المختلفة في الاختبارات وفهرسة التطوير —
    ليست جودة دلالية. تُشتت القيم من أعداد صحيحة (لا من تفسير بايتات كأعمدة
    عائمة — فهي قد تنتج NaN/inf ترفضها قاعدة البيانات).
    """
    values: list[float] = []
    seed = hashlib.sha256(text.encode("utf-8")).digest()
    counter = 0
    while len(values) < dimensions:
        block = hashlib.sha256(seed + counter.to_bytes(4, "big")).digest()
        for offset in range(0, len(block), 8):
            chunk = int.from_bytes(block[offset : offset + 8], "big")
            values.append((chunk / 2**64) * 2.0 - 1.0)  # في [-1, 1) دائمًا
        counter += 1
    vector = values[:dimensions]
    norm = sum(v * v for v in vector) ** 0.5 or 1.0
    return [v / norm for v in vector]



_QUERY_EMBED_CACHE_LOCK = threading.RLock()
_QUERY_EMBED_CACHE: OrderedDict[tuple[str, str, int, str, str], list[float]] = OrderedDict()
_QUERY_EMBED_CACHE_MAX = 256


def clear_embedding_cache() -> None:
    """إفراغ كاش تضمين الأسئلة (مفيد للاختبارات أو تغيير المزوّد)."""
    with _QUERY_EMBED_CACHE_LOCK:
        _QUERY_EMBED_CACHE.clear()


def _cache_get(key: tuple[str, str, int, str, str]) -> list[float] | None:
    with _QUERY_EMBED_CACHE_LOCK:
        hit = _QUERY_EMBED_CACHE.get(key)
        if hit is not None:
            _QUERY_EMBED_CACHE.move_to_end(key)
            return list(hit)
    return None


def _cache_put(key: tuple[str, str, int, str, str], vector: list[float]) -> None:
    with _QUERY_EMBED_CACHE_LOCK:
        _QUERY_EMBED_CACHE[key] = list(vector)
        _QUERY_EMBED_CACHE.move_to_end(key)
        while len(_QUERY_EMBED_CACHE) > _QUERY_EMBED_CACHE_MAX:
            _QUERY_EMBED_CACHE.popitem(last=False)


def get_embeddings(texts: list[str]) -> list[list[float]]:
    """تضمين دفعة نصوص عبر المزوّد الموحّد — يعيد متجهاً لكل نص بترتيبه.

    الضمانات: عدد المتجهات == عدد النصوص، وطول كل متجه == EMBEDDING_DIMENSIONS،
    وmock حتمي تماماً (نفس المدخلات ← نفس المخرجات).
    """
    settings = get_settings()
    override = current_ai_config()
    if override is not None:
        provider = override.provider.strip().lower()
        dimensions = override.embedding_dimensions
        model = override.embedding_model.strip() or settings.effective_embedding_model
        ollama_url = override.ollama_base_url.rstrip("/")
        openai_url = override.openai_base_url.strip().rstrip("/")
        override_key = override.api_key.strip()
    else:
        provider = settings.llm_provider.strip().lower()
        dimensions = settings.embedding_dimensions
        model = settings.effective_embedding_model
        ollama_url = settings.ollama_base_url.rstrip("/")
        openai_url = ""
        override_key = ""

    if provider == "mock":
        return [_mock_vector(text, dimensions) for text in texts]

    single_cache_key: tuple[str, str, int, str, str] | None = None
    if len(texts) == 1:
        endpoint_hint = (
            openai_url if provider == "openai" else (ollama_url if provider == "ollama" else "")
        )
        single_cache_key = (provider, model, dimensions, endpoint_hint, texts[0])
        cached_vec = _cache_get(single_cache_key)
        if cached_vec is not None:
            return [cached_vec]

    if provider == "ollama":
        base = ollama_url
        response = httpx.post(
            f"{base}/api/embed",
            json={"model": model, "input": texts},
            timeout=60,
        )
        response.raise_for_status()
        embeddings = response.json().get("embeddings", [])
        if len(embeddings) != len(texts):
            raise ValueError(
                f"المزوّد أعاد {len(embeddings)} متجهاً لـ {len(texts)} نصاً — عدد غير متطابق"
            )
        for i, vector in enumerate(embeddings):
            if len(vector) != dimensions:
                raise ValueError(
                    f"المتجه {i} بطول {len(vector)} والمتوقع {dimensions} "
                    f"(راجع EMBEDDING_DIMENSIONS واسم النموذج EMBEDDING_MODEL)"
                )
        out = [list(map(float, vector)) for vector in embeddings]
        if single_cache_key is not None and len(out) == 1:
            _cache_put(single_cache_key, out[0])
        return out

    if provider == "openai":
        vectors: list[list[float]] = []
        for start in range(0, len(texts), _OPENAI_BATCH_LIMIT):
            batch = texts[start : start + _OPENAI_BATCH_LIMIT]
            vectors.extend(
                _openai_embed_batch(
                    batch,
                    model=model,
                    dimensions=dimensions,
                    api_key_override=override_key,
                    base_url_override=openai_url,
                )
            )
        if single_cache_key is not None and len(vectors) == 1:
            _cache_put(single_cache_key, vectors[0])
        return vectors

    if provider == "gemini":
        gemini_vectors: list[list[float]] = []
        for index, start in enumerate(range(0, len(texts), _GEMINI_BATCH_LIMIT)):
            if index > 0:
                time.sleep(_GEMINI_INTER_BATCH_SLEEP)  # تمهيل يحترم حد الطلبات
            batch = texts[start : start + _GEMINI_BATCH_LIMIT]
            gemini_vectors.extend(
                _gemini_embed_batch(
                    batch,
                    model=model,
                    dimensions=dimensions,
                    api_key_override=override_key,
                )
            )
        if single_cache_key is not None and len(gemini_vectors) == 1:
            _cache_put(single_cache_key, gemini_vectors[0])
        return gemini_vectors

    raise ValueError(
        f"مزوّد تضمين غير مدعوم: {provider!r} "
        f"(المعتمد: {sorted(PROVIDER_EMBEDDING_DEFAULTS)})"
    )
