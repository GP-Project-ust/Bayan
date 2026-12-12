"use client";

/**
 * الملف الشخصي — هوية حقيقية من جلسة الخادم (/api/v1/auth/me) مع
 * تغيير كلمة مرور فعلي (/api/v1/auth/change-password) وتسجيل خروج
 * يبطل الجلسة في الخادم. لا نماذج زخرفية: كل حقل مربوط بخدمة فعلية.
 */

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  BadgeCheck,
  Building2,
  CheckCircle2,
  Loader2,
  Lock,
  LogIn,
  LogOut,
  Mail,
  Save,
  ShieldCheck,
  UserRound,
} from "lucide-react";

import { AppShell } from "@/components/layout";
import {
  changePassword,
  fetchCurrentUser,
  signOutAndRedirect,
  type AuthPrincipal,
} from "@/lib/auth";

const MIN_PASSWORD_LENGTH = 8;
const MAX_PASSWORD_LENGTH = 128;

function validateNewPassword(value: string): string | null {
  if (value.length < MIN_PASSWORD_LENGTH || value.length > MAX_PASSWORD_LENGTH) {
    return `طول كلمة المرور يجب أن يكون بين ${MIN_PASSWORD_LENGTH} و${MAX_PASSWORD_LENGTH}.`;
  }
  if (!/[A-Za-z\u0600-\u06FF]/.test(value)) {
    return "كلمة المرور يجب أن تتضمن حرفاً واحداً على الأقل.";
  }
  if (!/[0-9]/.test(value)) {
    return "كلمة المرور يجب أن تتضمن رقماً واحداً على الأقل.";
  }
  return null;
}

const ROLE_LABELS: Record<string, string> = {
  platform_admin: "مدير المنصة",
  onboarding_operator: "مشغّل التهيئة",
};

function roleLabel(role: string): string {
  return ROLE_LABELS[role] ?? role;
}

