"use client";

/** صفحة الدخول الحقيقية لمنصة بيان — جلسة فعلية عبر /api/v1/auth/login.

دخول مدير التهيئة إلى مسارات /platform المحمية (بوابة المصادقة تعيد
التوجيه هنا عند غياب الجلسة). بلا هويات وهمية: البريد وكلمة المرور
يُتحقق منهما في الخادم مقابل bay_users (PBKDF2) وتُفتح جلسة قابلة للإبطال.
حدود Suspense مطلوبة لأن useSearchParams لا يجوز في العرض المسبق الساكن.
 */

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Lock, LogIn, Mail } from "lucide-react";

import { login } from "@/lib/auth";
import { loginDestination } from "@/lib/access";
import { fetchSetupStatus } from "@/lib/setup-api";

function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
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
    return () => { cancelled = true; };
  }, [router]);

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
        err instanceof Error ? err.message : "تعذر تسجيل الدخول — حاول مجدداً."
      );
      setBusy(false);
    }
  };

  return (
    <form
      onSubmit={handleSubmit}
      className="space-y-4 rounded-2xl border border-[#E2E8F0] bg-white p-6 shadow-sm"
    >
      {institutionName && (
        <p className="text-center text-sm font-semibold text-[#007681]">{institutionName}</p>
      )}
      <div>
        <label
          htmlFor="login-email"
          className="block text-xs font-medium text-slate-600"
        >
          البريد الإلكتروني
        </label>
        <div className="relative mt-1">
          <Mail className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            id="login-email"
            type="email"
            required
            autoComplete="email"
            dir="ltr"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="bayan@admin.com"
            className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-[#0F172A] placeholder:text-slate-400 focus:border-[#007681] focus:outline-none"
          />
        </div>
      </div>

      <div>
        <label
          htmlFor="login-password"
          className="block text-xs font-medium text-slate-600"
        >
          كلمة المرور
        </label>
        <div className="relative mt-1">
          <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            id="login-password"
            type="password"
            required
            autoComplete="current-password"
            dir="ltr"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="••••••••"
            className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-[#0F172A] placeholder:text-slate-400 focus:border-[#007681] focus:outline-none"
          />
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-300 bg-rose-50 px-4 py-2.5 text-sm font-medium text-rose-900">
          {error}
        </div>
      )}

      <button
        type="submit"
        disabled={busy}
        className="flex w-full items-center justify-center gap-2 rounded-lg bg-[#007681] px-4 py-2.5 text-sm font-bold text-white transition-colors hover:bg-[#00636D] disabled:opacity-60"
      >
        <LogIn className="h-4 w-4" />
        {busy ? "جارٍ التحقق..." : "تسجيل الدخول"}
      </button>

      <p className="text-center text-xs text-slate-500">
        الجلسة حقيقية قابلة للإبطال — تسجيل الخروج ينهيها فوراً في الخادم.
      </p>
    </form>
  );
}

export default function LoginPage() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-[#F8FAFC] px-4 py-10">
      <div className="w-full max-w-md">
        <div className="mb-6 text-center">
          <h1 className="text-3xl font-bold text-[#0A2342]">منصة بيان</h1>
          <p className="mt-2 text-sm text-slate-600">
             دخول موحد — مساحة العمل المناسبة لصلاحيات حسابك
          </p>
        </div>
        <Suspense
          fallback={
            <div className="rounded-2xl border border-[#E2E8F0] bg-white p-6 text-center text-sm text-slate-500 shadow-sm">
              جارٍ تحضير صفحة الدخول...
            </div>
          }
        >
          <LoginForm />
        </Suspense>
      </div>
    </main>
  );
}
