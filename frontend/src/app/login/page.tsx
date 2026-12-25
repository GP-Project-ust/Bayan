"use client";

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  Database,
  FileCheck2,
  Lock,
  LogIn,
  Mail,
  ShieldCheck,
  Sparkles,
} from "lucide-react";

import { login } from "@/lib/auth";
import { loginDestination } from "@/lib/access";
import { fetchSetupStatus } from "@/lib/setup-api";

function LoginForm({ institutionName }: { institutionName: string }) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const nextPath = searchParams.get("next");

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setError("");
    setBusy(true);
    try {
      const result = await login(email.trim(), password);
      router.replace(loginDestination(result.principal, nextPath));
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "تعذر تسجيل الدخول — تحقق من بياناتك وحاول مجدداً.",
      );
      setBusy(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-5">
      <div>
        <span className="inline-flex items-center gap-1.5 rounded-full bg-[#EFFBFC] px-3 py-1 text-xs font-semibold text-[#007681]">
          <ShieldCheck className="h-3.5 w-3.5" />
          {institutionName || "دخول مؤسسي موحد"}
        </span>
        <h2 className="mt-3 text-2xl font-bold text-[#0A2342]">تسجيل الدخول</h2>
        <p className="mt-1 text-sm text-slate-500">
          سيتم توجيهك تلقائياً إلى لوحة التحكم أو مساحة المحادثة حسب صلاحيات حسابك.
        </p>
      </div>

      <div className="space-y-4">
        <div>
          <label htmlFor="login-email" className="block text-xs font-semibold text-slate-700">
            البريد الإلكتروني
          </label>
          <div className="relative mt-1.5">
            <Mail className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              id="login-email"
              type="email"
              required
              autoComplete="email"
              dir="ltr"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@institution.edu"
              className="w-full rounded-xl border border-slate-200 bg-slate-50/70 py-2.5 pl-10 pr-3.5 text-sm text-[#0F172A] placeholder:text-slate-400 transition focus:border-[#007681] focus:bg-white focus:outline-none focus:ring-4 focus:ring-[#007681]/10"
            />
          </div>
        </div>

        <div>
          <label htmlFor="login-password" className="block text-xs font-semibold text-slate-700">
            كلمة المرور
          </label>
          <div className="relative mt-1.5">
            <Lock className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              id="login-password"
              type="password"
              required
              autoComplete="current-password"
              dir="ltr"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••"
              className="w-full rounded-xl border border-slate-200 bg-slate-50/70 py-2.5 pl-10 pr-3.5 text-sm text-[#0F172A] placeholder:text-slate-400 transition focus:border-[#007681] focus:bg-white focus:outline-none focus:ring-4 focus:ring-[#007681]/10"
            />
          </div>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-800"
        >
          {error}
        </div>
      )}

      <button
        type="submit"
        disabled={busy}
        className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#007681] px-4 py-3 text-sm font-bold text-white shadow-sm transition hover:bg-[#00636D] disabled:opacity-60"
      >
        <LogIn className="h-4 w-4" />
        {busy ? "جارٍ التحقق من الجلسة..." : "دخول إلى المنصة"}
      </button>

      <p className="text-center text-xs text-slate-400">
        جلسة مشفّرة وقابلة للإبطال الفوري من الخادم عند تسجيل الخروج.
      </p>
    </form>
  );
}

export default function LoginPage() {
  const router = useRouter();
  const [institutionName, setInstitutionName] = useState("");

  useEffect(() => {
    let cancelled = false;
    fetchSetupStatus().then((st) => {
      if (cancelled || !st) return;
      if (!st.setup_completed) {
        router.replace("/setup");
        return;
      }
      if (st.institution_name) setInstitutionName(st.institution_name);
    });
    return () => {
      cancelled = true;
    };
  }, [router]);

  return (
    <main dir="rtl" className="grid min-h-screen grid-cols-1 bg-[#F8FAFC] lg:grid-cols-12">
      {/* اللوحة التعريفية المؤسسية */}
      <aside className="relative hidden flex-col justify-between overflow-hidden bg-[#0A2342] p-12 text-white lg:col-span-5 lg:flex">
        <div className="pointer-events-none absolute -left-24 -top-24 h-72 w-72 rounded-full bg-[#00A6B2]/15 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-24 -right-24 h-72 w-72 rounded-full bg-[#D29E2C]/15 blur-3xl" />

        <div className="relative z-10 flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-white/10 ring-1 ring-white/20">
            <Sparkles className="h-6 w-6 text-[#46D4DF]" />
          </div>
          <div>
            <h1 className="text-2xl font-bold tracking-tight">بيان</h1>
            <p className="text-xs text-slate-300">منصة الذكاء المؤسسي متعددة الوكلاء</p>
          </div>
        </div>

        <div className="relative z-10 space-y-6">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-[#46D4DF]">
              {institutionName || "نسخة مؤسسية خاصة"}
            </p>
            <h2 className="mt-2 text-3xl font-bold leading-snug">
              بيانات مؤسستك ولوائحها في محادثة عربية موثوقة
            </h2>
            <p className="mt-3 text-sm leading-relaxed text-slate-300">
              استعلامات SQL محكومة للقراءة فقط، بحث دلالي موثّق في اللوائح، وتقارير رسمية جاهزة خلال ثوانٍ.
            </p>
          </div>

          <div className="space-y-3 pt-2">
            <div className="flex items-start gap-3 rounded-xl bg-white/5 p-3.5 ring-1 ring-white/10">
              <Database className="mt-0.5 h-5 w-5 shrink-0 text-[#46D4DF]" />
              <div>
                <div className="text-sm font-semibold">استعلامات آمنة للقراءة فقط</div>
                <div className="text-xs text-slate-300">إخفاء تلقائي للبيانات الحساسة وتدقيق كامل لكل عملية.</div>
              </div>
            </div>
            <div className="flex items-start gap-3 rounded-xl bg-white/5 p-3.5 ring-1 ring-white/10">
              <FileCheck2 className="mt-0.5 h-5 w-5 shrink-0 text-[#E3B34C]" />
              <div>
                <div className="text-sm font-semibold">صلاحيات مخصصة لكل مستخدم</div>
                <div className="text-xs text-slate-300">فصل واضح بين لوحة تحكم تقنية المعلومات ومساحة عمل الموظفين.</div>
              </div>
            </div>
          </div>
        </div>

        <p className="relative z-10 text-xs text-slate-400">
          بيان — نظام استعلام وتحليل مؤسسي محكوم بالصلاحيات
        </p>
      </aside>

      {/* نموذج الدخول */}
      <section className="flex items-center justify-center px-6 py-12 lg:col-span-7">
        <div className="w-full max-w-md rounded-2xl border border-slate-200/90 bg-white p-8 shadow-sm">
          <div className="mb-6 flex items-center gap-2.5 lg:hidden">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#0A2342] text-white">
              <Sparkles className="h-5 w-5 text-[#46D4DF]" />
            </div>
            <span className="text-lg font-bold text-[#0A2342]">منصة بيان</span>
          </div>
          <Suspense
            fallback={
              <div className="py-8 text-center text-sm text-slate-500">جارٍ تحضير صفحة الدخول…</div>
            }
          >
            <LoginForm institutionName={institutionName} />
          </Suspense>
        </div>
      </section>
    </main>
  );
}
