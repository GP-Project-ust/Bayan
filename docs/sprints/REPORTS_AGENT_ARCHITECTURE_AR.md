# وكيل التقارير في منصة بيان — الوثيقة المعمارية

> الإصدار: Sprint 3 — وكيل التقارير (Reports Agent)
> النطاق: Backend (FastAPI + LangGraph) وواجهة Next.js العربية داخل المستودع الحالي.
> مبدأ حاكم: لا استبدال للفهرسة الدلالية أو SQL Gateway أو RBAC أو إدارة النماذج، ولا كسر للوكلاء الحاليين.

---

## 1. الوضع السابق لوكيل التقارير

قبل هذا العمل كان المسار قائمًا على:

- `supervisor` يصنّف السؤال إلى `sql_agent` / `rag_agent` / `analyst_agent` / `reporter_agent` ثم يبني `route_plan`.
- `reporter_agent` يصوغ الإجابة العربية عبر `get_llm("reporter")` (مع ارتداد حتمي في وضع mock)، وعند طلب تقرير يستدعي `create_reports(state)` من `app/services/reporting/service.py`.
- `service.create_reports` ينشئ ملفات `PDF` و`Word` و`Excel` من حالة الوكيل (`query_results`، `answer`، `analysis`، `citations`) عبر `documents.py`، ويخزنها في `store.py` (SQLite مؤقت في `/tmp` بصلاحية ساعة)، ثم يعيد `ReportArtifact` لكل صيغة.
- نقطة التنزيل `GET /api/v1/reports/{report_id}/download` تعيد التحقق من الصلاحيات (`authorize`) قبل إرجاع الملف.
- الواجهة تعرض: نص الإجابة، جدول النتائج (`ResultsTable`)، بطاقة التحليل والرسوم (`AnalystInsights`)، وشريط تنزيل بسيط (`.cx-report`) بأزرار PDF/DOCX/XLSX.
- التقرير المصدَّر كان نصًا متسلسلًا بسيطًا (عنوان + طلب + نتيجة + صفوف مسطحة)، ولا يوجد عقد تقرير مهيكل بين Backend وFrontend.

## 2. المشكلات المكتشفة

| # | المشكلة | الأثر |
|---|---------|-------|
| 1 | لا يوجد «مخطط تقرير» (Report Planner) مستقل؛ العنوان ثابت «تقرير النتائج — بيان» | لا يتغير التقرير حسب طلب المستخدم أو نوعه |
| 2 | لا يوجد نموذج تقرير مهيكل مشترك بين العرض والتصدير | التقرير المعروض في المحادثة ليس نفس بنية الملف المصدَّر |
| 3 | واجهة المحادثة تعرض التقرير كشريط تنزيل فقط + نص/جدول/رسم مكرر | تجربة غير مؤسسية، ولا أقسام (ملخص تنفيذي، مؤشرات، استنتاجات، قيود، مصادر) |
| 4 | PDF السابق بسيط: بلا أقسام ولا مؤشرات ولا استنتاجات ولا ترقيم صفحات | لا يصلح كمستند مؤسسي A4 |
| 5 | DOCX/XLSX لا تعكسان أقسام التقرير ولا المؤشرات والقيود | تفاوت بين المعروض والمصدَّر |
| 6 | طلب التقرير قد لا يمر عبر `analyst_agent` | قد يُنشأ تقرير بلا مؤشرات أو رسم رغم توفر بيانات رقمية |
| 7 | لا توجد حالات «جزئي/مكتمل» واضحة عند اقتصاص النتائج | قد يُعرض تقرير ناقص كأنه مكتمل |
| 8 | لا توجد اختبارات مخصصة للتخطيط والتجميع وعقد التقرير المهيكل | مخاطر انحدار عند التعديل |
| 9 | Gemini يعيد `response.content` كقائمة كتل؛ تحويلها بـ `str()` يُسرّب `extras/signature` داخل الإجابة والتقرير | نص مشوّه في الملخص وPDF (ظهر في أول اختبار فعلي) |
| 10 | بعد إعادة تشغيل الخدمة يضيع مفتاح Gemini من الذاكرة فتفشل الطلبات بصمت | تعطّل المحادثة والتقارير بدل الارتداد الآمن |
| 11 | `mock_scene_sql` لا يتعرف على «لعدد الطلاب» بسبب لاصقة الجر «لـ»، وأسماء أعمدة عربية مثل `عدد_الطلاب` تظهر بشرطة سفلية | فشل الوضع الحتمي وظهور تسميات غير أنيقة |
| 12 | اختبار دورة onboarding يكتب الفهرس الدلالي في pgvector رغم عزله `BAYAN_ONBOARDING_STATE_BACKEND=memory` (لأن Docker يصدّر `BAYAN_ONBOARDING_USE_PGVECTOR=1`) | تراكم مشاهد مكررة لنفس المستأجر بين التشغيلات وظهور `v_warehouse_shipments` أكثر من مرة |
| 13 | `mock_scene_sql` يعتبر «كل برنامج» اسم برنامج ويولّد `WHERE program_name ILIKE '%كل برنامج%'` | جدول فارغ في البث الحي رغم وجود 30 صفًا في القاعدة |

