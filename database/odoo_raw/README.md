# قاعدة بيانات Odoo 17 + OpenEduCat الخام الكاملة (`odoo_raw`)

## الغرض

يوفّر هذا المجلد نسخة مضغوطة كاملة ومستقلة (`01_odoo_raw.sql.gz`) من قاعدة بيانات **Odoo 17 + OpenEduCat** الجامعية المستضافة على Neon (`openeducat-yemen-university` / قاعدة `university`) **بصيغتها الخام الأصلية**، وذلك لتمكين فريق بيان من:

1. **اختبار نظام بيان محلياً ضد مخطط Odoo الحقيقي الكامل** (431 جدولاً، 310,199 صفاً) دون الحاجة لتشغيل خادم Odoo كامل أو الاتصال بالإنترنت أو استهلاك حصة Neon السحابية.
2. **قياس دقة الاستبطان (Onboarding Introspection) ووكيل NL2SQL** على مخطط ERP خام لم تُضَف إليه أي مشاهد ذكية (`v_*` Smart Views) أو جداول مساعدة خارجية.
3. **الحفاظ على استقرار البيئة الافتراضية واختبارات CI**: تعمل هذه القاعدة عبر ملف [`docker-compose.odoo-raw.yml`](../../docker-compose.odoo-raw.yml) ومجلد بيانات معزول (`bayan-odoo-raw-data`)، بحيث تبقى القاعدة التجريبية الخفيفة [`database/university_demo/`](../university_demo/) وأمر `make dev-db` واختبارات GitHub Actions سليمة تماماً دون أي تعديل.

## محتويات النسخة وإحصائياتها الدقيقة

| البند | القيمة الموثقة |
|-------|----------------|
| **الملف** | `database/odoo_raw/01_odoo_raw.sql.gz` |
| **الحجم المضغوط (gzip -9)** | `4.05 MB` (`4,248,645` بايت) |
| **الحجم بعد فك الضغط (SQL)** | `41.97 MB` (`44,005,621` بايت) |
| **محرك القاعدة** | PostgreSQL 16 (`postgres:16-alpine`) |
| **إجمالي الجداول الخام** | `431` جدولاً (`4,565` عموداً) |
| **الجداول المعبّأة بالبيانات** | `161` جدولاً |
| **إجمالي الصفوف المصدَّرة** | `310,199` صفاً |
| **التسلسلات (Sequences)** | `323` تسلسلاً (`135` تسلسلاً نشطاً بقيمه الحالية) |
| **القيود (Constraints)** | `2,074` قيداً (`431` PK، `78` Unique، `35` Check، `1,530` FK) |
| **الفهارس المستقلة (Indexes)** | `383` فهرساً |
| **المشاهد الأصلية (Native Odoo Views)** | `3` مشاهد فقط (`account_root`, `hr_employee_public`, `hr_employee_skill_report`) |
| **مشاهد بيان المخصصة (`v_*`)** | **صفر** (قاعدة Odoo خام 100%) |
| **دور الاتصال لبيان** | `bayan_reader` (كلمة المرور المحلية: `bayan_dev_reader`، صلاحية `SELECT` فقط مع `default_transaction_read_only = on`) |

### أبرز الجداول المعبّأة في القاعدة

| الجدول | عدد الصفوف | الوصف |
|--------|-----------:|-------|
| `op_exam_attendees` | `81,798` | سجلات حضور ودرجات الامتحانات |
| `op_result_line` | `81,798` | تفاصيل نتائج المقررات |
| `op_student_course_op_subject_rel` | `30,018` | ربط تسجيل الطلاب بالمقررات |
| `op_student_fees_details` | `27,266` | تفاصيل الرسوم الدراسية وحالات السداد |
| `ir_model_data` | `17,112` | معرّفات Odoo الداخلية |
| `op_marksheet_line` | `13,633` | كشوف الدرجات الفصلية |
| `op_department_op_faculty_rel` | `7,990` | ربط أعضاء هيئة التدريس بالأقسام |
| `ir_model_fields` | `7,696` | بيانات حقول نماذج Odoo |
| `res_partner` | `5,587` | جهات الاتصال (الطلاب، الموظفون، أولياء الأمور) |
| `op_admission` | `5,403` | طلبات القبول والتسجيل |
| `op_student` / `op_student_course` | `5,003` | سجلات الطلاب وتسجيلاتهم الأكاديمية |
| `op_exam` | `2,058` | جداول الامتحانات |

## طريقة التشغيل محلياً

### 1) تشغيل قاعدة Odoo الخام وحدها (على المنفذ `5433`)

```bash
docker compose -f docker-compose.yml -f docker-compose.odoo-raw.yml up -d university-db
```

عند أول تشغيل فقط، تقوم صورة `postgres:16-alpine` تلقائياً بفك ضغط `01_odoo_raw.sql.gz` واستيراد كامل المخطط والبيانات والقيود والفهارس وإنشاء دور `bayan_reader` (يستغرق ذلك عادةً 10–30 ثانية).

### 2) تشغيل مكدس بيان بالكامل متصلاً بقاعدة Odoo الخام

```bash
docker compose -f docker-compose.yml -f docker-compose.odoo-raw.yml up -d
```

بعد التشغيل، اربط القاعدة مباشرة من واجهة معالج التهيئة (`/setup`) أو **الإعدادات ← قاعدة البيانات** بالقيم التالية: `Host: university-db`، `Port: 5432`، `Database: university`، `Username: bayan_reader`، `Password: bayan_dev_reader`.

للتشغيل على خادم **VPS** خلف Caddy، استخدم:

```bash
./scripts/deploy-vps.sh --domain bayan.yourdomain.com --with-odoo-raw
# أو على IP الخادم مباشرة:
./scripts/deploy-vps.sh --ip YOUR_VPS_IP --with-odoo-raw
```

### 3) التحقق من الجاهزية وصلاحية القراءة فقط

```bash
PGPASSWORD=bayan_dev_reader psql -h localhost -p 5433 -U bayan_reader -d university -c "
  SELECT
    (SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE') AS tables_count,
    (SELECT count(*) FROM op_student) AS students_count,
    (SELECT count(*) FROM op_student_fees_details) AS fees_count,
    (SELECT count(*) FROM op_exam_attendees) AS exam_attendees_count;
"
```

المخرجات المتوقعة: `tables_count = 431`، `students_count = 5003`، `fees_count = 27266`، `exam_attendees_count = 81798`.

### 4) إعادة التهيئة من الصفر (عند الحاجة)

لأن `/docker-entrypoint-initdb.d` يعمل فقط عندما يكون مجلد البيانات فارغاً، أعد بناء المجلد المعزول عند تحديث النسخة كالتالي:

```bash
docker compose -f docker-compose.yml -f docker-compose.odoo-raw.yml rm -sf university-db
docker volume rm bayan_bayan-odoo-raw-data
docker compose -f docker-compose.yml -f docker-compose.odoo-raw.yml up -d university-db
```

## تحديث النسخة لاحقاً من Neon

إذا طرأت تحديثات على قاعدة `university` في Neon وأردت إعادة تصديرها:

```bash
pg_dump "$NEON_UNIVERSITY_ODOO_URI" \
  --no-owner --no-privileges --encoding=UTF8 \
  | gzip -9 > database/odoo_raw/01_odoo_raw.sql.gz
```

> **تنبيه أمني:** لا تضع سلسلة اتصال Neon أو أي مفاتيح API داخل المستودع أو ملفات Git إطلاقاً.
