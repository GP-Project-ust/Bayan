# دليل تثبيت وتشغيل نظام بيان على خادم VPS

هذا الدليل يجهّز نظام **بيان** بالكامل على خادم Linux VPS (Ubuntu 22.04/24.04 أو Debian 12) خلف وكيل **Caddy** العكسي مع:
- **إغلاق كامل للمنافذ الداخلية** (`5432` و`6379` و`8000` و`3000` لا تُفتح للإنترنت — فقط `80` و`443`).
- **شهادة HTTPS تلقائية (Let's Encrypt)** عند ربط نطاق، أو تشغيل فوري على عنوان IP بدون نطاق.
- **بث محادثة SSE بدون تأخير** (`flush_interval -1`) وبدون مشاكل CORS (نفس النطاق `NEXT_PUBLIC_API_URL=/`).
- **تدوير تلقائي لسجلات Docker** (`10MB × 3`) حتى لا يمتلئ القرص.
- **خيار تشغيل قاعدة Odoo 17 الخام الكاملة** (431 جدولاً، 310,199 صفاً) محلياً داخل الخادم.

## 1. المتطلبات المسبقة على الخادم

- خادم VPS بذاكرة **4 GB RAM** على الأقل (يُفضّل 4–8 GB عند تشغيل قاعدة Odoo الخام مع الاستبطان).
- **Docker** و**Docker Compose v2.24+**:

```bash
curl -fsSL https://get.docker.com | sh
docker compose version
```

- فتح المنافذ الأساسية في جدار الحماية (إذا كان `ufw` مفعّلاً):

```bash
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw allow 443/udp
```

## 2. الاستنساخ والتشغيل بأمر واحد

```bash
git clone -b feat/odoo-raw-local-db https://github.com/GP-Project-ust/Bayan.git
cd Bayan
chmod +x scripts/deploy-vps.sh
```

### الخيار أ — التشغيل بنطاق مع HTTPS تلقائي (موصى به)
تأكد أن سجل DNS من نوع `A` للنطاق يشير إلى IP الخادم، ثم نفّذ:

```bash
./scripts/deploy-vps.sh --domain bayan.yourdomain.com --with-odoo-raw
```

### الخيار ب — التشغيل المباشر على عنوان IP بدون نطاق

```bash
./scripts/deploy-vps.sh --ip YOUR_VPS_IP --with-odoo-raw
```

> لحذف قاعدة Odoo الخام والعمل على قاعدة مؤسستك الخارجية فقط، احذف خيار `--with-odoo-raw`.

## 3. التهيئة الأولية من الواجهة (`/setup`)

1. افتح `https://bayan.yourdomain.com/setup` (أو `http://YOUR_VPS_IP/setup`).
2. أنشئ حساب مدير النظام وأدخل مفتاح **Gemini API** (أو OpenAI/Ollama) من الواجهة مباشرة.
3. إذا شغّلت `--with-odoo-raw`، أدخل بيانات قاعدة Odoo 17 الخام داخل خطوة قاعدة البيانات:
   - **Host**: `university-db`
   - **Port**: `5432`
   - **Database**: `university`
   - **Username**: `bayan_reader`
   - **Password**: `bayan_dev_reader`

## 4. أوامر الصيانة اليومية

```bash
# متابعة السجلات
docker compose -f docker-compose.yml -f docker-compose.vps.yml logs -f backend caddy

# تحديث النظام بعد سحب آخر التعديلات من Git
git pull
docker compose -f docker-compose.yml -f docker-compose.vps.yml up -d --build

# تصفير كامل وإعادة التثبيت من الصفر
./scripts/deploy-vps.sh --reset --with-odoo-raw
```
