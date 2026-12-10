"""مصنع Qdrant والتضمين — البوابة الوحيدة في بيان لمستودع المتجهات والتضمين (ADR-005).

قاعدة دستورية توازي مصنع النماذج (ADR-002): لا يستورد أي وكيل أو خدمة
عميل Qdrant أو SDK تضمين مباشرة — الجميع يمر من هنا:

  - get_qdrant_client() — عميل وحيد مشترك من إعدادات QDRANT_URL
  - get_embeddings(texts) — تضمين دفعي عبر EMBEDDING_PROVIDER (mock | ollama | gemini)
  - ensure_collection() — تجهيز مجموعة بقياس جيب التمام (cosine)

المزوّدون:
  mock   — افتراضي التطوير وCI: متجهات حتمية من SHA-256 بلا أي اتصال
           (نفس النص ← نفس المتجه دائماً — قابلة للاختبار والفهرسة)
  ollama — bge-m3 المحلي (1024 بعداً) عبر /api/embed — بلا مفاتيح
  gemini — السحابي الرسمي للنشر (REST مباشرة بلا SDK — نحافة الحزمة إلزامية):
           gemini-embedding-001 عبر batchEmbedContents مع أبعاد مضبوطة من
           EMBEDDING_DIMENSIONS؛ المفتاح من GEMINI_API_KEY/GOOGLE_API_KEY
           حصراً (نفس مفتاح الدردشة — لا مفاتيح جديدة)
"""

import hashlib
import os
import time
from functools import lru_cache
from typing import TYPE_CHECKING

import httpx

from app.core.config import get_settings

if TYPE_CHECKING:  # تعليقات توضيحية فقط — لا استيراد وقت الإقلاع
    from qdrant_client import QdrantClient

# مجموعة لوائح وسياسات الجامعة — الاسم المعتمد في كل بيان (الفصل الرابع §4)
QDRANT_POLICIES_COLLECTION = "bayan_policies"

# حد دفعة batchEmbedContents — محافظ عمداً (طلبات أقل أثقل معنىً لحدود المعدل)
_GEMINI_BATCH_LIMIT = 8
_GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta"
# تراجع تصاعدي عند 429/5xx (ثوانٍ): حدود المعدل تُصفَّر عادة خلال دقيقة
_GEMINI_BACKOFF_SECONDS = (10, 20, 40, 60)
# تمهيل بسيط بين الدفعات — يبقي الطلب بعيداً عن حد الطلبات في الدقيقة
_GEMINI_INTER_BATCH_SLEEP = 3.0


def _gemini_api_key() -> str:
    """مفتاح Gemini — نفس مصدر مفتاح الدردشة (env حصراً — لا يُخزَّن أبداً)."""
    return (
        os.getenv("GEMINI_API_KEY", "").strip()
        or os.getenv("GOOGLE_API_KEY", "").strip()
    )


def _gemini_embed_batch(texts: list[str], *, model: str, dimensions: int) -> list[list[float]]:
    """تضمين دفعة عبر REST — بلا أي SDK إضافي (يبقي الحزمة النحيفة نحيفة).

    تراجع تصاعدي عند 429/5xx: إعادة الفهرسة الأولى (211 مدخلاً) قد تلامس
    حدود المعدل للطبقة المجانية، فيُعاد الطلب بعد انتظار يتصاعد بدل فشل البناء.
    """
    api_key = _gemini_api_key()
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


@lru_cache
def get_qdrant_client() -> "QdrantClient":
    """عميل Qdrant وحيد مشترك لعملية التشغيل — من إعدادات QDRANT_URL.

    استيراد كسول عمداً: حزمة qdrant-client تجلب numpy (~66MB) ولا تُستورد
    في مسار إقلاع الوظيفة السحابية (الـ RAG الفعلي لاحقاً) — فيسمح حذفها
    من متطلبات النشر الدقيقة (ADR-05: هذه البوابة هي مسؤول الوصول الوحيد).
    """
    from qdrant_client import QdrantClient

    settings = get_settings()
    api_key = settings.qdrant_api_key.strip() or None
    return QdrantClient(url=settings.qdrant_url, api_key=api_key, timeout=5)


def _mock_vector(text: str, dimensions: int) -> list[float]:
    """متجه حتمي من SHA-256: نفس النص ← نفس المتجه دائمًا (بلا أي اتصال).

    الغرض وحده يهم في mock: أبعاد صحيحة + حتمية + قيم محدودة (finite) دائمًا
    وتوزيع متنوع بما يكفي لتمييز النصوص المختلفة في الاختبارات وفهرسة التطوير —
    ليست جودة دلالية. تُشتت القيم من أعداد صحيحة (لا من تفسير بايتات كأعمدة
    عائمة — فهي قد تنتج NaN/inf فترفضها Qdrant).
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


def get_embeddings(texts: list[str]) -> list[list[float]]:
    """تضمين دفعة نصوص عبر مزوّد الإعدادات — يعيد متجهاً لكل نص بترتيبه.

    الضمانات: عدد المتجهات == عدد النصوص، وطول كل متجه == EMBEDDING_DIMENSIONS،
    وmock حتمي تماماً (نفس المدخلات ← نفس المخرجات).
    """
    settings = get_settings()
    provider = settings.embedding_provider.strip().lower()
    dimensions = settings.embedding_dimensions

    if provider == "mock":
        return [_mock_vector(text, dimensions) for text in texts]

    if provider == "ollama":
        base = (settings.embedding_base_url or settings.ollama_base_url).rstrip("/")
        response = httpx.post(
            f"{base}/api/embed",
            json={"model": settings.embedding_model, "input": texts},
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
        return [list(map(float, vector)) for vector in embeddings]

    if provider == "gemini":
        vectors: list[list[float]] = []
        for index, start in enumerate(range(0, len(texts), _GEMINI_BATCH_LIMIT)):
            if index > 0:
                time.sleep(_GEMINI_INTER_BATCH_SLEEP)  # تمهيل يحترم حد الطلبات
            batch = texts[start : start + _GEMINI_BATCH_LIMIT]
            vectors.extend(
                _gemini_embed_batch(
                    batch,
                    model=settings.embedding_model,
                    dimensions=dimensions,
                )
            )
        return vectors

    raise ValueError(
        f"مزوّد تضمين غير مدعوم: {provider!r} (المعتمد: mock / ollama / gemini)"
    )


def ensure_collection(
    client: "QdrantClient",
    name: str = QDRANT_POLICIES_COLLECTION,
    dimensions: int | None = None,
) -> bool:
    """تجهيز مجموعة إن لم توجد (قياس cosine) — يعيد True إن أُنشئت الآن.

    idempotent: استدعاؤها المتكرر آمن — لا تعيد الإنشاء ولا ترفع خطأ.
    """
    from qdrant_client.http import models as qmodels

    dims = dimensions if dimensions is not None else get_settings().embedding_dimensions
    if client.collection_exists(name):
        return False
    client.create_collection(
        collection_name=name,
        vectors_config=qmodels.VectorParams(size=dims, distance=qmodels.Distance.COSINE),
    )
    return True
