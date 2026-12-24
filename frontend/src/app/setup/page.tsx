"use client";

/** معالج التهيئة الأولية للنسخة المؤسسية الواحدة (مسار /setup).
 * واجهة عملية ومبسطة تخدم التدفق الكامل من إنشاء حساب مسؤول IT حتى الدخول لـ /chat.
 */

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  bootstrapOwner,
  completeSetup,
  fetchSetupStatus,
  saveInstitution,
  saveSetupDatabase,
  SetupStatus,
  testSetupDatabase,
} from "@/lib/setup-api";

type Step = 1 | 2 | 3 | 4;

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

  // الخطوة 3: قاعدة البيانات (قراءة فقط — اختيارية أثناء التهيئة)
  const [dbHost, setDbHost] = useState("");
  const [dbPort, setDbPort] = useState("5432");
  const [dbName, setDbName] = useState("");
  const [dbUser, setDbUser] = useState("");
  const [dbPassword, setDbPassword] = useState("");
  const [dbSsl, setDbSsl] = useState<"prefer" | "require" | "disable">("prefer");
  const [discoveredViews, setDiscoveredViews] = useState<string[]>([]);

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

  const handleTestDb = async () => {
    setError("");
    setInfo("");
    setBusy(true);
    try {
      const res = await testSetupDatabase({
        host: dbHost.trim(),
        port: Number(dbPort) || 5432,
        database: dbName.trim(),
        username: dbUser.trim(),
        password: dbPassword,
        sslmode: dbSsl,
      });
      if (res.ok) {
        setDiscoveredViews(res.discovered_views);
        setInfo(
          `${res.message} (${res.discovered_views.length} عرض، ${res.discovered_tables.length} جدول)`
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
      await saveSetupDatabase({
        host: dbHost.trim(),
        port: Number(dbPort) || 5432,
        database: dbName.trim(),
        username: dbUser.trim(),
        password: dbPassword,
        sslmode: dbSsl,
        allowed_views: discoveredViews,
      });
      setStep(4);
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
            الخطوة {step} من 4 — إعداد المؤسسة وحساب مسؤول تقنية المعلومات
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
                placeholder="الكليات، البرامج الأكاديمية، طبيعة الاستعلامات واللوائح..."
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
          <form onSubmit={handleSaveDb} className="space-y-4">
            <h2 className="text-base font-semibold">
              3. ربط قاعدة البيانات (PostgreSQL / Odoo — قراءة فقط)
            </h2>
            <p className="text-xs text-slate-500">
              تُحفظ كلمة المرور مشفّرة بـ AEAD (AES-256-GCM). يمكنك تخطي هذه الخطوة وإكمالها لاحقاً من
              الإعدادات.
            </p>
            <div className="grid grid-cols-3 gap-3">
              <div className="col-span-2">
                <label className="block text-xs font-medium text-slate-600">المضيف (Host)</label>
                <input
                  type="text"
                  required
                  value={dbHost}
                  onChange={(e) => setDbHost(e.target.value)}
                  placeholder="db.university.edu"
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
                  required
                  value={dbName}
                  onChange={(e) => setDbName(e.target.value)}
                  placeholder="university"
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600">مستخدم القراءة فقط</label>
                <input
                  type="text"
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
                  <option value="prefer">prefer</option>
                  <option value="require">require</option>
                  <option value="disable">disable</option>
                </select>
              </div>
            </div>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={busy || !dbHost || !dbName || !dbUser}
                onClick={handleTestDb}
                className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                اختبار الاتصال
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
              onClick={() => setStep(4)}
              className="w-full text-center text-xs text-slate-500 underline hover:text-slate-700"
            >
              تخطي هذه الخطوة وإعدادها لاحقاً من /settings
            </button>
          </form>
        )}

        {step === 4 && (
          <div className="space-y-4">
            <h2 className="text-base font-semibold">4. الجاهزية والانطلاق</h2>
            <p className="text-sm text-slate-600">
              تم تجهيز حساب المالك وبيانات المؤسسة ({instName || "مؤسستك"}). يمكنك ضبط مزود الذكاء
              ورفع اللوائح وإضافة الأعضاء في أي وقت من قائمة الإعدادات.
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
