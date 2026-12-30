#!/usr/bin/env bash
set -euo pipefail

# =============================================================================
# بيان — سكربت التشغيل الموحّد (يعمل على الجهاز المحلي أو أي خادم VPS)
# =============================================================================
# أمثلة الاستخدام:
#   ./scripts/start.sh                                 # تشغيل مؤسسي نظيف على المنفذ 80
#   ./scripts/start.sh --domain bayan.example.com      # بنطاق مع HTTPS تلقائي (Let's Encrypt)
#   ./scripts/start.sh --port 8080                     # على منفذ مخصص (مثلاً إذا كان 80 مشغولاً)
#   ./scripts/start.sh --with-odoo-raw                 # إرفاق قاعدة Odoo 17 الخام الاختبارية
#   ./scripts/start.sh --backend-only                  # تشغيل الباك إند فقط لمطور الواجهة
#   ./scripts/start.sh --reset                         # تصفير قاعدة البيانات والبدء من الصفر
# =============================================================================

DOMAIN=""
HTTP_PORT="80"
WITH_ODOO_RAW=false
BACKEND_ONLY=false
RESET=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --domain)
      DOMAIN="${2:-}"
      shift 2
      ;;
    --port)
      HTTP_PORT="${2:-80}"
      shift 2
      ;;
    --with-odoo-raw)
      WITH_ODOO_RAW=true
      shift
      ;;
    --backend-only)
      BACKEND_ONLY=true
      shift
      ;;
    --reset)
      RESET=true
      shift
      ;;
    -h|--help)
      echo "الاستخدام: $0 [--domain DOMAIN] [--port PORT] [--with-odoo-raw] [--backend-only] [--reset]"
      exit 0
      ;;
    *)
      echo "خيار غير معروف: $1"
      echo "الاستخدام: $0 [--domain DOMAIN] [--port PORT] [--with-odoo-raw] [--backend-only] [--reset]"
      exit 1
      ;;
  esac
done

if ! command -v docker >/dev/null 2>&1; then
  echo "خطأ: Docker غير مثبّت."
  echo "للتثبيت على Ubuntu/Debian: curl -fsSL https://get.docker.com | sh"
  exit 1
fi

if ! docker compose version >/dev/null 2>&1; then
  echo "خطأ: إضافة docker compose v2 غير متوفرة."
  exit 1
fi

if [ -n "$DOMAIN" ]; then
  SITE_ADDRESS="$DOMAIN"
  PUBLIC_URL="https://${DOMAIN}"
  CORS_ORIGINS="https://${DOMAIN},http://${DOMAIN}"
else
  SITE_ADDRESS=":80"
  if [ "$HTTP_PORT" = "80" ]; then
    PUBLIC_URL="http://localhost"
    CORS_ORIGINS="http://localhost,http://127.0.0.1"
  else
    PUBLIC_URL="http://localhost:${HTTP_PORT}"
    CORS_ORIGINS="http://localhost:${HTTP_PORT},http://127.0.0.1:${HTTP_PORT}"
  fi
fi

# إنشاء ملف .env مؤمّن بمفاتيح عشوائية قوية عند أول تشغيل
if [ ! -f ".env" ]; then
  echo "إنشاء ملف .env جديد مع كلمة مرور ومفتاح تشفير عشوائيين قويين..."
  if command -v openssl >/dev/null 2>&1; then
    PG_PASS="$(openssl rand -hex 24)"
    MASTER_KEY="$(openssl rand -base64 32)"
  else
    PG_PASS="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
    MASTER_KEY="$(python3 -c 'import os, base64; print(base64.b64encode(os.urandom(32)).decode())')"
  fi

  cat > .env <<EOF
# بيانات قاعدة بيانات بيان الداخلية (لا تشارك هذا الملف)
POSTGRES_USER=bayan
POSTGRES_PASSWORD=${PG_PASS}
POSTGRES_DB=bayan

# مفتاح تشفير مفاتيح API واتصالات قواعد البيانات المخزّنة
BAYAN_MASTER_KEY=${MASTER_KEY}

# بوابة الدخول (اترك SITE_ADDRESS=:80 للمحلي أو IP الخادم، أو ضع نطاقك لـ HTTPS تلقائي)
SITE_ADDRESS=${SITE_ADDRESS}
HTTP_PORT=${HTTP_PORT}
HTTPS_PORT=443
NEXT_PUBLIC_API_URL=/
CORS_ORIGINS=${CORS_ORIGINS}

# إعدادات الأمان والذكاء الاصطناعي (قابلة للتعديل الكامل من واجهة /setup و/settings)
ENABLE_PLAYGROUND=false
LLM_PROVIDER=gemini
LLM_MODEL=gemini-2.5-flash
OCR_PROVIDER=auto
EOF
  chmod 600 .env
  echo "تم إنشاء .env بصلاحيات 600."
fi

if [ "$BACKEND_ONLY" = true ]; then
  COMPOSE_ARGS=(-f docker-compose.backend.yml)
else
  COMPOSE_ARGS=(-f docker-compose.yml)
  if [ "$WITH_ODOO_RAW" = true ]; then
    COMPOSE_ARGS+=(-f docker-compose.odoo-raw.yml)
  fi
fi

if [ "$RESET" = true ]; then
  echo "تصفير الحاويات وقواعد البيانات المحلية..."
  docker compose "${COMPOSE_ARGS[@]}" down -v
fi

echo "بناء وتشغيل نظام بيان..."
docker compose "${COMPOSE_ARGS[@]}" up -d --build

echo "انتظار جاهزية النظام..."
READY=false
for _ in $(seq 1 30); do
  if docker compose "${COMPOSE_ARGS[@]}" exec -T backend python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)" >/dev/null 2>&1; then
    READY=true
    break
  fi
  sleep 2
done

echo ""
if [ "$READY" = true ]; then
  echo "بيان جاهز للعمل!"
else
  echo "تنبيه: استغرق التشغيل وقتاً أطول من المعتاد. راجع السجلات عبر:"
  echo "  docker compose ${COMPOSE_ARGS[*]} logs -f backend caddy"
fi

echo ""
if [ "$BACKEND_ONLY" = true ]; then
  echo "  الواجهة الخلفية + Swagger: http://localhost:8000/docs"
else
  echo "  واجهة التهيئة الأولية (/setup): ${PUBLIC_URL}/setup"
  echo "  وثائق API (Swagger):            ${PUBLIC_URL}/docs"
  if [ -z "$DOMAIN" ]; then
    echo "  (على خادم VPS استبدل localhost بعنوان IP الخادم)"
  fi
fi

if [ "$WITH_ODOO_RAW" = true ] && [ "$BACKEND_ONLY" = false ]; then
  echo ""
  echo "بيانات ربط قاعدة Odoo 17 الخام (أدخلها من واجهة /setup ← قاعدة البيانات):"
  echo "  Host:     university-db"
  echo "  Port:     5432"
  echo "  Database: university"
  echo "  Username: bayan_reader"
  echo "  Password: bayan_dev_reader"
fi
