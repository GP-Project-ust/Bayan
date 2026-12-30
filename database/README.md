# قواعد البيانات في بيان

بيان يتعامل مع **قاعدتين منفصلتين تماماً** — فصل مقصود للأمان:

| القاعدة | الدور | الصلاحية |
|---------|-------|----------|
| **قاعدة المنصة** (`bayan`) | محادثات، ذاكرة المحادثة (pgvector)، سجل التدقيق، إعدادات | قراءة وكتابة |
| **قاعدة الجامعة** (OpenEduCat) | بيانات الاختبار الحقيقية: طلاب، مقررات، رسوم، نتائج | **قراءة فقط — دائماً** |

## الطريق السريع (الموصى به لكل الفريق وCI): القاعدة التجريبية الموحدة — make dev-db

**قاعدة PostgreSQL خفيفة موحدة لكل أعضاء الفريق** — جداولها بأسماء OpenEduCat
الفعلية (`op_student`, `res_partner`, `op_course`, `op_batch`,
`op_student_fees_details`...) ومليئة ببيانات جامعية يمنية اصطناعية (~500 طالب،
هيئة تدريس، رسوم بحالات سداد متنوعة). تعمل فوقها Smart Views الحالية حرفياً،
ودور القراءة فقط `bayan_reader` يُنشأ ويُختبر تلقائياً.

```bash
make dev-db
```

هذا الأمر الواحد يفعل كل شيء: يشغّل حاوية `university-db` (PostgreSQL 16 على
المنفذ **5433**)، يطبّق المخطط، يعبّئ البيانات الاصطناعية الحتمية، ينشئ
المشاهد الثلاثة ودور القراءة، ثم يشغّل التحقق الشامل. التفاصيل الكاملة في
[`university_demo/README.md`](university_demo/README.md).

اختبار اتصالك بصلاحية القراءة فقط (وهي الصلاحية التي يستعملها بيان):

```bash
PGPASSWORD=bayan_dev_reader psql -h localhost -p 5433 -U bayan_reader -d university
```

ثم ضع القيم الجاهزة في `.env` (انظر `.env.example` — قيم القاعدة التجريبية
الموحدة هي الافتراضية هناك: `ODOO_DB_PASSWORD=bayan_dev_reader`).

## خيار اختبار الواقعية الكامل محلياً: قاعدة Odoo 17 الخام (`database/odoo_raw/`)

عند الحاجة إلى اختبار بيان محلياً ضد **قاعدة بيانات Odoo 17 + OpenEduCat الخام
بالكامل** (المصدَّرة من Neon: **431 جدولاً، 161 جدولاً معبّأً، 310,199 صفاً،
5,003 طلاب، دون أي مشاهد `v_*` مخصصة**) دون تشغيل خادم Odoo ثقيل أو الاعتماد
على الاتصال السحابي:

```bash
# تشغيل قاعدة Odoo الخام وحدها على المنفذ 5433 (بمجلد بيانات معزول):
docker compose -f docker-compose.yml -f docker-compose.odoo-raw.yml up -d university-db

# أو تشغيل مكدس بيان بالكامل متصلاً بها:
docker compose -f docker-compose.yml -f docker-compose.odoo-raw.yml up -d
```

تستخدم هذه البيئة مجلد بيانات معزولاً (`bayan-odoo-raw-data`) حتى لا تتعارض
أبداً مع `make dev-db` أو `university_demo/`. راجع التفاصيل والإحصائيات الكاملة
في [`odoo_raw/README.md`](odoo_raw/README.md).

## خيار متقدم: بيئة Odoo 17 الكاملة مع الواجهة (openeducat-yemen-university)

عند الحاجة إلى تشغيل خادم Odoo 17 + OpenEduCat كاملاً مع واجهته الرسومية
(`http://localhost:8069`) يوجد في مستودع
[openeducat-yemen-university](https://github.com/GP-Project-ust/openeducat-yemen-university):

```bash
git clone https://github.com/GP-Project-ust/openeducat-yemen-university.git
cd openeducat-yemen-university
docker compose up -d
# انتظر 2-5 دقائق لأول استعادة، ثم: http://localhost:8069 (admin/admin)
```

منفذ PostgreSQL الخاص بها خارج الحاوية **غير معرّض** افتراضياً —
لتوصيل بيان بها، أضف تعريض المنفذ في `docker-compose.yml` الخاص بها:

```yaml
  db:
    ports:
      - "5433:5432"   # يُعرَّض على 5433 محلياً حتى لا يتعارض مع قاعدة بيان
```

### إنشاء مستخدم القراءة فقط في بيئة Odoo الكاملة (خطوة إلزامية)

بيان **لا يستخدم حساب odoo الإداري إطلاقاً**. في القاعدة التجريبية الموحدة
وقاعدة `odoo_raw` يُنشأ دور `bayan_reader` تلقائياً، أما في بيئة Odoo الكاملة
فأنشئه يدوياً:

```bash
docker compose exec db psql -U odoo -d university
```

```sql
CREATE ROLE bayan_reader WITH LOGIN PASSWORD 'كلمة-مرور-قوية';
GRANT CONNECT ON DATABASE university TO bayan_reader;
GRANT USAGE ON SCHEMA public TO bayan_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO bayan_reader;
-- ليشمل المشاهد الجديدة (Smart Views) التي تُنشأ لاحقاً:
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO bayan_reader;
```

ثم ضع القيم في `.env` (انظر `.env.example` — القسم المخصص لبيئة الاختبار).

## طبقة Smart Views

راجع [`smart_views/`](smart_views/) و[الوثيقة التصميمية](../docs/03_smart_views.md) —
طبقة المشاهد المبسّطة فوق مخطط Odoo، وهي **ابتكار المشروع الأساسي** لرفع دقة NL2SQL.
(المشاهد نفسها جاهزة فوق القاعدة التجريبية الموحدة عبر
`university_demo/03_views_and_reader.sql`).

## قواعد صارمة

1. **ممنوع الكتابة في قاعدة الجامعة** — الاتصال يمر بمستخدم قراءة فقط
   ومعاملة PostgreSQL للقراءة فقط (`default_transaction_read_only=on`)
2. **ممنوع رفع أي dump عشوائي أو غير مضغوط إلى Git** (ملفات `*.dump` محجوبة في
   `.gitignore`) — الاستثناء الوحيد المعتمد هو اللقطة الموثقة والمضغوطة
   `database/odoo_raw/01_odoo_raw.sql.gz` (`4.05 MB`) المخصصة للاختبار المحلي
   على مخطط Odoo الخام
3. أي مخطط جديد لقاعدة المنصة يُدار عبر هجرات Alembic (تُضاف في Sprint 1) — لا تغييرات يدوية
