"use client";

/**
 * معالج التهيئة الأولية (First-Run Setup Wizard) — مسار مسؤول تقنية المعلومات.
 *
 * الخطوات:
 * 1) إنشاء حساب مسؤول تقنية المعلومات (IT Admin)
 * 2) بيانات وهوية المؤسسة
 * 3) إعداد مزود الذكاء الاصطناعي (Ollama / OpenRouter / OpenAI / Gemini — قابل للتخطي)
 * 4) ربط قاعدة البيانات المؤسسية (PostgreSQL / Neon — قابل للتخطي)
 * 5) الجاهزية والانتقال المباشر إلى لوحة التحكم (/admin)
 */

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  ArrowLeft,
  Building2,
  Check,
  CheckCircle2,
  Cpu,
  Database,
  KeyRound,
  LayoutDashboard,
  MessageSquare,
  ShieldCheck,
  Sparkles,
  UserCheck,
} from "lucide-react";

import {
  bootstrapOwner,
  completeSetup,
  fetchSetupStatus,
  saveInstitution,
  saveSetupAI,
  saveSetupDatabase,
  testSetupAI,
  testSetupDatabase,
  type SetupDatabaseTestResult,
  type SetupStatus,
} from "@/lib/setup-api";

type Step = 1 | 2 | 3 | 4 | 5;
type AIProviderOption = "ollama" | "openrouter" | "openai" | "gemini";

const AI_PRESETS: Record<
  AIProviderOption,
  {
    title: string;
    subtitle: string;
    backendProvider: "ollama" | "openai" | "gemini";
    defaultModel: string;
    defaultEmbeddingModel: string;
    defaultEmbeddingDimensions: number;
    defaultBaseUrl?: string;
    needsKey: boolean;
  }
> = {
  ollama: {
    title: "Ollama محلي",
    subtitle: "خصوصية كاملة داخل خادم المؤسسة",
    backendProvider: "ollama",
    defaultModel: "qwen2.5:14b",
    defaultEmbeddingModel: "bge-m3",
    defaultEmbeddingDimensions: 1024,
    defaultBaseUrl: "http://localhost:11434",
    needsKey: false,
  },
  openrouter: {
    title: "OpenRouter",
    subtitle: "وصول موحد لنماذج GPT / Claude / Gemini",
    backendProvider: "openai",
    defaultModel: "openai/gpt-4o-mini",
    defaultEmbeddingModel: "openai/text-embedding-3-small",
    defaultEmbeddingDimensions: 1536,
    defaultBaseUrl: "https://openrouter.ai/api/v1",
    needsKey: true,
  },
  openai: {
    title: "OpenAI",
    subtitle: "نماذج GPT المباشرة",
    backendProvider: "openai",
    defaultModel: "gpt-4o-mini",
    defaultEmbeddingModel: "text-embedding-3-small",
    defaultEmbeddingDimensions: 1536,
    defaultBaseUrl: "https://api.openai.com/v1",
    needsKey: true,
  },
  gemini: {
    title: "Google Gemini",
    subtitle: "نماذج Gemini السريعة والدقيقة",
    backendProvider: "gemini",
    defaultModel: "gemini-2.5-flash",
    defaultEmbeddingModel: "gemini-embedding-001",
    defaultEmbeddingDimensions: 1024,
    needsKey: true,
  },
};

const STEPS: Array<{ n: Step; title: string; subtitle: string; icon: typeof UserCheck }> = [
  { n: 1, title: "مسؤول تقنية المعلومات", subtitle: "إنشاء الحساب الإداري الأول", icon: UserCheck },
  { n: 2, title: "هوية المؤسسة", subtitle: "الاسم والنوع والوصف المختصر", icon: Building2 },
  { n: 3, title: "الذكاء الاصطناعي", subtitle: "اختيار المزود والنموذج (اختياري)", icon: Cpu },
  { n: 4, title: "قاعدة البيانات", subtitle: "ربط PostgreSQL / Neon (اختياري)", icon: Database },
  { n: 5, title: "الجاهزية", subtitle: "الدخول إلى لوحة التحكم", icon: CheckCircle2 },
];

