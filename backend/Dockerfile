# =============================================================================
# بيان — صورة الواجهة الخلفية
# =============================================================================
FROM python:3.11-slim

WORKDIR /app

# خطوط عربية/لاتينية (DejaVuSans) لتصدير تقارير PDF الرسمية عبر fpdf2/uharfbuzz
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core poppler-utils \
    && rm -rf /var/lib/apt/lists/*

# الاعتماديات أولاً (طبقة تُخزَّن ما دامت requirements لم تتغير)
# حاوية التطوير المحلية: مجموعة التشغيل + أدوات التطوير (uvicorn/qdrant/pytest)
COPY requirements.txt requirements-dev.txt ./
RUN pip install --index-url https://pypi.org/simple --timeout 180 --retries 5 --no-cache-dir -r requirements.txt -r requirements-dev.txt

# شيفية التطبيق
COPY app ./app

# مستخدم غير جذر (أمان)
RUN useradd --create-home runner && chown -R runner:runner /app
USER runner

EXPOSE 8000

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
