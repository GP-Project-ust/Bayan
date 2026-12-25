"use client";

/** معالج التهيئة الأولية للنسخة المؤسسية الواحدة (مسار /setup).
 * 5 خطوات عملية ومبسطة:
 * 1. حساب مسؤول تقنية المعلومات (المالك)
 * 2. هوية المؤسسة وتوليد مسودة توجيهات الوكلاء
 * 3. إعداد واختبار نموذج الذكاء (محلي Ollama أو سحابي عبر API)
 * 4. ربط أي قاعدة بيانات PostgreSQL (عبر رابط DSN مثل Neon أو حقول الاتصال)
 * 5. الإتمام والانطلاق إلى /chat
 */

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  bootstrapOwner,
  completeSetup,
  fetchSetupStatus,
  saveInstitution,
  saveSetupAI,
  saveSetupDatabase,
  SetupDatabasePayload,
  SetupStatus,
  testSetupAI,
  testSetupDatabase,
} from "@/lib/setup-api";

type Step = 1 | 2 | 3 | 4 | 5;
type AiMode = "openrouter" | "openai" | "gemini" | "ollama";
type DbInputMode = "dsn" | "fields";

export default function SetupPage() {
  const router = useRouter();
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState<SetupStatus | null>(null);
  const [step, setStep] = useState<Step>(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");

  // الخطوة 1: حساب المالك (IT Admin)
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [setupToken, setSetupToken] = useState("");

  // الخطوة 2: هوية المؤسسة
  const [instName, setInstName] = useState("");
  const [instType, setInstType] = useState<
    "university" | "college" | "institute" | "organization"
  >("university");
  const [instLogo, setInstLogo] = useState("");
  const [instDesc, setInstDesc] = useState("");
  const [draftInstructions, setDraftInstructions] = useState("");

  // الخطوة 3: نموذج الذكاء (محلي أو API)
  const [aiMode, setAiMode] = useState<AiMode>("openrouter");
  const [aiModel, setAiModel] = useState("openai/gpt-4o-mini");
  const [aiApiKey, setAiApiKey] = useState("");
  const [aiBaseUrl, setAiBaseUrl] = useState("https://openrouter.ai/api/v1");
  const [ollamaUrl, setOllamaUrl] = useState("http://localhost:11434");

  // الخطوة 4: قاعدة البيانات (عامة لأي PostgreSQL سحابية أو محلية)
  const [dbMode, setDbMode] = useState<DbInputMode>("dsn");
  const [dbDsn, setDbDsn] = useState("");
  const [dbHost, setDbHost] = useState("");
  const [dbPort, setDbPort] = useState("5432");
  const [dbName, setDbName] = useState("");
  const [dbUser, setDbUser] = useState("");
  const [dbPassword, setDbPassword] = useState("");
  const [dbSsl, setDbSsl] = useState<"prefer" | "require" | "disable">("require");
  const [discoveredViews, setDiscoveredViews] = useState<string[]>([]);
  const [discoveredTables, setDiscoveredTables] = useState<string[]>([]);

  useEffect(() => {
    let cancelled = false;
    fetchSetupStatus().then((st) => {
      if (cancelled) return;
      if (st?.setup_completed) {
        router.replace("/login");
        return;
      }
      setStatus(st);
      if (st?.initialized) {
        setInstName(st.institution_name || "");
        setStep(2);
      }
      setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [router]);

  const handleAiModeChange = (mode: AiMode) => {
    setAiMode(mode);
    if (mode === "openrouter") {
      setAiBaseUrl("https://openrouter.ai/api/v1");
      setAiModel("openai/gpt-4o-mini");
    } else if (mode === "openai") {
      setAiBaseUrl("");
      setAiModel("gpt-4o-mini");
    } else if (mode === "gemini") {
      setAiBaseUrl("");
      setAiModel("gemini-2.5-flash");
    } else {
      setOllamaUrl("http://localhost:11434");
      setAiModel("qwen2.5:14b");
    }
  };

  const buildDbPayload = (): SetupDatabasePayload => {
    if (dbMode === "dsn") {
      return {
        dsn: dbDsn.trim(),
        allowed_views: discoveredViews,
      };
    }
    return {
      host: dbHost.trim(),
      port: Number(dbPort) || 5432,
      database: dbName.trim(),
      username: dbUser.trim(),
      password: dbPassword,
      sslmode: dbSsl,
      allowed_views: discoveredViews,
    };
  };

  const handleCreateOwner = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setInfo("");
    setBusy(true);
    try {
      const res = await bootstrapOwner({
        display_name: displayName.trim(),
        email: email.trim(),
        password,
        setup_token: setupToken.trim(),
      });
      setStatus(res.setup);
      setStep(2);
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر إنشاء حساب المالك.");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveInstitution = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setInfo("");
    setBusy(true);
    try {
      const res = await saveInstitution({
        institution_name: instName.trim(),
        institution_type: instType,
        institution_logo_url: instLogo.trim(),
        institution_description: instDesc.trim(),
      });
      setStatus(res.status);
      setDraftInstructions(res.generated_instructions);
      setStep(3);
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر حفظ بيانات المؤسسة.");
    } finally {
      setBusy(false);
    }
  };

  const buildAIPayload = () => {
    const provider: "ollama" | "openai" | "gemini" =
      aiMode === "openrouter" ? "openai" : aiMode;
    const embeddingDefaults: Record<AiMode, { model: string; dims: number }> = {
      openrouter: { model: "openai/text-embedding-3-small", dims: 1536 },
      openai: { model: "text-embedding-3-small", dims: 1536 },
      gemini: { model: "gemini-embedding-001", dims: 1024 },
      ollama: { model: "bge-m3", dims: 1024 },
    };
    const emb = embeddingDefaults[aiMode];
    return {
      llm_provider: provider,
      llm_model: aiModel.trim() || undefined,
      embedding_model: emb.model,
      embedding_dimensions: emb.dims,
      api_key: aiMode !== "ollama" && aiApiKey.trim() ? aiApiKey.trim() : undefined,
      openai_base_url:
        aiMode === "openrouter" || aiMode === "openai" ? aiBaseUrl.trim() : undefined,
      ollama_base_url: aiMode === "ollama" ? ollamaUrl.trim() : undefined,
    };
  };

  const handleSaveAI = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setInfo("");
    setBusy(true);
    try {
      const res = await saveSetupAI(buildAIPayload());
      setStatus(res.setup);
      setStep(4);
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر حفظ إعدادات النموذج.");
    } finally {
      setBusy(false);
    }
  };

  const handleTestAI = async () => {
    setError("");
    setInfo("");
    setBusy(true);
    try {
      await saveSetupAI(buildAIPayload());
      const testRes = await testSetupAI();
      const checks = testRes.checks ?? [];
      const failed = checks.filter((c) => !c.ok);
      if (failed.length === 0) {
        setInfo("تم التحقق من اتصال النموذج بنجاح.");
      } else {
        setError(failed.map((c) => `${c.name}: ${c.detail}`).join(" | "));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر اختبار اتصال النموذج.");
    } finally {
      setBusy(false);
    }
  };

  const handleTestDb = async () => {
    setError("");
    setInfo("");
    setBusy(true);
    try {
      const res = await testSetupDatabase(buildDbPayload());
      if (res.ok) {
        setDiscoveredViews(res.discovered_views);
        setDiscoveredTables(res.discovered_tables);
        setInfo(
          `${res.message} — القاعدة: ${res.database} (${res.discovered_views.length} عرض، ${res.discovered_tables.length} جدول)`
        );
      } else {
        setError(res.message);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "فشل اختبار الاتصال.");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveDb = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setInfo("");
    setBusy(true);
    try {
      await saveSetupDatabase(buildDbPayload());
      setStep(5);
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر حفظ إعدادات القاعدة.");
    } finally {
      setBusy(false);
    }
  };

  const handleComplete = async () => {
    setError("");
    setBusy(true);
    try {
      await completeSetup();
      router.replace("/chat");
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر إتمام التهيئة.");
      setBusy(false);
    }
  };

  if (loading) {
    return (
      <main
        dir="rtl"
        className="flex min-h-screen items-center justify-center bg-slate-50 text-slate-600"
      >
        جارٍ التحقق من حالة تهيئة المنصة…
      </main>
    );
  }

  return (
    <main dir="rtl" className="min-h-screen bg-slate-50 px-4 py-10 text-slate-900">
      <div className="mx-auto max-w-xl rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="mb-6 border-b border-slate-100 pb-4">
          <h1 className="text-xl font-bold">تهيئة نسخة «بيان» لأول تشغيل</h1>
          <p className="mt-1 text-sm text-slate-500">
            الخطوة {step} من 5 — تهيئة المؤسسة والنموذج وقاعدة البيانات
          </p>
        </div>

        {error && (
          <div className="mb-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
            {error}
          </div>
        )}
        {info && (
          <div className="mb-4 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-700">
            {info}
          </div>
        )}

        {step === 1 && (
          <form onSubmit={handleCreateOwner} className="space-y-4">
            <h2 className="text-base font-semibold">1. إنشاء حساب المالك (مسؤول IT)</h2>
            {status?.requires_setup_token && (
              <div>
                <label className="block text-xs font-medium text-slate-600">
                  رمز التهيئة (SETUP_TOKEN)
                </label>
                <input
                  type="password"
                  required
                  value={setupToken}
                  onChange={(e) => setSetupToken(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
            )}
            <div>
              <label className="block text-xs font-medium text-slate-600">الاسم الكامل</label>
              <input
                type="text"
                required
                minLength={2}
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="مثال: م. أحمد المتوكل"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600">البريد الإلكتروني</label>
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="it-admin@university.edu"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600">
                كلمة المرور (8 أحرف على الأقل)
              </label>
              <input
                type="password"
                required
                minLength={8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <button
              type="submit"
              disabled={busy}
              className="w-full rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {busy ? "جارٍ الإنشاء…" : "إنشاء حساب المالك والمتابعة"}
            </button>
          </form>
        )}

        {step === 2 && (
          <form onSubmit={handleSaveInstitution} className="space-y-4">
            <h2 className="text-base font-semibold">2. هوية المؤسسة</h2>
            <div>
              <label className="block text-xs font-medium text-slate-600">اسم المؤسسة</label>
              <input
                type="text"
                required
                minLength={2}
                value={instName}
                onChange={(e) => setInstName(e.target.value)}
                placeholder="مثال: جامعة العلوم والتكنولوجيا"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600">نوع المؤسسة</label>
              <select
                value={instType}
                onChange={(e) =>
                  setInstType(
                    e.target.value as "university" | "college" | "institute" | "organization"
                  )
                }
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              >
                <option value="university">جامعة</option>
                <option value="college">كلية</option>
                <option value="institute">معهد</option>
                <option value="organization">مؤسسة</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600">
                رابط الشعار (اختياري)
              </label>
              <input
                type="url"
                value={instLogo}
                onChange={(e) => setInstLogo(e.target.value)}
                placeholder="https://example.edu/logo.png"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600">
                نبذة عن المؤسسة (لتوليد مسودة توجيهات الوكلاء)
              </label>
              <textarea
                rows={3}
                value={instDesc}
                onChange={(e) => setInstDesc(e.target.value)}
                placeholder="الكليات، البرامج، طبيعة البيانات واللوائح..."
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <button
              type="submit"
              disabled={busy}
              className="w-full rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {busy ? "جارٍ الحفظ…" : "حفظ هوية المؤسسة والمتابعة"}
            </button>
          </form>
        )}

        {step === 3 && (
          <form onSubmit={handleSaveAI} className="space-y-4">
            <h2 className="text-base font-semibold">3. إعداد نموذج الذكاء الاصطناعي</h2>
            <p className="text-xs text-slate-500">
              اختر نموذجاً محلياً (Ollama) أو مزوّداً سحابياً عبر API (OpenRouter / OpenAI / Gemini).
            </p>
            <div>
              <label className="block text-xs font-medium text-slate-600">مزوّد النموذج</label>
              <select
                value={aiMode}
                onChange={(e) => handleAiModeChange(e.target.value as AiMode)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              >
                <option value="openrouter">OpenRouter (API)</option>
                <option value="openai">OpenAI (API)</option>
                <option value="gemini">Google Gemini (API)</option>
                <option value="ollama">Ollama (محلي داخل الشبكة)</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600">اسم النموذج</label>
              <input
                type="text"
                dir="ltr"
                required
                value={aiModel}
                onChange={(e) => setAiModel(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            {aiMode === "ollama" ? (
              <div>
                <label className="block text-xs font-medium text-slate-600">رابط خادم Ollama</label>
                <input
                  type="url"
                  dir="ltr"
                  required
                  value={ollamaUrl}
                  onChange={(e) => setOllamaUrl(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
            ) : (
              <>
                <div>
                  <label className="block text-xs font-medium text-slate-600">مفتاح API</label>
                  <input
                    type="password"
                    dir="ltr"
                    value={aiApiKey}
                    onChange={(e) => setAiApiKey(e.target.value)}
                    placeholder="sk-..."
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                {(aiMode === "openrouter" || aiMode === "openai") && (
                  <div>
                    <label className="block text-xs font-medium text-slate-600">
                      رابط Base URL (اتركه فارغاً لـ OpenAI الرسمي)
                    </label>
                    <input
                      type="url"
                      dir="ltr"
                      value={aiBaseUrl}
                      onChange={(e) => setAiBaseUrl(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                    />
                  </div>
                )}
              </>
            )}
            <div className="flex gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={handleTestAI}
                className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                اختبار النموذج
              </button>
              <button
                type="submit"
                disabled={busy}
                className="flex-1 rounded-lg bg-slate-900 px-3 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
              >
                حفظ والمتابعة
              </button>
            </div>
            <button
              type="button"
              onClick={() => {
                setError("");
                setInfo("");
                setStep(4);
              }}
              className="w-full text-center text-xs text-slate-500 underline hover:text-slate-700"
            >
              تخطي هذه الخطوة وإعداد النموذج لاحقاً من /settings
            </button>
          </form>
        )}

        {step === 4 && (
          <form onSubmit={handleSaveDb} className="space-y-4">
            <h2 className="text-base font-semibold">
              4. ربط قاعدة البيانات (PostgreSQL — سحابية مثل Neon أو محلية)
            </h2>
            <p className="text-xs text-slate-500">
              اربط أي قاعدة PostgreSQL للقراءة فقط دون تقييد بنظام معين؛ يتحقق النظام من الاتصال
              ويكتشف الجداول والعروض تلقائياً، وتُشفّر كلمة المرور بـ AEAD (AES-256-GCM).
            </p>
            <div className="flex gap-2 text-xs">
              <button
                type="button"
                onClick={() => setDbMode("dsn")}
                className={`flex-1 rounded-lg border px-3 py-1.5 font-medium ${
                  dbMode === "dsn"
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-300 text-slate-700"
                }`}
              >
                لصق رابط الاتصال (DSN / Neon)
              </button>
              <button
                type="button"
                onClick={() => setDbMode("fields")}
                className={`flex-1 rounded-lg border px-3 py-1.5 font-medium ${
                  dbMode === "fields"
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-300 text-slate-700"
                }`}
              >
                إدخال الحقول يدوياً
              </button>
            </div>

            {dbMode === "dsn" ? (
              <div>
                <label className="block text-xs font-medium text-slate-600">
                  رابط الاتصال (PostgreSQL / Neon Connection String)
                </label>
                <input
                  type="password"
                  dir="ltr"
                  required
                  value={dbDsn}
                  onChange={(e) => setDbDsn(e.target.value)}
                  placeholder="postgresql://user:password@host:5432/dbname?sslmode=require"
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
            ) : (
              <>
                <div className="grid grid-cols-3 gap-3">
                  <div className="col-span-2">
                    <label className="block text-xs font-medium text-slate-600">المضيف (Host)</label>
                    <input
                      type="text"
                      dir="ltr"
                      required
                      value={dbHost}
                      onChange={(e) => setDbHost(e.target.value)}
                      placeholder="ep-xxx.aws.neon.tech أو localhost"
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-600">المنفذ</label>
                    <input
                      type="number"
                      required
                      value={dbPort}
                      onChange={(e) => setDbPort(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                    />
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-medium text-slate-600">اسم القاعدة</label>
                    <input
                      type="text"
                      dir="ltr"
                      required
                      value={dbName}
                      onChange={(e) => setDbName(e.target.value)}
                      placeholder="neondb"
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-600">
                      مستخدم القراءة فقط
                    </label>
                    <input
                      type="text"
                      dir="ltr"
                      required
                      value={dbUser}
                      onChange={(e) => setDbUser(e.target.value)}
                      placeholder="bayan_reader"
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                    />
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-medium text-slate-600">كلمة المرور</label>
                    <input
                      type="password"
                      dir="ltr"
                      value={dbPassword}
                      onChange={(e) => setDbPassword(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-600">وضع SSL</label>
                    <select
                      value={dbSsl}
                      onChange={(e) =>
                        setDbSsl(e.target.value as "prefer" | "require" | "disable")
                      }
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                    >
                      <option value="require">require (سحابي / Neon)</option>
                      <option value="prefer">prefer</option>
                      <option value="disable">disable (محلي)</option>
                    </select>
                  </div>
                </div>
              </>
            )}

            {(discoveredViews.length > 0 || discoveredTables.length > 0) && (
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
                <div className="font-semibold">
                  العناصر المكتشفة ({discoveredViews.length} عرض، {discoveredTables.length} جدول):
                </div>
                <div className="mt-1 break-words text-slate-600" dir="ltr">
                  {[...discoveredViews, ...discoveredTables].slice(0, 12).join(", ")}
                </div>
              </div>
            )}

            <div className="flex gap-2">
              <button
                type="button"
                disabled={busy || (dbMode === "dsn" ? !dbDsn.trim() : !dbHost || !dbName || !dbUser)}
                onClick={handleTestDb}
                className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                اختبار الاتصال واكتشاف الجداول
              </button>
              <button
                type="submit"
                disabled={busy}
                className="flex-1 rounded-lg bg-slate-900 px-3 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
              >
                حفظ مشفّر والمتابعة
              </button>
            </div>
            <button
              type="button"
              onClick={() => {
                setError("");
                setInfo("");
                setStep(5);
              }}
              className="w-full text-center text-xs text-slate-500 underline hover:text-slate-700"
            >
              تخطي هذه الخطوة وإعدادها لاحقاً من /settings
            </button>
          </form>
        )}

        {step === 5 && (
          <div className="space-y-4">
            <h2 className="text-base font-semibold">5. الجاهزية والانطلاق</h2>
            <p className="text-sm text-slate-600">
              تم تجهيز حساب المالك وبيانات المؤسسة ({instName || "مؤسستك"}). يمكنك تعديل النموذج
              وقاعدة البيانات ورفع اللوائح وإضافة الأعضاء في أي وقت من قائمة الإعدادات.
            </p>
            {draftInstructions && (
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700 whitespace-pre-line">
                <div className="mb-1 font-semibold">مسودة توجيهات الوكلاء المولّدة:</div>
                {draftInstructions}
              </div>
            )}
            <button
              type="button"
              disabled={busy}
              onClick={handleComplete}
              className="w-full rounded-lg bg-emerald-700 px-4 py-2.5 text-sm font-medium text-white hover:bg-emerald-800 disabled:opacity-50"
            >
              {busy ? "جارٍ الإغلاق والدخول…" : "إتمام التهيئة والدخول إلى المحادثة"}
            </button>
          </div>
        )}
      </div>
    </main>
  );
}
