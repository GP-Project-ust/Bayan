#!/usr/bin/env bash
set -euo pipefail

# =============================================================================
# بيان — سكربت النشر السريع والمؤمّن على خادم VPS (Ubuntu / Debian)
# =============================================================================
# أمثلة الاستخدام:
#   ./scripts/deploy-vps.sh --domain bayan.example.com --with-odoo-raw
#   ./scripts/deploy-vps.sh --ip 203.0.113.10 --with-odoo-raw
#   ./scripts/deploy-vps.sh --with-odoo-raw              # يكتشف IP العام تلقائياً
#   ./scripts/deploy-vps.sh --reset --with-odoo-raw      # تصفير كامل وإعادة تشغيل
# =============================================================================

DOMAIN=""
VPS_IP=""
WITH_ODOO_RAW=false
RESET=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --domain)
      DOMAIN="${2:-}"
      shift 2
      ;;
    --ip)
      VPS_IP="${2:-}"
      shift 2
      ;;
    --with-odoo-raw)
      WITH_ODOO_RAW=true
      shift
      ;;
    --reset)
      RESET=true
      shift
      ;;
    -h|--help)
      echo "الاستخدام: $0 [--domain DOMAIN | --ip IP] [--with-odoo-raw] [--reset]"
      exit 0
      ;;
    *)
      echo "خيار غير معروف: $1"
      echo "الاستخدام: $0 [--domain DOMAIN | --ip IP] [--with-odoo-raw] [--reset]"
      exit 1
      ;;
  esac
done

# 1. التحقق من توفر Docker و Docker Compose v2
if ! command -v docker >/dev/null 2>&1; then
  echo "خطأ: Docker غير مثبّت على هذا الخادم."
  echo "لتثبيته على Ubuntu/Debian نفّذ: curl -fsSL https://get.docker.com | sh"
  exit 1
fi

if ! docker compose version >/dev/null 2>&1; then
  echo "خطأ: إضافة docker compose v2 غير متوفرة."
  exit 1
fi

# 2. تحديد العنوان العام (نطاق مع HTTPS تلقائي أو IP على المنفذ 80)
if [ -n "$DOMAIN" ]; then
  SITE_ADDRESS="$DOMAIN"
  PUBLIC_URL="https://${DOMAIN}"
  CORS_ORIGINS="https://${DOMAIN},http://${DOMAIN}"
else
  SITE_ADDRESS=":80"
  if [ -z "$VPS_IP" ]; then
    VPS_IP="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
  fi
  if [ -n "$VPS_IP" ]; then
    PUBLIC_URL="http://${VPS_IP}"
    CORS_ORIGINS="http://${VPS_IP},http://localhost,http://127.0.0.1"
  else
    PUBLIC_URL="http://localhost"
    CORS_ORIGINS="http://localhost,http://127.0.0.1"
  fi
fi

# 3. إنشاء ملف .env مؤمّن بمفاتيح عشوائية قوية عند أول تشغيل
if [ ! -f ".env" ]; then
  echo "إنشاء ملف .env جديد مع كلمات مرور ومفتاح تشفير عشوائية قوية..."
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

# إعدادات الشبكة والنطاق لخادم VPS
SITE_ADDRESS=${SITE_ADDRESS}
NEXT_PUBLIC_API_URL=/
CORS_ORIGINS=${CORS_ORIGINS}

# إعدادات الأمان والذكاء الاصطناعي (يمكن تعديلها لاحقاً من واجهة /settings)
ENABLE_PLAYGROUND=false
LLM_PROVIDER=gemini
LLM_MODEL=gemini-2.5-flash
OCR_PROVIDER=auto
EOF
  chmod 600 .env
  echo "تم إنشاء .env بصلاحيات 600."
else
  echo "ملف .env موجود مسبقاً — سيتم استخدامه كما هو."
fi

# 4. تجهيز قائمة ملفات Compose
COMPOSE_ARGS=(-f docker-compose.yml -f docker-compose.vps.yml)
if [ "$WITH_ODOO_RAW" = true ]; then
  COMPOSE_ARGS+=(-f docker-compose.odoo-raw.yml)
fi

if [ "$RESET" = true ]; then
  echo "تصفير الحاويات وقواعد البيانات المحلية..."
  docker compose "${COMPOSE_ARGS[@]}" down -v
fi

echo "بناء وتشغيل بيان على VPS..."
docker compose "${COMPOSE_ARGS[@]}" up -d --build

# 5. انتظار جاهزية الواجهة الخلفية عبر Caddy
echo "انتظار جاهزية النظام..."
READY=false
for i in $(seq 1 30); do
  if docker compose "${COMPOSE_ARGS[@]}" exec -T backend python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)" >/dev/null 2>&1; then
    READY=true
    break
  fi
  sleep 2
done

echo ""
if [ "$READY" = true ]; then
  echo "تم تشغيل بيان بنجاح على VPS!"
else
  echo "تنبيه: استغرق التشغيل وقتاً أطول من المعتاد. راجع السجلات عبر:"
  echo "  docker compose ${COMPOSE_ARGS[*]} logs -f backend caddy"
fi

echo ""
echo "الروابط:"
echo "  التهيئة الأولية للنظام: ${PUBLIC_URL}/setup"
echo "  وثائق API (Swagger):    ${PUBLIC_URL}/docs"
if [ "$WITH_ODOO_RAW" = true ]; then
  echo ""
  echo "بيانات ربط قاعدة Odoo 17 الخام (أدخلها داخل معالج /setup ← قاعدة البيانات):"
  echo "  Host:     university-db"
  echo "  Port:     5432"
  echo "  Database: university"
  echo "  Username: bayan_reader"
  echo "  Password: bayan_dev_reader"
fi
