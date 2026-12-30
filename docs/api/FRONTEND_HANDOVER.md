# دليل تسليم الواجهة الأمامية (Frontend Handover — Backend v1.0.0 Frozen)

الواجهة الأمامية (`frontend/`) مفصولة تماماً عن الواجهة الخلفية (`backend/`) وتتواصل معها عبر **REST API + SSE** من خلال متغير بيئة واحد فقط: `NEXT_PUBLIC_API_URL`.

## 1. تشغيل الواجهة الأمامية باستقلالية تامة

### الخيار أ — الربط ضد الخادم السحابي (الأسرع، بدون Docker)
في مجلد `frontend/` أنشئ ملف `.env.local`:
```env
NEXT_PUBLIC_API_URL=https://bayan-backend-ztjm.onrender.com
```
ثم شغّل:
```bash
cd frontend
npm install
npm run dev
```

### الخيار ب — الربط ضد باك إند محلي في Docker
من جذر المشروع شغّل الباك إند فقط:
```bash
# Windows (PowerShell)
./scripts/start-local.ps1 -BackendOnly

# Linux / macOS
bash scripts/start-local.sh --backend-only
```
ثم في مجلد `frontend/.env.local`:
```env
NEXT_PUBLIC_API_URL=http://localhost:8000
```
ويمكن تصفح وتجربة جميع نقاط النهاية مباشرة عبر **Swagger UI**: `http://localhost:8000/docs` أو قراءة العقد المجمّد في [`docs/api/openapi.json`](./openapi.json).

---

## 2. المصادقة وصيغة الأخطاء
- **المصادقة:** أرسل الترويسة `Authorization: Bearer <access_token>` في جميع الطلبات بعد تسجيل الدخول عبر `POST /api/v1/auth/login`.
- **صيغة الخطأ القياسية:** تعيد الخلفية كائن JSON بصيغة `{"detail": "..."}` أو `{"detail": {"code": "...", "message": "..."}}`.

---

## 3. ملخص نقاط النهاية المجمّدة (84 مساراً في OpenAPI)
| المجموعة | البادئة | الوظيفة |
|---|---|---|
| الصحة والجاهزية | `GET /api/v1/health` | حالة الخادم وقاعدة البيانات و`pgvector` |
| التهيئة الأولية | `/api/v1/setup/*` | حالة التهيئة، إنشاء المالك، بيانات المؤسسة، الذكاء الاصطناعي، قاعدة البيانات |
| المصادقة والملف الشخصي | `/api/v1/auth/*` | تسجيل الدخول/الخروج، `/me`، تغيير كلمة المرور |
| المحادثة والبث المباشر | `POST /api/v1/chat` و `POST /api/v1/chat/stream` | الإجابة المتزامنة أو بث SSE (`meta`, `agent_start`, `agent_end`, `token`, `final`, `error`) |
| سجل المحادثات | `/api/v1/conversations/*` | استعراض وحذف المحادثات المعزولة لكل مستخدم |
| المستندات واللوائح (OCR) | `/api/v1/documents/*` | رفع `PDF/DOCX/TXT` (حتى 10MB مع OCR تلقائي)، العرض، الحذف |
| هوية التقارير والتصدير | `/api/v1/reports/branding*` و `/api/v1/reports/{id}/download` | تخصيص الشعار والترويسة والتذييل والألوان وتحميل `PDF/DOCX/XLSX` |
| إعدادات الذكاء وOCR | `/api/v1/ai/settings*` | إدارة المزوّد (`gemini/openai/ollama`)، النموذج، `ocr_provider`، واختبار الاتصال |
| هندسة أوامر الوكلاء | `/api/v1/ai/agent-instructions*` | قراءة وتحديث وإعادة تعيين تعليمات كل وكيل |
| المستخدمون والصلاحيات | `/api/v1/users/*` | إدارة الأعضاء والأدوار والمشاهد المسموحة |
| الفهرسة الذكية والتهيئة | `/api/v1/onboarding/*` | ربط المصادر والفهرسة الذكية (`smart-index`) |
| سجل التدقيق | `/api/v1/audit/*` | عرض السجل وتصديره بصيغة `CSV` |

---

## 4. قواعد العمل لمطور الواجهة الأمامية
- عدّل داخل مجلد `frontend/` فقط دون تغيير أي ملف داخل `backend/`.
- جميع الإجراءات والإعدادات متاحة عبر الـ API أعلاه ولا تتطلب تعديل `.env` من المستخدم النهائي.
- قبل فتح Pull Request، تحقق محلياً بـ:
  ```bash
  cd frontend && npx tsc --noEmit && npm run build
  ```
