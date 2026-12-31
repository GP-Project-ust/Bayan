# syntax=docker/dockerfile:1
# =============================================================================
# بيان — صورة الواجهة الخلفية (إنتاج وتشغيل محلي وVPS)
# =============================================================================
FROM python:3.11-slim

WORKDIR /app

# خطوط عربية/لاتينية (DejaVuSans) لتصدير PDF + poppler-utils (pdftotext) لاستخراج PDF العربي
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core poppler-utils \
    && rm -rf /var/lib/apt/lists/*

# اعتماديات التشغيل + خادم ASGI (uvicorn) وعميل Redis لحاوية Docker
COPY requirements.txt ./
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --index-url https://pypi.org/simple --timeout 180 --retries 10 \
    -r requirements.txt "uvicorn[standard]>=0.30" "redis>=5.0"

# شيفرة التطبيق
COPY app ./app

# مستخدم غير جذر (أمان)
RUN useradd --create-home runner && chown -R runner:runner /app
USER runner

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4)" || exit 1

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
