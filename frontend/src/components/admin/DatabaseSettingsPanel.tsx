"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { CheckCircle2, Database, Plug, ShieldCheck, Sparkles } from "lucide-react";
import { onboardingApi } from "@/lib/onboarding-api";

import {
  fetchSetupStatus,
  saveSetupDatabase,
  testSetupDatabase,
  type SetupDatabaseTestResult,
  type SetupStatus,
} from "@/lib/setup-api";

export function DatabaseSettingsPanel() {
  const [status, setStatus] = useState<SetupStatus | null>(null);
  const [mode, setMode] = useState<"dsn" | "fields">("dsn");
  const [dsn, setDsn] = useState("");
  const [host, setHost] = useState("");
  const [port, setPort] = useState("5432");
  const [database, setDatabase] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [sslmode, setSslmode] = useState<"disable" | "allow" | "prefer" | "require">("require");
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [bootstrapping, setBootstrapping] = useState(false);

  const handleLaunchSmartOnboarding = async () => {
    setBootstrapping(true);
    setError("");
    try {
      await onboardingApi.bootstrapCurrent();
      router.push("/admin/onboarding");
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "تعذر تجهيز مسار التهيئة الذكية والفهرسة لقاعدة البيانات."
      );
    } finally {
      setBootstrapping(false);
    }
  };
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [testResult, setTestResult] = useState<SetupDatabaseTestResult | null>(null);

  useEffect(() => {
    fetchSetupStatus().then((st) => setStatus(st));
  }, []);

  const buildPayload = () =>
    mode === "dsn"
      ? { dsn: dsn.trim(), sslmode }
      : {
          host: host.trim(),
          port: Number(port) || 5432,
          database: database.trim(),
          username: username.trim(),
          password,
          sslmode,
        };

  const handleTest = async () => {
    setError("");
    setNotice("");
    setTestResult(null);
    setBusy(true);
    try {
      const res = await testSetupDatabase(buildPayload());
      setTestResult(res);
      if (!res.ok) setError(res.message);
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر اختبار الاتصال بقاعدة البيانات.");
    } finally {
      setBusy(false);
    }
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setNotice("");
    setBusy(true);
    try {
      await saveSetupDatabase(buildPayload());
      const fresh = await fetchSetupStatus();
      setStatus(fresh);
      setNotice("تم حفظ وتشفير اتصال قاعدة البيانات وتحديث مخطط الجداول بنجاح.");
      setDsn("");
      setPassword("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر حفظ إعدادات قاعدة البيانات.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-bold text-[#0A2342]">قاعدة البيانات المؤسسية</h2>
        <p className="mt-0.5 text-sm text-slate-500">
          ربط قاعدة PostgreSQL أو Neon بصلاحية القراءة فقط — تُشفَّر بيانات الاعتماد بخوارزمية AES-256-GCM.
        </p>
      </div>

      {/* بطاقة الحالة الحالية */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex items-center gap-3.5">
          <div
            className={`flex h-11 w-11 items-center justify-center rounded-xl ${
              status?.db_configured
                ? "bg-emerald-50 text-emerald-600"
                : "bg-amber-50 text-amber-600"
            }`}
          >
            <Database className="h-5 w-5" />
          </div>
          <div>
            <div className="text-sm font-bold text-[#0A2342]">
              {status?.db_configured ? "قاعدة البيانات مربوطة ونشطة" : "لم يتم ربط قاعدة بيانات بعد"}
            </div>
            <div className="mt-0.5 text-xs text-slate-500">
              {status?.db_configured
                ? `القاعدة: ${status.db_name || "—"} • المضيف: ${status.db_host_masked || "—"}`
                : "أدخل رابط PostgreSQL أو الحقول أدناه لتفعيل وكيل الاستعلامات SQL."}
            </div>
          </div>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold text-slate-600">
          <ShieldCheck className="h-3.5 w-3.5 text-[#007681]" />
          READ ONLY محمي
        </span>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-800">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-800">
          {notice}
        </div>
      )}

      <form
        onSubmit={handleSave}
        className="space-y-5 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm"
      >
        <div className="flex gap-2 rounded-xl bg-slate-100 p-1">
          <button
            type="button"
            onClick={() => setMode("dsn")}
            className={`flex-1 rounded-lg py-2 text-xs font-semibold transition ${
              mode === "dsn" ? "bg-white text-[#0A2342] shadow-sm" : "text-slate-600"
            }`}
          >
            رابط الاتصال (DSN)
          </button>
          <button
            type="button"
            onClick={() => setMode("fields")}
            className={`flex-1 rounded-lg py-2 text-xs font-semibold transition ${
              mode === "fields" ? "bg-white text-[#0A2342] shadow-sm" : "text-slate-600"
            }`}
          >
            الحقول اليدوية
          </button>
        </div>

        {mode === "dsn" ? (
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              رابط PostgreSQL / Neon
            </label>
            <input
              type="password"
              required
              dir="ltr"
              value={dsn}
              onChange={(e) => setDsn(e.target.value)}
              placeholder="postgresql://readonly_user:pass@host/dbname?sslmode=require"
              className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 text-sm text-[#0F172A] focus:border-[#007681] focus:bg-white focus:outline-none"
            />
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700">المضيف (Host)</label>
              <input
                type="text"
                required
                dir="ltr"
                value={host}
                onChange={(e) => setHost(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-sm text-[#0F172A]"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">المنفذ (Port)</label>
              <input
                type="number"
                required
                dir="ltr"
                value={port}
                onChange={(e) => setPort(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-sm text-[#0F172A]"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">اسم القاعدة</label>
              <input
                type="text"
                required
                dir="ltr"
                value={database}
                onChange={(e) => setDatabase(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-sm text-[#0F172A]"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">اسم المستخدم</label>
              <input
                type="text"
                required
                dir="ltr"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-sm text-[#0F172A]"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">كلمة المرور</label>
              <input
                type="password"
                dir="ltr"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-sm text-[#0F172A]"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">SSL Mode</label>
              <select
                value={sslmode}
                onChange={(e) =>
                  setSslmode(e.target.value as "disable" | "allow" | "prefer" | "require")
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

        {testResult && testResult.ok && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900">
            <div className="flex items-center gap-2 font-bold">
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              اتصال سليم بقاعدة {testResult.database}
            </div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {[...testResult.discovered_views, ...testResult.discovered_tables]
                .slice(0, 12)
                .map((item) => (
                  <span
                    key={item}
                    dir="ltr"
                    className="rounded-md bg-white/80 px-2 py-0.5 text-xs font-mono text-emerald-800"
                  >
                    {item}
                  </span>
                ))}
            </div>
          </div>
        )}

        <div className="flex flex-wrap gap-2.5 pt-1">
          <button
            type="button"
            disabled={busy}
            onClick={handleTest}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60"
          >
            <Plug className="h-4 w-4" />
            اختبار الاتصال
          </button>
          <button
            type="submit"
            disabled={busy}
            className="rounded-xl bg-[#007681] px-5 py-2.5 text-xs font-bold text-white hover:bg-[#00636D] disabled:opacity-60"
          >
            {busy ? "جارٍ الحفظ..." : "حفظ وتحديث الاتصال"}
          </button>
        </div>
      </form>

      <div className="rounded-2xl border border-[#007681]/25 bg-gradient-to-l from-[#EFFBFC] to-white p-5">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="space-y-1">
            <div className="flex items-center gap-2 text-sm font-bold text-[#0A2342]">
              <Sparkles className="h-4 w-4 text-[#007681]" />
              التهيئة الذكية والفهرسة الدلالية لوكيل SQL
            </div>
            <p className="text-xs leading-relaxed text-slate-600">
              شغّل النموذج الذكي لاستبطان جداول وعلاقات قاعدة البيانات المضافة، وتوليد الأوصاف العربية
              وفهرستها دلالياً في <span dir="ltr" className="font-mono">pgvector</span> (الكتالوج الرسمي v2).
            </p>
          </div>
          <button
            type="button"
            disabled={bootstrapping || !status?.db_configured}
            onClick={() => void handleLaunchSmartOnboarding()}
            className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl bg-[#0A2342] px-5 py-2.5 text-xs font-bold text-white shadow-sm hover:bg-[#13355E] disabled:opacity-50"
          >
            <Sparkles className="h-4 w-4 text-emerald-300" />
            {bootstrapping ? "جارٍ تجهيز المسار..." : "بدء التهيئة الذكية والفهرسة"}
          </button>
        </div>
        {!status?.db_configured && (
          <p className="mt-2 text-[11px] text-amber-700">
            احفظ بيانات اتصال قاعدة البيانات أعلاه أولاً لتفعيل زر التهيئة الذكية والفهرسة.
          </p>
        )}
      </div>
    </div>
  );
}
