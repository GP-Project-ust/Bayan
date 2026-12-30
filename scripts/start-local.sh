#!/usr/bin/env bash
set -euo pipefail

RESET=false
BACKEND_ONLY=false

for arg in "$@"; do
  case "$arg" in
    --reset) RESET=true ;;
    --backend-only) BACKEND_ONLY=true ;;
  esac
done

# 1. توليد ملف .env تلقائياً مع مفتاح تشفير BAYAN_MASTER_KEY آمن عند أول تشغيل
if [ ! -f ".env" ]; then
  echo "إنشاء ملف .env جديد مع مفتاح تشفير BAYAN_MASTER_KEY..."
  MASTER_KEY="$(python3 -c 'import os, base64; print(base64.b64encode(os.urandom(32)).decode())')"
  cat > .env <<EOF
POSTGRES_USER=bayan
POSTGRES_PASSWORD=bayan
POSTGRES_DB=bayan
BAYAN_MASTER_KEY=${MASTER_KEY}
ENABLE_PLAYGROUND=false
LLM_PROVIDER=gemini
LLM_MODEL=gemini-2.5-flash
OCR_PROVIDER=auto
CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:3000
NEXT_PUBLIC_API_URL=http://localhost:8000
EOF
  echo "تم إنشاء .env بنجاح. يمكنك إدخال مفتاح Gemini من واجهة /setup مباشرة."
fi

COMPOSE_FILE="docker-compose.yml"
if [ "$BACKEND_ONLY" = true ]; then
  COMPOSE_FILE="docker-compose.backend.yml"
fi

if [ "$RESET" = true ]; then
  echo "تصفير قاعدة البيانات المحلية وحاويات Docker..."
  docker compose -f "$COMPOSE_FILE" down -v
fi

echo "تشغيل بيان عبر ${COMPOSE_FILE}..."
docker compose -f "$COMPOSE_FILE" up -d --build

echo ""
echo "بيان جاهز للعمل:"
echo "  الواجهة الخلفية + Swagger: http://localhost:8000/docs"
if [ "$BACKEND_ONLY" = false ]; then
  echo "  الواجهة الأمامية (التهيئة الأولية): http://localhost:3000/setup"
fi
