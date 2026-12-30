# دليل تشغيل ونشر نظام بيان (التوزيع المؤسسي الموحّد)

يعتمد **بيان** على بنية موحّدة واحدة (**Build Once, Run Anywhere**) عبر ملف `docker-compose.yml` وبوابة **Caddy** العكسية:
- يعمل بنفس الملف ونفس الصورة على **جهاز محلي** أو **شبكة داخلية** أو **خادم VPS** (بـ IP مباشر أو نطاق مع HTTPS تلقائي).
- **بناء واحد للواجهة (`NEXT_PUBLIC_API_URL=/`)** بدون إعادة بناء عند تغيير النطاق وبدون مشاكل CORS، مع بث محادثة SSE لحظي (`flush_interval -1`).
- **أمان افتراضي للمؤسسات**: المنافذ الداخلية (`5432`، `6379`، `8000`، `3000`) مغلقة عن الخارج، وتُفتح بوابة الدخول فقط (`80` و`443`).
- **قاعدة بيانات صفرية نظيفة**: يبدأ النظام فارغاً ويوجّهك إلى `/setup` لتخصيص المؤسسة، مفاتيح الذكاء الاصطناعي، قاعدة البيانات، والوثائق بالكامل من الواجهة.

## 1. المتطلبات المسبقة

- **Docker** و**Docker Compose v2.24+** (على Ubuntu/Debian: `curl -fsSL https://get.docker.com | sh`).
- على خادم VPS، افتح المنافذ الأساسية في جدار الحماية فقط:

```bash
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw allow 443/udp
```

## 2. التشغيل السريع (أمر واحد)

```bash
git clone https://github.com/GP-Project-ust/Bayan.git
cd Bayan
chmod +x scripts/start.sh
```

- **على خادم VPS بنطاق وHTTPS تلقائي (Let's Encrypt)** (بعد توجيه سجل `A` للنطاق نحو IP الخادم):
  ```bash
  ./scripts/start.sh --domain bayan.yourdomain.com
  ```
- **على خادم VPS بـ IP مباشر أو محلياً على المنفذ 80**:
  ```bash
  ./scripts/start.sh
  ```
- **محلياً على منفذ بديل (مثلاً `8080` إذا كان المنفذ 80 مشغولاً)**:
  ```bash
  ./scripts/start.sh --port 8080
  ```
- **على Windows (PowerShell)**:
  ```powershell
  ./scripts/start.ps1
  ```

> **إضافة اختبارية اختيارية:** إذا أردت تشغيل قاعدة Odoo 17 الخام الكاملة (431 جدولاً) مع النظام للاختبار، أضف `--with-odoo-raw` (أو `-WithOdooRaw` في PowerShell)، ثم اربطها من `/setup` بالقيم (`university-db` / `5432` / `university` / `bayan_reader` / `bayan_dev_reader`).

## 3. التهيئة والتخصيص من الواجهة

افتح `https://YOUR_DOMAIN/setup` أو `http://YOUR_IP/setup` (أو `http://localhost/setup`) وأكمل خطوات المعالج:
1. إنشاء حساب مدير النظام وتخصيص هوية المؤسسة.
2. إدخال مفتاح الذكاء الاصطناعي (Gemini أو OpenAI أو Ollama) ومزوّد OCR.
3. ربط قاعدة بيانات مؤسستك (PostgreSQL / Odoo / أي قاعدة ERP) وفحص الجداول.
4. رفع وثائق وسياسات المؤسسة (PDF/DOCX) لتفعيل البحث الدلالي واللوائح.

## 4. الصيانة والتحديث

```bash
# متابعة السجلات
docker compose logs -f backend caddy

# التحديث بعد سحب آخر التعديلات
git pull
docker compose up -d --build

# تصفير كامل والبدء من الصفر
./scripts/start.sh --reset
```