export default function SetupWizardPage() {
  const router = useRouter();
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState<SetupStatus | null>(null);
  const [step, setStep] = useState<Step>(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");

  // Step 1
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [setupToken, setSetupToken] = useState("");

  // Step 2
  const [instName, setInstName] = useState("");
  const [instType, setInstType] = useState<
    "university" | "college" | "institute" | "organization"
  >("university");
  const [instLogo, setInstLogo] = useState("");
  const [instDesc, setInstDesc] = useState("");

  // Step 3
  const [aiOption, setAiOption] = useState<AIProviderOption>("openrouter");
  const [aiModel, setAiModel] = useState(AI_PRESETS.openrouter.defaultModel);
  const [aiApiKey, setAiApiKey] = useState("");
  const [aiBaseUrl, setAiBaseUrl] = useState(AI_PRESETS.openrouter.defaultBaseUrl ?? "");
  const [aiTestMsg, setAiTestMsg] = useState<string>("");

  // Step 4
  const [dbMode, setDbMode] = useState<"dsn" | "fields">("dsn");
  const [dbDsn, setDbDsn] = useState("");
  const [dbHost, setDbHost] = useState("");
  const [dbPort, setDbPort] = useState("5432");
  const [dbName, setDbName] = useState("");
  const [dbUser, setDbUser] = useState("");
  const [dbPassword, setDbPassword] = useState("");
  const [dbSsl, setDbSsl] = useState<"disable" | "allow" | "prefer" | "require">("require");
  const [dbTest, setDbTest] = useState<SetupDatabaseTestResult | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetchSetupStatus().then((st) => {
      if (cancelled) return;
      if (!st) {
        setError("تعذر الاتصال بالخادم — تأكد من تشغيل خدمة بيان.");
        setLoading(false);
        return;
      }
      if (st.setup_completed) {
        router.replace("/login");
        return;
      }
      setStatus(st);
      if (st.institution_name) setInstName(st.institution_name);
      if (st.institution_type) setInstType(st.institution_type);
      if (st.institution_logo_url) setInstLogo(st.institution_logo_url);
      if (st.institution_description) setInstDesc(st.institution_description);
      if (st.initialized) {
        if (!st.institution_name) setStep(2);
        else if (!st.ai_configured) setStep(3);
        else setStep(4);
      } else {
        setStep(1);
      }
      setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [router]);

  const handleSelectAiOption = (opt: AIProviderOption) => {
    setAiOption(opt);
    setAiModel(AI_PRESETS[opt].defaultModel);
    setAiBaseUrl(AI_PRESETS[opt].defaultBaseUrl ?? "");
    setAiTestMsg("");
    setError("");
  };

  const handleStep1 = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const res = await bootstrapOwner({
        display_name: displayName.trim(),
        email: email.trim(),
        password,
        setup_token: setupToken.trim() || undefined,
      });
      setStatus(res.setup);
      setStep(2);
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر إنشاء حساب مسؤول تقنية المعلومات.");
    } finally {
      setBusy(false);
    }
  };

  const handleStep2 = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const res = await saveInstitution({
        institution_name: instName.trim(),
        institution_type: instType,
        institution_logo_url: instLogo.trim(),
        institution_description: instDesc.trim(),
      });
      setStatus(res.status);
      setInfo("تم حفظ هوية المؤسسة وتوليد التعليمات التأسيسية للوكلاء بنجاح.");
      setStep(3);
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر حفظ بيانات المؤسسة.");
    } finally {
      setBusy(false);
    }
  };

  const buildAiPayload = () => {
    const preset = AI_PRESETS[aiOption];
    return {
      llm_provider: preset.backendProvider,
      llm_model: aiModel.trim() || preset.defaultModel,
      embedding_model: preset.defaultEmbeddingModel,
      embedding_dimensions: preset.defaultEmbeddingDimensions,
      api_key: preset.needsKey ? aiApiKey.trim() || undefined : undefined,
      openai_base_url:
        preset.backendProvider === "openai"
          ? aiBaseUrl.trim() || preset.defaultBaseUrl
          : undefined,
      ollama_base_url:
        preset.backendProvider === "ollama"
          ? aiBaseUrl.trim() || preset.defaultBaseUrl
          : undefined,
    };
  };

  const handleSaveAI = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setInfo("");
    setBusy(true);
    try {
      const res = await saveSetupAI(buildAiPayload());
      setStatus(res.setup);
      setInfo("تم حفظ وتشفير إعدادات مزود الذكاء الاصطناعي بنجاح.");
      setStep(4);
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر حفظ إعدادات الذكاء الاصطناعي.");
    } finally {
      setBusy(false);
    }
  };

  const handleTestAI = async () => {
    setError("");
    setAiTestMsg("");
    setBusy(true);
    try {
      const saved = await saveSetupAI(buildAiPayload());
      setStatus(saved.setup);
      const testRes = await testSetupAI();
      if (testRes.ok) {
        setAiTestMsg("تم الاتصال بمزود الذكاء الاصطناعي بنجاح.");
      } else {
        const failed = (testRes.checks ?? [])
          .filter((c) => !c.ok)
          .map((c) => c.detail)
          .join(" — ");
        setError(failed || testRes.detail || "فشل اختبار الاتصال بمزود الذكاء الاصطناعي.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر اختبار الاتصال بمزود الذكاء الاصطناعي.");
    } finally {
      setBusy(false);
    }
  };

  const buildDbPayload = () => {
    if (dbMode === "dsn") {
      return { dsn: dbDsn.trim(), sslmode: dbSsl };
    }
    return {
      host: dbHost.trim(),
      port: Number(dbPort) || 5432,
      database: dbName.trim(),
      username: dbUser.trim(),
      password: dbPassword,
      sslmode: dbSsl,
    };
  };

  const handleTestDb = async () => {
    setError("");
    setDbTest(null);
    setBusy(true);
    try {
      const res = await testSetupDatabase(buildDbPayload());
      setDbTest(res);
      if (!res.ok) setError(res.message);
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر اختبار الاتصال بقاعدة البيانات.");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveDb = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      await saveSetupDatabase(buildDbPayload());
      const st = await completeSetup();
      setStatus(st);
      setStep(5);
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر حفظ إعدادات قاعدة البيانات.");
    } finally {
      setBusy(false);
    }
  };

  const handleSkipDb = async () => {
    setError("");
    setBusy(true);
    try {
      const st = await completeSetup();
      setStatus(st);
      setStep(5);
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر إتمام التهيئة.");
    } finally {
      setBusy(false);
    }
  };

  if (loading) {
    return (
      <main
        dir="rtl"
        className="flex min-h-screen items-center justify-center bg-[#F8FAFC] text-slate-600"
      >
        جارٍ التحقق من حالة تهيئة النظام…
      </main>
    );
  }

  return (
    <main dir="rtl" className="grid min-h-screen grid-cols-1 bg-[#F8FAFC] lg:grid-cols-12">
      {/* الشريط الجانبي للخطوات */}
      <aside className="flex flex-col justify-between bg-[#0A2342] p-8 text-white lg:col-span-4 lg:p-10">
        <div>
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-white/10 ring-1 ring-white/20">
              <Sparkles className="h-5 w-5 text-[#46D4DF]" />
            </div>
            <div>
              <h1 className="text-xl font-bold">تهيئة منصة بيان</h1>
              <p className="text-xs text-slate-300">مسار مسؤول تقنية المعلومات</p>
            </div>
          </div>

          <nav className="mt-10 space-y-2" aria-label="خطوات التهيئة">
            {STEPS.map((item) => {
              const Icon = item.icon;
              const done = step > item.n;
              const active = step === item.n;
              return (
                <div
                  key={item.n}
                  className={`flex items-center gap-3.5 rounded-xl px-4 py-3 transition ${
                    active
                      ? "bg-white/15 text-white ring-1 ring-white/25"
                      : done
                      ? "bg-emerald-500/10 text-emerald-100"
                      : "text-slate-400"
                  }`}
                >
                  <div
                    className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-xs font-bold ${
                      done
                        ? "bg-emerald-500 text-white"
                        : active
                        ? "bg-[#00A6B2] text-white"
                        : "bg-white/10 text-slate-300"
                    }`}
                  >
                    {done ? <Check className="h-4 w-4" /> : <Icon className="h-4 w-4" />}
                  </div>
                  <div className="min-w-0">
                    <div className="text-sm font-semibold">{item.title}</div>
                    <div className="truncate text-xs opacity-75">{item.subtitle}</div>
                  </div>
                </div>
              );
            })}
          </nav>
        </div>

        <div className="mt-8 rounded-xl bg-white/5 p-4 text-xs leading-relaxed text-slate-300 ring-1 ring-white/10">
          <div className="flex items-center gap-2 font-semibold text-white">
            <ShieldCheck className="h-4 w-4 text-[#46D4DF]" />
            حماية مؤسسية مشفّرة
          </div>
          <p className="mt-1.5">
            تُشفَّر كلمات مرور قواعد البيانات ومفاتيح الذكاء الاصطناعي بخوارزمية AES-256-GCM، ويمكنك تعديل أي إعداد لاحقاً من لوحة التحكم.
          </p>
        </div>
      </aside>

      {/* منطقة الخطوة النشطة */}
      <section className="flex items-center justify-center px-4 py-10 sm:px-8 lg:col-span-8">
        <div className="w-full max-w-2xl rounded-2xl border border-slate-200/90 bg-white p-6 shadow-sm sm:p-8">
          {error && (
            <div
              role="alert"
              className="mb-5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-800"
            >
              {error}
            </div>
          )}
          {info && (
            <div className="mb-5 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-800">
              {info}
            </div>
          )}

          {/* الخطوة 1: مسؤول تقنية المعلومات */}
          {step === 1 && (
            <form onSubmit={handleStep1} className="space-y-5">
              <div>
                <span className="text-xs font-semibold text-[#007681]">الخطوة 1 من 5</span>
                <h2 className="mt-1 text-2xl font-bold text-[#0A2342]">
                  إنشاء حساب مسؤول تقنية المعلومات
                </h2>
                <p className="mt-1 text-sm text-slate-500">
                  هذا الحساب يملك الصلاحيات الكاملة لتهيئة النظام وإنشاء حسابات المستخدمين وتحديد صلاحياتهم.
                </p>
              </div>

              <div className="space-y-4">
                <div>
                  <label className="block text-xs font-semibold text-slate-700">الاسم الكامل</label>
                  <input
                    type="text"
                    required
                    value={displayName}
                    onChange={(e) => setDisplayName(e.target.value)}
                    placeholder="مثال: م. أحمد علي المتوكل"
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 text-sm text-[#0F172A] focus:border-[#007681] focus:bg-white focus:outline-none focus:ring-4 focus:ring-[#007681]/10"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">البريد الإلكتروني</label>
                  <input
                    type="email"
                    required
                    dir="ltr"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="it-admin@university.edu"
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 text-sm text-[#0F172A] focus:border-[#007681] focus:bg-white focus:outline-none focus:ring-4 focus:ring-[#007681]/10"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">
                    كلمة المرور (8 أحرف فأكثر، تتضمن حرفاً ورقماً)
                  </label>
                  <input
                    type="password"
                    required
                    minLength={8}
                    dir="ltr"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="••••••••"
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 text-sm text-[#0F172A] focus:border-[#007681] focus:bg-white focus:outline-none focus:ring-4 focus:ring-[#007681]/10"
                  />
                </div>
                {status?.requires_setup_token && (
                  <div>
                    <label className="flex items-center gap-1.5 text-xs font-semibold text-slate-700">
                      <KeyRound className="h-3.5 w-3.5 text-amber-600" />
                      رمز التهيئة الأولي (BAYAN_SETUP_TOKEN)
                    </label>
                    <input
                      type="password"
                      required
                      dir="ltr"
                      value={setupToken}
                      onChange={(e) => setSetupToken(e.target.value)}
                      className="mt-1.5 w-full rounded-xl border border-amber-300 bg-amber-50/50 px-3.5 py-2.5 text-sm text-[#0F172A] focus:border-[#007681] focus:outline-none"
                    />
                  </div>
                )}
              </div>

              <button
                type="submit"
                disabled={busy}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#007681] px-4 py-3 text-sm font-bold text-white shadow-sm transition hover:bg-[#00636D] disabled:opacity-60"
              >
                {busy ? "جارٍ إنشاء الحساب..." : "إنشاء الحساب والمتابعة"}
                <ArrowLeft className="h-4 w-4" />
              </button>
            </form>
          )}

          {/* الخطوة 2: هوية المؤسسة */}
          {step === 2 && (
            <form onSubmit={handleStep2} className="space-y-5">
              <div>
                <span className="text-xs font-semibold text-[#007681]">الخطوة 2 من 5</span>
                <h2 className="mt-1 text-2xl font-bold text-[#0A2342]">بيانات وهوية المؤسسة</h2>
                <p className="mt-1 text-sm text-slate-500">
                  يستخدم بيان هذه المعلومات تلقائياً لتخصيص واجهة الدخول وتوجيه الوكلاء الذكيين والتقارير الرسمية.
                </p>
              </div>

              <div className="space-y-4">
                <div>
                  <label className="block text-xs font-semibold text-slate-700">اسم المؤسسة</label>
                  <input
                    type="text"
                    required
                    value={instName}
                    onChange={(e) => setInstName(e.target.value)}
                    placeholder="مثال: جامعة العلوم والتكنولوجيا"
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 text-sm text-[#0F172A] focus:border-[#007681] focus:bg-white focus:outline-none focus:ring-4 focus:ring-[#007681]/10"
                  />
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-700">نوع المؤسسة</label>
                  <div className="mt-1.5 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                    {[
                      { id: "university", label: "جامعة" },
                      { id: "college", label: "كلية" },
                      { id: "institute", label: "معهد" },
                      { id: "organization", label: "مؤسسة / شركة" },
                    ].map((t) => (
                      <button
                        key={t.id}
                        type="button"
                        onClick={() =>
                          setInstType(t.id as "university" | "college" | "institute" | "organization")
                        }
                        className={`rounded-xl border px-3 py-2.5 text-xs font-semibold transition ${
                          instType === t.id
                            ? "border-[#007681] bg-[#EFFBFC] text-[#007681] ring-2 ring-[#007681]/15"
                            : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                        }`}
                      >
                        {t.label}
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-700">
                    وصف مختصر (اختياري)
                  </label>
                  <textarea
                    rows={3}
                    value={instDesc}
                    onChange={(e) => setInstDesc(e.target.value)}
                    placeholder="نبذة مختصرة عن الكليات أو الأقسام لتعزيز دقة إجابات الوكلاء..."
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 text-sm text-[#0F172A] focus:border-[#007681] focus:bg-white focus:outline-none focus:ring-4 focus:ring-[#007681]/10"
                  />
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-700">
                    رابط شعار المؤسسة (اختياري)
                  </label>
                  <input
                    type="url"
                    dir="ltr"
                    value={instLogo}
                    onChange={(e) => setInstLogo(e.target.value)}
                    placeholder="https://example.edu/logo.png"
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 text-sm text-[#0F172A] focus:border-[#007681] focus:bg-white focus:outline-none"
                  />
                </div>
              </div>

              <button
                type="submit"
                disabled={busy}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#007681] px-4 py-3 text-sm font-bold text-white shadow-sm transition hover:bg-[#00636D] disabled:opacity-60"
              >
                {busy ? "جارٍ الحفظ..." : "حفظ الهوية والمتابعة"}
                <ArrowLeft className="h-4 w-4" />
              </button>
            </form>
          )}

          {/* الخطوة 3: مزود الذكاء الاصطناعي */}
          {step === 3 && (
            <form onSubmit={handleSaveAI} className="space-y-5">
              <div>
                <span className="text-xs font-semibold text-[#007681]">الخطوة 3 من 5</span>
                <h2 className="mt-1 text-2xl font-bold text-[#0A2342]">
                  إعداد مزود الذكاء الاصطناعي
                </h2>
                <p className="mt-1 text-sm text-slate-500">
                  اختر المزود المعتمد لوكلاء بيان؛ تُضبط إعدادات التضمين تلقائياً ويمكنك التخطي وضبطها لاحقاً من لوحة التحكم.
                </p>
              </div>

              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                {(Object.keys(AI_PRESETS) as AIProviderOption[]).map((key) => {
                  const preset = AI_PRESETS[key];
                  const selected = aiOption === key;
                  return (
                    <button
                      key={key}
                      type="button"
                      onClick={() => handleSelectAiOption(key)}
                      className={`rounded-xl border p-3.5 text-right transition ${
                        selected
                          ? "border-[#007681] bg-[#EFFBFC] ring-2 ring-[#007681]/15"
                          : "border-slate-200 bg-white hover:bg-slate-50"
                      }`}
                    >
                      <div className="text-sm font-bold text-[#0A2342]">{preset.title}</div>
                      <div className="mt-0.5 text-xs text-slate-500">{preset.subtitle}</div>
                    </button>
                  );
                })}
              </div>

              <div className="space-y-3.5">
                <div>
                  <label className="block text-xs font-semibold text-slate-700">اسم النموذج</label>
                  <input
                    type="text"
                    required
                    dir="ltr"
                    value={aiModel}
                    onChange={(e) => setAiModel(e.target.value)}
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 text-sm text-[#0F172A] focus:border-[#007681] focus:bg-white focus:outline-none"
                  />
                </div>

                {AI_PRESETS[aiOption].needsKey && (
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">
                      مفتاح API (يُشفَّر قبل التخزين)
                    </label>
                    <input
                      type="password"
                      required
                      dir="ltr"
                      value={aiApiKey}
                      onChange={(e) => setAiApiKey(e.target.value)}
                      placeholder="sk-..."
                      className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 text-sm text-[#0F172A] focus:border-[#007681] focus:bg-white focus:outline-none"
                    />
                  </div>
                )}

                {aiOption !== "gemini" && (
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">
                      رابط الخادم (Base URL)
                    </label>
                    <input
                      type="url"
                      dir="ltr"
                      value={aiBaseUrl}
                      onChange={(e) => setAiBaseUrl(e.target.value)}
                      className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 text-sm text-[#0F172A] focus:border-[#007681] focus:bg-white focus:outline-none"
                    />
                  </div>
                )}
              </div>

              {aiTestMsg && (
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-800">
                  {aiTestMsg}
                </div>
              )}

              <div className="flex flex-wrap gap-2.5 pt-1">
                <button
                  type="button"
                  disabled={busy}
                  onClick={handleTestAI}
                  className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60"
                >
                  اختبار الاتصال
                </button>
                <button
                  type="submit"
                  disabled={busy}
                  className="flex-1 rounded-xl bg-[#007681] px-4 py-2.5 text-sm font-bold text-white hover:bg-[#00636D] disabled:opacity-60"
                >
                  {busy ? "جارٍ الحفظ..." : "حفظ والمتابعة"}
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setError("");
                    setInfo("");
                    setStep(4);
                  }}
                  className="rounded-xl px-4 py-2.5 text-sm font-medium text-slate-500 hover:bg-slate-100"
                >
                  تخطي الآن
                </button>
              </div>
            </form>
          )}

          {/* الخطوة 4: قاعدة البيانات */}
          {step === 4 && (
            <form onSubmit={handleSaveDb} className="space-y-5">
              <div>
                <span className="text-xs font-semibold text-[#007681]">الخطوة 4 من 5</span>
                <h2 className="mt-1 text-2xl font-bold text-[#0A2342]">
                  ربط قاعدة البيانات المؤسسية
                </h2>
                <p className="mt-1 text-sm text-slate-500">
                  اربط أي قاعدة PostgreSQL أو Neon (بصلاحية قراءة فقط)، وسيكتشف بيان الجداول والمشاهد تلقائياً.
                </p>
              </div>

              <div className="flex gap-2 rounded-xl bg-slate-100 p-1">
                <button
                  type="button"
                  onClick={() => setDbMode("dsn")}
                  className={`flex-1 rounded-lg py-2 text-xs font-semibold transition ${
                    dbMode === "dsn" ? "bg-white text-[#0A2342] shadow-sm" : "text-slate-600"
                  }`}
                >
                  رابط الاتصال المباشر (DSN)
                </button>
                <button
                  type="button"
                  onClick={() => setDbMode("fields")}
                  className={`flex-1 rounded-lg py-2 text-xs font-semibold transition ${
                    dbMode === "fields" ? "bg-white text-[#0A2342] shadow-sm" : "text-slate-600"
                  }`}
                >
                  إدخال الحقول يدوياً
                </button>
              </div>

              {dbMode === "dsn" ? (
                <div>
                  <label className="block text-xs font-semibold text-slate-700">
                    رابط PostgreSQL / Neon
                  </label>
                  <input
                    type="password"
                    required
                    dir="ltr"
                    value={dbDsn}
                    onChange={(e) => setDbDsn(e.target.value)}
                    placeholder="postgresql://readonly_user:pass@host/dbname?sslmode=require"
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 text-sm text-[#0F172A] focus:border-[#007681] focus:bg-white focus:outline-none"
                  />
                </div>
              ) : (
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">المضيف (Host)</label>
                    <input
                      type="text"
                      required
                      dir="ltr"
                      value={dbHost}
                      onChange={(e) => setDbHost(e.target.value)}
                      placeholder="db.university.edu"
                      className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-sm text-[#0F172A]"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">المنفذ (Port)</label>
                    <input
                      type="number"
                      required
                      dir="ltr"
                      value={dbPort}
                      onChange={(e) => setDbPort(e.target.value)}
                      className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-sm text-[#0F172A]"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">اسم القاعدة</label>
                    <input
                      type="text"
                      required
                      dir="ltr"
                      value={dbName}
                      onChange={(e) => setDbName(e.target.value)}
                      className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-sm text-[#0F172A]"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">المستخدم</label>
                    <input
                      type="text"
                      required
                      dir="ltr"
                      value={dbUser}
                      onChange={(e) => setDbUser(e.target.value)}
                      className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-sm text-[#0F172A]"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">كلمة المرور</label>
                    <input
                      type="password"
                      dir="ltr"
                      value={dbPassword}
                      onChange={(e) => setDbPassword(e.target.value)}
                      className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-sm text-[#0F172A]"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">تشفير SSL</label>
                    <select
                      value={dbSsl}
                      onChange={(e) =>
                        setDbSsl(e.target.value as "disable" | "allow" | "prefer" | "require")
                      }
                      className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-sm text-[#0F172A]"
                    >
                      <option value="require">require</option>
                      <option value="prefer">prefer</option>
                      <option value="disable">disable</option>
                    </select>
                  </div>
                </div>
              )}

              {dbTest && dbTest.ok && (
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900">
                  <div className="font-semibold">
                    تم الاتصال بقاعدة <span className="num">{dbTest.database}</span> بنجاح
                  </div>
                  <div className="mt-1 text-xs text-emerald-700">
                    تم اكتشاف {dbTest.discovered_views.length} مشهد و{dbTest.discovered_tables.length} جدول.
                  </div>
                </div>
              )}

              <div className="flex flex-wrap gap-2.5 pt-1">
                <button
                  type="button"
                  disabled={busy}
                  onClick={handleTestDb}
                  className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60"
                >
                  اختبار الاتصال
                </button>
                <button
                  type="submit"
                  disabled={busy}
                  className="flex-1 rounded-xl bg-[#007681] px-4 py-2.5 text-sm font-bold text-white hover:bg-[#00636D] disabled:opacity-60"
                >
                  {busy ? "جارٍ الحفظ..." : "حفظ وإنهاء التهيئة"}
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={handleSkipDb}
                  className="rounded-xl px-4 py-2.5 text-sm font-medium text-slate-500 hover:bg-slate-100"
                >
                  تخطي والانتقال للوحة التحكم
                </button>
              </div>
            </form>
          )}

          {/* الخطوة 5: الجاهزية */}
          {step === 5 && (
            <div className="space-y-6 text-center">
              <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-2xl bg-emerald-50 text-emerald-600 ring-1 ring-emerald-200">
                <CheckCircle2 className="h-9 w-9" />
              </div>
              <div>
                <h2 className="text-2xl font-bold text-[#0A2342]">
                  منصة بيان جاهزة للعمل في {status?.institution_name || "مؤسستك"}
                </h2>
                <p className="mt-2 text-sm text-slate-500">
                  يمكنك الآن الدخول إلى لوحة التحكم لإنشاء حسابات المستخدمين وتخصيص صلاحياتهم ورفع اللوائح المؤسسية.
                </p>
              </div>

              <div className="grid grid-cols-1 gap-3 text-right sm:grid-cols-3">
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
                  <div className="text-xs text-slate-500">المؤسسة</div>
                  <div className="mt-1 truncate text-sm font-bold text-[#0A2342]">
                    {status?.institution_name || "مُهيأة"}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
                  <div className="text-xs text-slate-500">الذكاء الاصطناعي</div>
                  <div
                    className={`mt-1 text-sm font-bold ${
                      status?.ai_configured ? "text-emerald-700" : "text-amber-700"
                    }`}
                  >
                    {status?.ai_configured ? "مربوط وجاهز" : "يحتاج إعداداً لاحقاً"}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
                  <div className="text-xs text-slate-500">قاعدة البيانات</div>
                  <div
                    className={`mt-1 text-sm font-bold ${
                      status?.db_configured ? "text-emerald-700" : "text-amber-700"
                    }`}
                  >
                    {status?.db_configured ? status.db_name || "مربوطة" : "غير مربوطة بعد"}
                  </div>
                </div>
              </div>

              <div className="flex flex-col gap-3 pt-2 sm:flex-row">
                <button
                  type="button"
                  onClick={() => router.replace("/admin")}
                  className="flex flex-1 items-center justify-center gap-2 rounded-xl bg-[#0A2342] px-5 py-3 text-sm font-bold text-white shadow-sm hover:bg-[#123255]"
                >
                  <LayoutDashboard className="h-4 w-4 text-[#46D4DF]" />
                  الدخول إلى لوحة التحكم
                </button>
                <button
                  type="button"
                  onClick={() => router.replace("/chat")}
                  className="flex flex-1 items-center justify-center gap-2 rounded-xl border border-[#007681] bg-[#EFFBFC] px-5 py-3 text-sm font-bold text-[#007681] hover:bg-[#CBF4F7]"
                >
                  <MessageSquare className="h-4 w-4" />
                  فتح المحادثة الذكية
                </button>
              </div>
            </div>
          )}
        </div>
      </section>
    </main>
  );
}