export function ProfileWorkspace() {
  const [principal, setPrincipal] = useState<AuthPrincipal | null>(null);
  const [state, setState] = useState<"loading" | "signed-out" | "ready" | "error">("loading");
  const [loadError, setLoadError] = useState<string | null>(null);

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<{ tone: "success" | "error"; message: string } | null>(null);

  useEffect(() => {
    let active = true;
    fetchCurrentUser()
      .then((result) => {
        if (!active) return;
        if (result) {
          setPrincipal(result);
          setState("ready");
        } else {
          setState("signed-out");
        }
      })
      .catch(() => {
        if (!active) return;
        setState("error");
        setLoadError("تعذر تحميل بيانات الجلسة — تحقق من تشغيل الخدمة ثم أعد المحاولة.");
      });
    return () => {
      active = false;
    };
  }, []);

  const handleChangePassword = async (event: React.FormEvent) => {
    event.preventDefault();
    if (saving) return;
    setNotice(null);

    if (!currentPassword.trim()) {
      setNotice({ tone: "error", message: "أدخل كلمة المرور الحالية." });
      return;
    }
    const invalid = validateNewPassword(newPassword);
    if (invalid) {
      setNotice({ tone: "error", message: invalid });
      return;
    }
    if (newPassword !== confirmPassword) {
      setNotice({ tone: "error", message: "كلمتا المرور الجديدتان غير متطابقتين." });
      return;
    }
    if (newPassword === currentPassword) {
      setNotice({ tone: "error", message: "كلمة المرور الجديدة يجب أن تختلف عن الحالية." });
      return;
    }

    setSaving(true);
    try {
      await changePassword(currentPassword, newPassword);
      setNotice({ tone: "success", message: "غُيّرت كلمة المرور بنجاح." });
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
    } catch (error) {
      setNotice({
        tone: "error",
        message: error instanceof Error ? error.message : "تعذر تغيير كلمة المرور.",
      });
    } finally {
      setSaving(false);
    }
  };

  const inputClass =
    "mt-2 block w-full rounded-lg border border-slate-300 bg-white p-2.5 text-sm text-[#0A2342] shadow-sm focus:border-[#007681] focus:outline-none focus:ring-2 focus:ring-[#007681]/20";

  return (
    <AppShell mode="chat" layoutClassName="feature-layout" workspaceClassName="feature-workspace">
      <div className="mx-auto max-w-3xl space-y-6 p-6" dir="rtl">
        <header>
          <h1 className="text-xl font-bold text-[#0A2342]">الملف الشخصي</h1>
          <p className="mt-1 text-sm text-slate-600">
            بيانات حسابك وجلستك الحالية في منصة بيان — من الخادم مباشرة.
          </p>
        </header>

        {state === "loading" && (
          <div className="flex items-center justify-center gap-2 rounded-2xl border border-slate-200 bg-white py-12 text-sm font-medium text-slate-600">
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
            <span>جارٍ تحميل بيانات الحساب…</span>
          </div>
        )}

        {state === "signed-out" && (
          <div className="rounded-2xl border border-dashed border-slate-300 bg-slate-50/60 p-10 text-center">
            <UserRound className="mx-auto h-8 w-8 text-slate-400" aria-hidden="true" />
            <p className="mt-3 text-sm font-bold text-[#0A2342]">لا توجد جلسة نشطة</p>
            <p className="mt-1 text-xs leading-6 text-slate-600">
              سجّل الدخول لعرض بيانات حسابك وإدارة كلمة المرور.
            </p>
            <Link
              href="/login"
              className="mt-5 inline-flex items-center gap-2 rounded-xl bg-[#007681] px-5 py-2.5 text-sm font-bold text-white shadow-sm hover:bg-[#00636D]"
            >
              <LogIn className="h-4 w-4" aria-hidden="true" />
              <span>تسجيل الدخول</span>
            </Link>
          </div>
        )}

        {state === "error" && (
          <div className="rounded-2xl border border-amber-300 bg-amber-50 px-5 py-4 text-sm font-medium text-amber-900">
            {loadError}
          </div>
        )}

        {state === "ready" && principal && (
          <>
            <section className="rounded-2xl border border-[#E2E8F0] bg-white p-5 shadow-sm">
              <div className="flex items-start gap-4">
                <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl bg-[#EFFBFC] text-[#007681]">
                  <UserRound className="h-7 w-7" aria-hidden="true" />
                </span>
                <div className="min-w-0">
                  <h2 className="text-base font-bold text-[#0A2342]">{principal.display_name}</h2>
                  <dl className="mt-3 grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2">
                    <div className="flex items-center gap-2">
                      <Mail className="h-4 w-4 shrink-0 text-[#007681]" aria-hidden="true" />
                      <span className="truncate text-xs text-slate-600" dir="ltr" title={principal.user_id}>
                        {principal.user_id}
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      <Building2 className="h-4 w-4 shrink-0 text-[#007681]" aria-hidden="true" />
                      <span className="truncate text-xs text-slate-600" dir="ltr">
                        {principal.tenant_id || "—"}
                      </span>
                    </div>
                  </dl>
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <BadgeCheck className="h-4 w-4 shrink-0 text-[#007681]" aria-hidden="true" />
                    {principal.roles.map((role) => (
                      <span
                        key={role}
                        className="rounded-full bg-[#EFFBFC] px-2.5 py-1 text-[11px] font-bold text-[#00636D]"
                      >
                        {roleLabel(role)}
                      </span>
                    ))}
                  </div>
                  <p className="mt-3 flex items-center gap-1.5 text-[11px] leading-5 text-slate-500">
                    <ShieldCheck className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    الجلسة قابلة للإبطال من الخادم — تسجيل الخروج ينهيها فوراً.
                  </p>
                </div>
              </div>
            </section>

            <section
              className="rounded-2xl border border-[#E2E8F0] bg-white p-5 shadow-sm"
              aria-labelledby="change-password-title"
            >
              <div className="flex items-start gap-3">
                <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#EFFBFC] text-[#007681]">
                  <Lock className="h-5 w-5" aria-hidden="true" />
                </span>
                <div>
                  <h2 id="change-password-title" className="text-sm font-bold text-[#0A2342]">
                    تغيير كلمة المرور
                  </h2>
                  <p className="mt-0.5 text-xs text-slate-600">
                    8–128 حرفاً وتتضمن حرفاً ورقماً على الأقل — يُتحقق منها في الخادم.
                  </p>
                </div>
              </div>

              <form onSubmit={handleChangePassword} className="mt-5 space-y-4" noValidate>
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                  <div>
                    <label htmlFor="profile-current-password" className="block text-xs font-semibold text-[#0A2342]">
                      كلمة المرور الحالية
                    </label>
                    <input
                      id="profile-current-password"
                      type="password"
                      value={currentPassword}
                      onChange={(event) => setCurrentPassword(event.currentTarget.value)}
                      disabled={saving}
                      autoComplete="current-password"
                      className={inputClass}
                    />
                  </div>
                  <div>
                    <label htmlFor="profile-new-password" className="block text-xs font-semibold text-[#0A2342]">
                      كلمة المرور الجديدة
                    </label>
                    <input
                      id="profile-new-password"
                      type="password"
                      value={newPassword}
                      onChange={(event) => setNewPassword(event.currentTarget.value)}
                      disabled={saving}
                      autoComplete="new-password"
                      aria-describedby="profile-password-hint"
                      className={inputClass}
                    />
                  </div>
                  <div>
                    <label htmlFor="profile-confirm-password" className="block text-xs font-semibold text-[#0A2342]">
                      تأكيد كلمة المرور
                    </label>
                    <input
                      id="profile-confirm-password"
                      type="password"
                      value={confirmPassword}
                      onChange={(event) => setConfirmPassword(event.currentTarget.value)}
                      disabled={saving}
                      autoComplete="new-password"
                      className={inputClass}
                    />
                  </div>
                </div>
                <p id="profile-password-hint" className="text-[11px] leading-5 text-slate-500">
                  بعد التغيير تستمر جلستك الحالية فعّالة في هذا المتصفح.
                </p>

                {notice && (
                  <div
                    role="status"
                    aria-live="polite"
                    className={`flex items-start gap-2 rounded-xl border px-4 py-3 text-sm font-semibold ${
                      notice.tone === "success"
                        ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                        : "border-rose-200 bg-rose-50 text-rose-800"
                    }`}
                  >
                    {notice.tone === "success" ? (
                      <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                    ) : (
                      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                    )}
                    <span>{notice.message}</span>
                  </div>
                )}

                <button
                  type="submit"
                  disabled={saving}
                  className="inline-flex items-center gap-2 rounded-xl bg-[#007681] px-5 py-2.5 text-sm font-bold text-white shadow-sm hover:bg-[#00636D] disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {saving ? (
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  ) : (
                    <Save className="h-4 w-4" aria-hidden="true" />
                  )}
                  <span>{saving ? "جارٍ تغيير كلمة المرور…" : "حفظ كلمة المرور الجديدة"}</span>
                </button>
              </form>
            </section>

            <section className="rounded-2xl border border-[#E2E8F0] bg-white p-5 shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-sm font-bold text-[#0A2342]">إنهاء الجلسة</h2>
                  <p className="mt-0.5 text-xs text-slate-600">
                    يُبطل الخادم جلستك الحالية وتُعاد إلى صفحة الدخول.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => void signOutAndRedirect()}
                  className="inline-flex items-center gap-2 rounded-xl border border-rose-300 bg-rose-50 px-5 py-2.5 text-sm font-bold text-rose-800 shadow-sm hover:bg-rose-100"
                >
                  <LogOut className="h-4 w-4" aria-hidden="true" />
                  <span>تسجيل الخروج</span>
                </button>
              </div>
            </section>
          </>
        )}
      </div>
    </AppShell>
  );
}