## 3. المشاريع المرجعية المدروسة

| المشروع | الترخيص (حسب GitHub API) | ما دُرس | ما استُخلص |
|---------|---------------------------|---------|-------------|
| [Alibaba DataAgent](https://github.com/spring-ai-alibaba/DataAgent) | Apache-2.0 | تخطيط التقارير، تنسيق المراحل، إدارة حالة الوكيل، تجميع تقارير متعددة الأقسام (بما فيها واجهة المحادثة `data-agent-frontend-nuxt/app/components/chat`) | فصل «التخطيط» عن «التنفيذ» عن «التجميع»؛ حالة تقرير صريحة (`ready/partial/failed`) |
| [DB-GPT](https://github.com/eosphoros-ai/DB-GPT) | MIT | فصل المكونات الداخلية، تنسيق المهام، إعادة استخدام الأدوات (مهارات `db-analysis/skills/report-generation` و`chart-advisor` و`build-dashboard`) | طبقات خدمة صغيرة داخل الـ Backend بدل Microservice؛ إعادة استخدام `QueryGateway` والفهرسة القائمة |
| [WrenAI](https://github.com/Canner/WrenAI) | NOASSERTION (رخصة مخصصة/غير معيارية) | تجربة المستخدم، عرض النتائج، المؤشرات والرسوم (مخطط الوكيل `core/wren/src/wren/skills_content/wren-planner`) | بطاقات مؤشرات، ترويسة تقرير واضحة، أزرار تصدير ضمن سياق التقرير |
| [Evidence](https://github.com/evidence-dev/evidence) | MIT | بنية التقارير الاحترافية، تنظيم المحتوى، التناسق البصري (مكوّنات `common/reporting-periods` وخيارات الرسوم وتصدير الصور) | ترتيب أقسام ثابت مفاهيميًا (ملخص ← مؤشرات ← تصورات ← جدول ← استنتاجات ← مصادر/قيود) دون قالب جامد |
| [Vanna](https://github.com/vanna-ai/vanna) | MIT | استدعاء الأدوات، المخرجات المنظمة، تنظيم الاستجابات (مكوّن الرسم `components/rich/data/chart.py` وتصدير التقارير) | عقد مخرجات منظم (`ReportDocument`) يستهلكه العرض والتصدير معًا |

> **التراخيص:** لم يُنسخ أي كود من أي مشروع مرجعي. الأفكار المعمارية والتصميمية أُعيد تطبيقها من الصفر داخل معمارية بيان وهويته العربية. لا توجد التزامات ترخيص إضافية على المستودع.

## 4. القرارات المعمارية

1. **وحدة منطقية داخل Backend الحالي** (لا خدمة مستقلة): `app/services/reporting/` + `reporter_agent.py` + عقود `schemas/chat.py`.
2. **نموذج بيانات موحد للتقرير**: `ReportDocument` يُنتَج عبر `compose_report_document(state, plan)`، ويُستخدم للعرض في الواجهة وللتوليد في `PDF/DOCX/XLSX` — فلا تتباعد القيم بين المعروض والمصدَّر.
3. **تخطيط حتمي بلا استدعاء LLM**: `build_report_plan` يشتق العنوان والوصف ونوع التقرير والفترة والأقسام من الطلب + الأدلة المُفرج عنها فقط.
4. **الاستدلال الحسابي حصريًا من البيانات المُفرج عنها**: لا يخترع الـ LLM أرقامًا؛ يُستخدم فقط لصياغة الإجابة النهائية عند وجود مزوّد حقيقي ومادة كافية.
5. **توسعة عقد SSE وChatResponse بحقل اختياري**: `report_document` حقل إضافي لا يكسر المتلقين القدامى؛ الحقول القديمة (`analysis`، `chart`، `table`، `report`، `reports`) باقية كما هي.
6. **إجبار المحلل على مسارات التقارير**: عند طلب تقرير تُصبح الخطة `sql_agent ← analyst_agent ← reporter_agent` (في التوجيه الحتمي واللغوي والهجين) لتوفير مؤشرات ورسم عند توفر بيانات.
7. **الصلاحيات كما هي**: `reports.create` لـ `viewer`/`analyst`، وإعادة التحقق من الصلاحيات ونطاق البيانات (`report_scope`) عند الإنشاء وعند التنزيل. لا تخفيف لأي قيد أمني.
8. **Fail-Closed وحدود واضحة**: النتائج المقتطعة → `status="partial"` + قيود ظاهرة؛ غياب البيانات → رسالة صريحة وعدم اختراع محتوى؛ القيم المقنّعة تُذكر في القيود.
9. **عربية أولًا في العرض والتصدير**: RTL أصيل، خط IBM Plex Sans Arabic، خصائص CSS منطقية، تنسيق أرقام عربي، وتشكيل حروف عربي في PDF عبر `uharfbuzz` + `fpdf2`.
10. **عدم استخدام HTML/Markdown عشوائي**: الواجهة تعرض مكوّنات React معتمدة من عقد منظم، وتُهرّب أي نص قادم من البيانات.
11. **تطبيع محتوى النماذج**: كل الوكلاء يمرون عبر `app/llm/content.py` (`response_text`) لاستخراج النص فقط من كتل Gemini (`type=text`) وتجاهل `extras/signature` وكتل التفكير.
12. **ارتداد آمن عند غياب المفتاح**: إذا كان المزوّد السحابي بلا مفتاح (بعد إعادة تشغيل تفقد الذاكرة المفتاح) يعيد `active_provider`/`get_llm` الوضع الحتمي `mock` بدل فشل الطلب، وتُعرض حالة `meta` بصدق (`mock` / `mock-deterministic`). عند إدخال المفتاح من `/platform/settings` يعود Gemini تلقائيًا.
13. **أدوات النطاق ليست أسماء برامج**: «كل/جميع/كافة» في أسئلة مثل «عدد الطلاب في كل برنامج» تُعامل كنطاق شامل فلا يُضاف شرط `ILIKE`، بينما يبقى ترشيح البرنامج الصريح مثل «في قسم المحاسبة» فعّالًا.

## 5. المكونات وعلاقاتها

| المكوّن | الملف | المسؤولية |
|---------|-------|-----------|
| Report Planner | `backend/app/services/reporting/planner.py` | اشتقاق `ReportPlan` (عنوان، وصف، نوع، فترة، أقسام) من الطلب والأدلة |
| Report Composer | `backend/app/services/reporting/composer.py` | تجميع `ReportDocument` (ملخص، مؤشرات، رسوم، جدول، استنتاجات، مصادر، قيود، حالة) |
| Report Orchestrator | `backend/app/agents/reporter_agent.py` + `backend/app/services/reporting/service.py` | تنسيق الصياغة + إنشاء الملفات + معالجة الأخطاء + إرفاق المعرّف |
| Report Authorization | `service.authorize` + `resource_scope.require_report` | التحقق من الصلاحية ونطاق البيانات قبل الإنشاء وبعد التوليد وقبل التنزيل |
| Export Service | `backend/app/services/reporting/documents.py` | `render_pdf` / `render_docx` / `render_xlsx` / `render_csv` من نفس `ReportDocument` |
| Artifact Store | `backend/app/services/reporting/store.py` | تخزين مؤقت محمي (SQLite، TTL ساعة، حد حجم وحصص) |
| Intent helpers | `backend/app/services/reporting/intent.py` | كشف طلب التقرير وتحديد الصيغة |
| Routing | `backend/app/agents/supervisor.py` | كلمات الرسم/التقرير، خطط التوجيه، إجبار المحلل |
| Contracts | `backend/app/schemas/chat.py` + `backend/app/core/events.py` | `ReportDocument` وما يرتبط به + `FinalPayload.report_document` |
| API | `backend/app/api/v1/endpoints/chat.py`، `stream.py`، `reports.py` | تمرير التقرير في الاستجابة والبث + تنزيل محمي |
| UI | `frontend/src/components/chat/ReportDocumentView.tsx` | عرض التقرير العربي المنظم |
| UI integration | `frontend/src/components/chat/AssistantMessage.tsx` | إظهار `ReportDocumentView` بدل التكرار عند وجود تقرير |
| Charts | `frontend/src/components/chat/AnalystInsights.tsx` | `ChartView` مشترك (أعمدة/خط/دائري/مبعثر) مستخدم داخل التقرير |
| Types | `frontend/src/types/index.ts` | `ReportDocument` / `ReportMetric` / `ReportTable` / `ReportSection` / `ReportSource` |
| Styles | `frontend/src/styles/chat-conversation.css` | أنماط `.cx-reportdoc*` العربية المتجاوبة |

## 6. Architecture Diagram

```mermaid
flowchart TB
    subgraph Client["واجهة Next.js (RTL)"]
        Chat["ChatInterface"]
        Msg["AssistantMessage"]
        RDV["ReportDocumentView"]
        Chart["ChartView (AnalystInsights)"]
        Msg --> RDV
        RDV --> Chart
        Chat --> Msg
    end

    subgraph API["FastAPI"]
        ChatEP["/api/v1/chat"]
        StreamEP["/api/v1/chat/stream (SSE)"]
        ReportsEP["/api/v1/reports/{id}/download"]
    end

    subgraph Graph["LangGraph"]
        Sup["supervisor"]
        SQL["sql_agent"]
        RAG["rag_agent"]
        Ana["analyst_agent"]
        Rep["reporter_agent"]
        Sup --> SQL --> Ana --> Rep
        Sup --> RAG
    end

    subgraph Reporting["app/services/reporting"]
        Planner["planner.build_report_plan"]
        Composer["composer.compose_report_document"]
        Service["service.create_reports / authorize"]
        Docs["documents render_pdf/docx/xlsx/csv"]
        Store[("store.py SQLite TTL 1h")]
        Planner --> Composer
        Service --> Composer
        Service --> Docs
        Service --> Store
    end

    subgraph Existing["مكونات بيان القائمة (بدون استبدال)"]
        Gateway["QueryGateway + RBAC + Tenant"]
        Catalog["الفهرسة الدلالية pgvector / Catalog v2"]
        LLM["إدارة نماذج الذكاء (provider factory)"]
    end

    ChatEP --> Sup
    StreamEP --> Sup
    Sup --> Gateway
    SQL --> Gateway
    SQL --> Catalog
    Rep --> Planner
    Rep --> Service
    Rep --> LLM
    ReportsEP --> Store
    ReportsEP --> Service
    ChatEP --> RDV
    StreamEP --> RDV
```

## 7. Workflow Diagram

```mermaid
flowchart TD
    A["استقبال طلب المستخدم"] --> B["التحقق من الهوية وسياق المؤسسة"]
    B --> C["فهم الطلب وتحديد النية (supervisor)"]
    C --> D{"هل يتضمن طلب تقرير؟"}
    D -- نعم --> E["خطة: sql ← analyst ← reporter"]
    D -- لا --> F["المسار القائم كما هو"]
    E --> G["التحقق من صلاحيات البيانات (QueryGateway + allowed_views)"]
    G --> H["استرجاع السياق الدلالي المصرح به (Catalog/pgvector)"]
    H --> I["استرجاع البيانات عبر SQL Gateway (قراءة فقط)"]
    I --> J["تحليل إحصائي حتمي + رسم (analyst_agent)"]
    J --> K["بناء خطة التقرير (build_report_plan)"]
    K --> L["تجميع ReportDocument من الأدلة المُفرج عنها (compose_report_document)"]
    L --> M["إنشاء الملفات المصرح بها (PDF/DOCX/XLSX) + إعادة التحقق"]
    M --> N{"نجح التصدير؟"}
    N -- نعم --> O["إرفاق report_id وإرسال report_document + reports"]
    N -- لا --> P["إبقاء معاينة التقرير + إضافة القيد و report_error"]
    O --> Q["عرض ReportDocumentView عربيًا"]
    P --> Q
    Q --> R["تصدير/تنزيل عند طلب المستخدم (تحقق مكرر)"]
```

## 8. Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    participant U as المستخدم
    participant UI as ChatInterface
    participant API as /chat/stream
    participant SUP as supervisor
    participant SQL as sql_agent
    participant ANA as analyst_agent
    participant REP as reporter_agent
    participant SVC as reporting.service
    participant DOC as reporting.documents
    participant ST as reporting.store
    participant DL as /reports/{id}/download

    U->>UI: «أنشئ تقريرًا عن عدد الطلاب حسب البرنامج»
    UI->>API: POST SSE (question + history)
    API->>SUP: تشغيل المخطط (هوية + مستأجر + مشاهد)
    SUP-->>API: agent_end (route_plan = sql ← analyst ← reporter)
    SUP->>SQL: استعلام عبر QueryGateway
    SQL-->>API: agent_end + rows + report_scope
    SQL->>ANA: تحليل الصفوف
    ANA-->>API: agent_end + analysis + chart
    ANA->>REP: تجميع الإجابة
    REP->>REP: build_report_plan
    REP->>SVC: create_reports(state)
    SVC->>SVC: authorize (reports.create + report_scope)
    SVC->>DOC: render_pdf/docx/xlsx(document)
    DOC-->>SVC: bytes
    SVC->>ST: save (tenant, owner, membership, TTL)
    ST-->>SVC: report_id
    SVC-->>REP: ReportArtifact[]
    REP->>REP: compose_report_document(report_id)
    REP-->>API: agent_end + report + reports + report_document
    API-->>UI: event: final (answer, table, analysis, chart, reports, report_document)
    UI->>U: ReportDocumentView (أقسام عربية + تنزيل)
    U->>DL: تنزيل PDF/Word/Excel
    DL->>ST: load (tenant + owner + membership)
    DL->>SVC: authorize(metadata)
    SVC-->>DL: مسموح
    DL-->>U: ملف التقرير
```

## 9. عقود البيانات

### `ReportDocument` (Backend: `app/schemas/chat.py` — Frontend: `types/index.ts`)

| الحقل | النوع | الوصف |
|-------|-------|-------|
| `report_id` | `str \| None` | معرّف الملف المرتبط (إن نجح التصدير) |
| `title` | `str` | عنوان التقرير بالعربية |
| `description` | `str` | وصف موجز ونوع التقرير |
| `language` / `direction` | `"ar"` / `"rtl"` | اللغة واتجاه العرض |
| `status` | `ready \| partial \| failed` | حالة الاكتمال الفعلية |
| `generated_at` | ISO datetime | وقت الإنشاء |
| `period` | `str \| None` | الفترة الزمنية المستخرجة من الطلب أو البيانات |
| `summary` | `str` | الملخص التنفيذي (من المحلل أو الإجابة) |
| `metrics` | `ReportMetric[]` | مؤشرات (مفتاح، تسمية عربية، قيمة، تنسيق) |
| `charts` | `ChartPayload[]` | مواصفات الرسوم المعتمدة (نفس عقد Sprint 3) |
| `tables` | `ReportTable[]` | جدول بعناوين أعمدة عربية وصفوف وقيمة الاقتصاص |
| `sections` | `ReportSection[]` | أقسام التقرير بترتيب العرض الديناميكي |
| `conclusions` | `str[]` | استنتاجات مبنية على الأرقام الفعلية |
| `sources` | `ReportSource[]` | المشهد/المستندات المسموح بإظهارها |
| `limitations` | `str[]` | القيود (اقتصاص، قيم مقنّعة، غياب رسم/بيانات، فشل تصدير) |

### التغييرات على العقود القائمة (إضافية فقط)

- `FinalPayload.report_document: ReportDocument | None` في `app/core/events.py` (حدث `final`).
- `ChatResponse.report_document: ReportDocument | None` في `app/schemas/chat.py`.
- `AgentState.report_document` في `app/agents/state.py`.
- `ReportArtifact` و`AnalysisPayload` و`ChartPayload` و`TablePayload` دون تغيير.

## 10. تصاميم الواجهات العربية

- **`ReportDocumentView`** (`frontend/src/components/chat/ReportDocumentView.tsx`):
  - `<article dir="rtl" lang="ar">` مع رأس تقرير: شعار نصي «تقرير بيان»، العنوان، الوصف، تاريخ الإنشاء بصيغة عربية (`Intl.DateTimeFormat("ar")`)، الفترة الزمنية، شارة الحالة (مكتمل/جزئي).
  - خيارات التصدير داخل الرأس (PDF/DOCX/XLSX) مع حالات انتظار وخطأ.
  - لافتة صريحة عند `status="partial"`.
  - أقسام ديناميكية حسب `sections`: الملخص التنفيذي، بطاقات المؤشرات (`<dl>`)، الرسوم عبر `ChartView`، جدول تفصيلي قابل للتمرير أفقيًا مع `tabIndex=0`، الاستنتاجات، القيود، مصادر البيانات.
  - كل النصوص تُعرض عبر React (تهريب تلقائي) — لا HTML/JS من النموذج.
- **تكامل الرسالة** (`AssistantMessage.tsx`): عند وجود `reportDocument` يُعرض التقرير المهيكل بدل التكرار (نص/جدول/تحليل/شريط تنزيل قديم)، مع الإبقاء على أزرار النسخ/إعادة التوليد و«استعلام SQL»؛ وعند غيابه يبقى السلوك القديم متوافقًا.
- **الرسم المشترك**: تصدير `ChartView` و`hasRenderableChart` و`CHART_TYPE_LABELS` من `AnalystInsights.tsx` وإعادة استخدامها دون تكرار منطق الرسم.
- **CSS** (`chat-conversation.css` — قسم `.cx-reportdoc*`): هوية بيان (كحلي `#0a2342`، تيل `#007681`)، حدود رفيعة، ظلال هادئة، خصائص منطقية (`margin-inline-start`, `padding-inline`, `text-align: start`)، استجابة للشاشات الصغيرة (شبكة مؤشرات عمودين، أزرار تبدأ من البداية)، حالات تركيز واضحة، ومنع اقتطاع النصوص (`overflow-wrap: anywhere`).
- **الاتجاه والأرقام**: أرقام منسقة عبر `Intl.NumberFormat("ar")` داخل `<bdi>` في المؤشرات، والجداول `dir="rtl"`، والتواريخ بصيغة عربية.

## 11. تصاميم التقارير

- **العنوان**: «تقرير عن <موضوع الطلب>» بعد تنظيف كلمات الأمر («أنشئ»، «تقريرًا»، «عن»).
- **الوصف**: يوضح نوع التقرير (إحصائي / مقارن / زمني-اتجاهي / تفصيلي).
- **الأقسام الديناميكية** (لا قالب جامد): تُضاف الأقسام فقط عند وجود محتوى فعلي:
  - الملخص التنفيذي ← من ملخص المحلل أو الإجابة أو صياغة من عدد الصفوف.
  - المؤشرات الرئيسية ← حتى 8 مؤشرات مرتّبة (عدد الصفوف، المتوسط، المجموع، الوسيط، الأدنى، الأعلى، عدد القيم، الانحراف، عدد الفترات).
  - التصورات البيانية ← الرسم المعتمد من `analyst_agent` فقط.
  - الجدول التفصيلي ← من `TablePayload.from_results` مع تسميات عربية.
  - النتائج التحليلية ← الاتجاه + أعلى/أدنى قيمة في الرسم + القيم اللافتة.
  - الملاحظات والقيود ← الاقتصاص، الجزئية، غياب الرسم، القيم المقنّعة، غياب الأدلة، فشل التصدير.
  - مصادر البيانات ← المشهد المعتمد والمراجع المسترجعة.
- **الحالة**: `ready` عند اكتمال الأدلة، `partial` عند الاقتصاص أو `analysis.partial`، ويُرفق التقرير عند فشل التصدير كمعاينة مع قيد صريح.

## 12. آلية التصدير

| الصيغة | التطبيق | خصائص الجودة |
|--------|---------|---------------|
| PDF | `render_pdf` عبر `fpdf2` + `uharfbuzz` + خط `IBMPlexSansArabic-Regular.woff2` | A4، RTL وتشكيل عربي، رأس بهوية بيان، أقسام من `ReportDocument`، مؤشرات، رسم أعمدة مبسط، جدول تفصيلي، استنتاجات، قيود، مصادر، تذييل «صفحة X من Y» |
| DOCX | `render_docx` (OOXML مباشر) | RTL، جداول عربية بترتيب بصري صحيح، مؤشرات، أقسام، مراجع، ملاحظات |
| XLSX | `render_xlsx` عبر `openpyxl` | ورقة «التقرير» للبيانات (RTL، تنسيق أرقام، تجميد الرأس)، وتُضاف «المؤشرات» و«الملخص» فقط عند وجود محتوى، مع حماية من حقن الصيغ (`=`, `+`, `-`, `@`) |
| CSV | `render_csv` | UTF-8 مع BOM، أسماء أعمدة عربية، حماية من حقن الصيغ |

- **نفس النموذج**: `service.create_report` يبني `ReportDocument` مرة واحدة ويمرره إلى كل مُصدِّر (`document=...`)، ولذلك تتطابق القيم المعروضة والمصدَّرة.
- **الأمان**: `authorize` يُنفَّذ قبل التوليد وبعده؛ الملفات تُخزَّن بمعرّف عشوائي وتُربط بـ (tenant، owner، membership) وتُعاد مراجعة الصلاحيات عند التنزيل. لا مسارات ملفات من العميل.

## 13. نتائج الاختبارات

الاختبارات المنفذة فعليًا في هذه البيئة (آخر تحديث بعد إغلاق فشلي onboarding والبث الحي):

```text
# مجموعة الاختبارات الخلفية كاملة (مع جبل المستودع كاملًا)
docker compose run --rm -v <repo>:/repo -w /repo/backend backend \
  sh -c "PYTHONPATH=/repo/backend python -m pytest tests -ra"
→ 601 passed, 166 skipped in 54.08s  (0 failed)

# اختبارات التقارير وصلاحيات التقارير
docker compose run --rm -v <repo>/backend:/app -w /app backend \
  python -m pytest -q tests/test_reporting_planner_composer.py \
  tests/test_reporting_agent.py tests/test_reporting_documents.py \
  tests/test_rbac_security_tiers.py -k "reporting or report or reports"
→ 23 passed

# التوجيه والتخطيط والبث وonboarding
... pytest -q tests/test_mock_query_routing.py tests/test_stream.py \
  tests/test_onboarding_api_endpoints.py
→ 21 passed
```

- `test_reporting_planner_composer.py` (جديد): تخطيط العنوان/النوع/الفترة/الأقسام، اكتشاف المقارنة، حالة الاقتصاص، التجميع من الأدلة، القيود، عدم اختراع بيانات عند غيابها، إرفاق `report_document` من `reporter_agent`، معاينة عند فشل التصدير، عقد حدث `final`.
- `test_reporting_agent.py`: صلاحية `viewer` لإنشاء التقرير، رسالة رفض واضحة، استقلالية الصيغ عند فشل إحداها.
- `test_reporting_documents.py`: PDF عربي بأقسام وصفحات، XLSX بأوراق شرطية RTL، حماية حقن الصيغ، DOCX بأقسام وقيود.
- `test_mock_query_routing.py` (موسّع): «في كل برنامج / لكل برنامج / جميع البرامج» لا تُفسَّر اسم برنامج، مع بقاء ترشيح البرنامج الصريح مثل «في قسم المحاسبة» فعّالًا.

```text
cd frontend
npm test -- --run   (vitest run)
→ 20 ملفًا، 182 اختبارًا ناجحًا (يشمل report-document.test.tsx الجديد)
npm run lint  (tsc --noEmit)
→ بلا أخطاء
```

- `report-document.test.tsx` (جديد): RTL واللغة العربية، العنوان/التاريخ/الفترة/الحالة، الملخص، المؤشرات، الرسم (`<svg>`)، الجدول بتسميات عربية، الاستنتاجات، القيود، المصادر، أزرار التنزيل، تهريب `<script>`، وإخفاء التكرار في `AssistantMessage`.

**ملاحظات صدق حول الاختبارات:**
- تم اختبار التدفق الحقيقي عبر HTTP (`/api/v1/chat/stream` ثم `/api/v1/reports/{id}/download`) بحساب `viewer` في مستأجر «تعليم» والسؤال «انشاء تقرير لعدد الطلاب»:
  - مع Gemini مفعّلًا: وُلد `report_document` بعنوان «تقرير عن عدد الطلاب» (30 صفًا، 8 مؤشرات، رسم، جدول) وملفات PDF/DOCX/XLSX، والإجابة العربية نظيفة بلا `extras/signature`.
  - بعد إعادة تشغيل الخدمة وغياب المفتاح: ارتدّ التطبيق تلقائيًا إلى `mock` وأنتج تقريرًا كاملًا (6 برامج) بدل الفشل.
- تم التحقق البصري من ملف PDF المُصدَّر بتحويل الصفحة إلى صورة عبر أداة مؤقتة (PyMuPDF، ليست تبعية للمشروع): الحروف العربية متصلة ومرتبة RTL، العناوين والأقسام والمؤشرات والرسم والجدول والتذييل «صفحة 1 من 2» ظاهرة دون تداخل أو خروج عن الصفحة، والتاريخ يظهر كاملًا، وأسماء الأعمدة العربية تظهر دون شرطات سفلية.
- `test_stream.py` كاملًا ناجح بما فيه `test_stream_final_carries_table_with_live_db`: القاعدة الحية تعيد 30 صفًا في حدث `final` بعد تصحيح `_program_filter` ليعامل أدوات النطاق («كل/جميع/كافة») كنطاق لا كاسم برنامج.
- `test_onboarding_api_lifecycle_and_tenant_isolation` ناجح بعد عزل الفهرسة الدلالية في الاختبار (`BAYAN_ENV=test` وحذف `BAYAN_ONBOARDING_USE_PGVECTOR`)؛ سابقًا كان Docker يفرض pgvector فتتراكم نسخ `v_warehouse_shipments` تحت `source_id` عشوائي جديد لكل تشغيل. نُظّفت صفوف `test-tenant` اليتيمة من قاعدة التطوير (112 صفًا) ولا يعيد الاختبار إضافتها.
- الاختبارات الـ 166 المتخطاة تشمل اختبارات pgvector الحية المشروطة بـ `pgserver` أو `BAYAN_TEST_DATABASE_URL` واختبارات تكامل مشروطة ببيانات/خدمات اختيارية؛ لا يوجد فشل وظيفي متبقٍ.

## 14. الملفات الجديدة والمعدلة

### جديدة

- `backend/app/services/reporting/planner.py`
- `backend/app/services/reporting/composer.py`
- `backend/tests/test_reporting_planner_composer.py`
- `frontend/src/components/chat/ReportDocumentView.tsx`
- `frontend/src/components/chat/__tests__/report-document.test.tsx`
- `docs/sprints/REPORTS_AGENT_ARCHITECTURE_AR.md` (هذه الوثيقة)

### معدلة (نطاق وكيل التقارير)

- `backend/app/agents/state.py` — إضافة `report_document`.
- `backend/app/agents/reporter_agent.py` — التخطيط، التجميع، إرفاق `report_document`، معاينة عند الفشل.
- `backend/app/agents/supervisor.py` — إجبار `analyst_agent` لطلبات التقارير والرسوم.
- `backend/app/services/reporting/service.py` — تمرير `ReportDocument` الموحد للمصدّرات.
- `backend/app/services/reporting/documents.py` — إعادة بناء PDF/DOCX/XLSX من `ReportDocument` مع تحسينات عربية وأمان.
- `backend/app/schemas/chat.py` — عقود `ReportDocument` وحقولها.
- `backend/app/core/events.py` — `FinalPayload.report_document`.
- `backend/app/api/v1/endpoints/chat.py` — تطبيع وإرجاع `report_document`.
- `backend/app/api/v1/endpoints/stream.py` — تمرير `report_document` في حدث `final`.
- `backend/tests/test_reporting_documents.py` — اختبارات الأقسام والأوراق والحماية.
- `backend/tests/test_mock_query_routing.py` — اختبارات ترشيح البرنامج وعدم تفسير أدوات النطاق كأسماء برامج.
- `backend/tests/test_onboarding_api_endpoints.py` — عزل الفهرسة الدلالية في اختبار دورة onboarding.
- `frontend/src/types/index.ts` — أنواع التقرير المهيكل وحقل `report_document`.
- `frontend/src/components/chat/AssistantMessage.tsx` — عرض `ReportDocumentView` ومنع التكرار.
- `frontend/src/components/chat/AnalystInsights.tsx` — تصدير `ChartView` و`hasRenderableChart` و`CHART_TYPE_LABELS`.
- `frontend/src/components/chat/ChatInterface.tsx` — تعيين `reportDocument` من حدث `final`.
- `frontend/src/styles/chat-conversation.css` — أنماط التقرير المهيكل.

## 15. القيود والأعمال المتبقية

1. **التوضيح التفاعلي (Clarification)**: الطلبات الغامضة جدًا تُعامل حاليًا برسالة «لا توجد نتائج موثقة كافية» بدل جولة توضيح مستقلة. يمكن إضافة حقل `clarification` في `ReportPlan` لاحقًا دون تغيير العقد.
2. **حفظ/أرشفة التقارير**: التخزين الحالي مؤقت (TTL ساعة، SQLite داخل الحاوية) ولا توجد قائمة «تقارير محفوظة» دائمة؛ إن أُريد ذلك لاحقًا يُضاف جدول/مستودع دائم مع نفس نموذج `ReportDocument` والتحقق من الصلاحيات.
3. **تكافؤ الرسم في PDF**: PDF يرسم الأعمدة بشكل مبسط من بيانات الرسم، بينما الواجهة تعرض SVG كاملًا (أعمدة/خط/دائري/مبعثر)؛ يمكن لاحقًا توليد صور SVG→PDF أو تضمين صور للرسوم.
4. **التحقق البصري للواجهة (Frontend)**: تحقق PDF تم بصريًا؛ يبقى فتح صفحة المحادثة فعليًا ببيانات حقيقية وتنزيل التقارير بحساب `viewer` للمراجعة النهائية للاتجاه والجداول والرسوم على شاشات مختلفة.
5. **اختبارات pgvector المباشرة**: 166 اختبارًا متخطى في هذه البيئة لأن `pgserver` أو `BAYAN_TEST_DATABASE_URL` غير متاحين؛ ينبغي تشغيلها في CI لتغطية مسارات التخزين المتجهي الحية. أما الاختبارات غير المتخطاة فكلها ناجحة (601).
6. **اختبار تكامل حقيقي عبر الواجهة**: إنشاء تقرير وتنزيله بحساب `viewer` فعلي في المتصفح للتأكد من دورة الصلاحيات والتنزيل.
