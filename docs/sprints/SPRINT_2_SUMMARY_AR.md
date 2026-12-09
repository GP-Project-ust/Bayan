# ملخص إنجاز Sprint 2 — وكيل الاسترجاع (RAG) وفهرسة المستندات واللوائح

- **المستودع:** `GP-Project-ust/Bayan`
- **المعلم (Milestone #2):** `Sprint 2 — وكيل RAG وفهرسة المستندات واللوائح`
- **حالة المعلم:** مكتمل ومغلق (`2026-12-10` — قبل الموعد المحدد `2026-12-14`)
- **قائد الفريق:** أحمد علي المتوكل (`@mutawakel-hub`)

---

## 1. الأهداف المحققة والعقود المجمدة
ركز **Sprint 2** على تفعيل مسار الاسترجاع الموثق من اللوائح (`RAG Agent`)، وربطه مع المسار الهجين (`RAG -> SQL -> Reporter`)، وتوحيد فهرسة المستندات، وتجهيز واجهة المستخدم ومجموعة التقييم:

- **تجميد العقود (PR #46 / PR #47):**
  - تثبيت نموذج `CitationItem` (`doc_id`, `doc_title`, `section`, `page`, `excerpt`, `score`) في `backend/app/schemas/chat.py` و`frontend/src/types/index.ts`.
  - توحيد تمرير `citations` و`policy_context` و`route_plan` عبر `AgentState` وحدث SSE الختامي `final` واستجابة `ChatResponse`.
- **التوثيق المعماري (`docs/adr/ADR-007-auth-and-rag-contract.md`):**
  - اعتماد `PBKDF2-HMAC-SHA256` لتجزئة كلمات المرور، والجلسات الخادمية القابلة للإبطال (`bay_sessions` في PostgreSQL)، وتوحيد أبعاد التضمين على `1024` بُعدًا (`bge-m3` محليًا و`Gemini Embeddings` سحابيًا).

---

## 2. مخرجات الفريق حسب المهام وطلبات الدمج

| المهمة | المسؤول | طلب الدمج / الالتزام | أبرز المخرجات |
| :--- | :--- | :--- | :--- |
| `#48` | وليد (`@Waleed310426`) | PR #54 (`f0ab2bc`) | بناء `rag_agent.py` مع البحث المتجهي في Qdrant، عزل المستأجر، استخراج `CitationItem` و`policy_context`، والرفض الصريح عند غياب الدليل. |
| `#49` | عبدالكريم (`@abodAla`) | PR #53 (`5f30aef`) | توحيد التضمين (`1024` بُعدًا)، هدف `make index-docs`، وبوابة `/api/v1/documents` (`GET`, `POST /upload`, `DELETE /{doc_id}`). |
| `#50` | محمد الشريف (`@MohammedALshareef711`) | PR #56 (`ca33483`) | مكون `CitationsList.tsx`، تحديث الأسئلة الافتتاحية الـ 4 في `ChatInput.tsx`، وعميل `documents-api.ts` وتبويب المستندات في `SettingsWorkspace.tsx`. |
| `#51` | محمد نجيب (`@Itmohammed2`) | PR #57 (`8289ee4`) | إضافة 25 سؤالًا ذهبيًا (`Q-0034`–`Q-0058`)، مشغّل `run_rag_faithfulness.py`، اختبارات `test_sprint2_e2e.py`، وتوثيق `ADR-007`. |
| `#52` | أحمد المتوكل (`@mutawakel-hub`) | PR #55 (`60d001f`) + الترقية إلى `main` | ترقية `Supervisor` (`build_route_plan`) والمخطط الهجين في `graph.py`، تفعيل `reporter_agent.py`، ربط `/api/v1/documents`، والدمج النهائي. |

---

## 3. نتائج التحقق والجودة على فرع `dev`
- **نظافة المستودع:** `0` ملفات تحتوي `UTF-8 BOM`، وخلو المستودع من أي أسرار مكشوفة.
- **فحص أسلوب وجودة الكود (`ruff check app tests`):** ناجح دون أخطاء.
- **اختبارات الواجهة الخلفية (`pytest tests`):** **`313 passed, 10 skipped`** (`exit 0` — الاختبارات المتخطاة خاصة بالخدمات الحية الخارجية في وضع `mock`).
- **مجموعة التقييم الذهبية (`evaluation/runners/verify_dataset.py --stats`):** **`58` سؤالًا** (`20 rag_policy`، `5 multi_step`، وبقية فئات SQL والسلامة) ببنية سليمة.
- **بناء واختبارات الواجهة الأمامية (CI `Frontend: بناء الواجهة`):** ناجحة (`vitest run` + `next build`).

---

## 4. الخطوات التالية في Sprint 3
1. إتمام النشر السحابي الكامل (`Vercel` للواجهة + `Render` للباك إند + `Neon` لـ PostgreSQL/pgvector + `Qdrant Cloud` + `Gemini API`).
2. تشغيل تقييم الأمانة والدقة الحي (`run_rag_faithfulness.py` و`run_sql_accuracy.py`) مع اللوائح المفهرسة لتوثيق نتائج الفصل السادس من وثيقة التخرج.
