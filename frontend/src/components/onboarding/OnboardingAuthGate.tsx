"use client";

/** بوابة المصادقة الحقيقية لمسارات المنصة — لا دخول بلا جلسة صالحة.

تتحقق من الجلسة عبر /auth/me (وليس مجرد وجود توكن محلي)، ثم تعرض
شريط هوية المشغل مع زر خروج حقيقي يبطل الجلسة في الخادم.
الاستخدام: تغليف مساحات عمل /platform في صفحاتها.
 */

import { useEffect, useState } from "react";
import { LogOut, ShieldCheck } from "lucide-react";

import {
  fetchCurrentUser,
  getStoredUser,
  signOutAndRedirect,
  type AuthPrincipal,
} from "@/lib/auth";

export function OnboardingAuthGate({
  children,
  nextPath,
}: {
  children: React.ReactNode;
  nextPath: string;
}) {
  const [principal, setPrincipal] = useState<AuthPrincipal | null>(null);
  const [state, setState] = useState<"checking" | "ready" | "denied">("checking");

  useEffect(() => {
    let cancelled = false;
    fetchCurrentUser().then((result) => {
      if (cancelled) return;
      if (result) {
        setPrincipal(result);
        // مساحة التهيئة تخص مشغلي المنصة فقط. صلاحية onboarding.admin وحدها
        // لا تكفي هنا لأنها قد تُمنح لمسؤول مؤسسة ضمن نطاق مؤسسته.
        const platformOperator = result.roles.length === 1 &&
          ["platform_admin", "onboarding_operator"].includes(result.roles[0]);
        setState(platformOperator ? "ready" : "denied");
      } else {
        window.location.href = `/login?next=${encodeURIComponent(nextPath)}`;
      }
    });
    return () => {
      cancelled = true;
    };
  }, [nextPath]);

  if (state === "checking") {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#F8FAFC]">
        <div className="rounded-2xl border border-[#E2E8F0] bg-white px-8 py-6 shadow-sm">
          <div className="flex items-center gap-3 text-sm text-slate-600">
            <span className="h-4 w-4 animate-pulse rounded-full bg-[#007681]" />
            جارٍ التحقق من جلسة الدخول...
          </div>
        </div>
      </div>
    );
  }

  if (state === "denied") {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#F8FAFC] px-4" dir="rtl">
        <div className="w-full max-w-lg rounded-2xl border border-amber-200 bg-white px-8 py-7 shadow-sm">
          <ShieldCheck className="h-8 w-8 text-amber-700" aria-hidden="true" />
          <h1 className="mt-3 text-lg font-bold text-slate-900">هذه المساحة لمشغلي المنصة</h1>
          <p className="mt-2 text-sm leading-6 text-slate-600">
            إدارة مؤسستك متاحة من إعدادات المؤسسة. لا تتيح هذه الصفحة الوصول إلى مؤسسات أخرى.
          </p>
          <a href="/settings" className="mt-5 inline-flex rounded-lg bg-[#007681] px-4 py-2 text-sm font-semibold text-white hover:bg-[#00636D]">
            العودة إلى مساحة المؤسسة
          </a>
        </div>
      </div>
    );
  }

  const user = getStoredUser();
  const displayName = user?.display_name || principal?.display_name || "مدير المنصة";
  const roleLabel = principal?.roles?.includes("platform_admin") ? "مدير منصة" : "مشغل تهيئة";

  return (
    <div>
      <div className="border-b border-[#E2E8F0] bg-white">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-2.5">
          <div className="flex items-center gap-2 text-xs font-medium text-slate-600">
            <ShieldCheck className="h-4 w-4 text-[#007681]" />
            جلسة موثقة — {displayName} ({roleLabel})
          </div>
          <button
            type="button"
            onClick={() => void signOutAndRedirect()}
            className="flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:border-[#007681] hover:text-[#007681]"
          >
            <LogOut className="h-3.5 w-3.5" />
            تسجيل الخروج
          </button>
        </div>
      </div>
      {children}
    </div>
  );
}
