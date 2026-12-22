"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { Activity, AlertCircle, ArrowLeft, Building2, CircleCheck, RefreshCw, Settings2, Sparkles } from "lucide-react";
import { AppShell } from "@/components/layout";
import { fetchCurrentUser } from "@/lib/auth";
import { onboardingApi } from "@/lib/onboarding-api";
import type { OrganizationSummary, SystemReadinessResponse } from "@/types/onboarding";

const phaseLabels: Record<string, string> = {
  intake: "استلام المؤسسة", connection: "ربط المصدر", discovery: "فحص المخطط",
  domains: "المجالات", concepts: "المفاهيم", relationships: "العلاقات",
  activation: "التفعيل", monitoring: "المتابعة", schema: "فحص المخطط",
};

function dateLabel(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : new Intl.DateTimeFormat("ar", { dateStyle: "medium" }).format(date);
}

export function PlatformDashboard() {
  const [organizations, setOrganizations] = useState<OrganizationSummary[]>([]);
  const [readiness, setReadiness] = useState<SystemReadinessResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [canConfigure, setCanConfigure] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [items, status] = await Promise.all([
        onboardingApi.listOrganizations(), onboardingApi.getSystemReadiness(),
      ]);
      setOrganizations(items);
      setReadiness(status);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "تعذّر تحميل حالة المنصة.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    let cancelled = false;
    fetchCurrentUser().then((principal) => {
      if (!cancelled) setCanConfigure(principal?.roles.length === 1 && principal.roles[0] === "platform_admin");
    });
    return () => { cancelled = true; };
  }, [load]);

  const active = useMemo(() => organizations.filter((item) => item.status === "active").length, [organizations]);
  const pending = organizations.length - active;
  const needsAttention = useMemo(() => organizations.filter(
    (item) => item.pending_reviews > 0 || item.escalations_open > 0,
  ).length, [organizations]);
  const recent = useMemo(() => [...organizations]
    .sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at)).slice(0, 5), [organizations]);

  return (
    <AppShell mode="admin" layoutClassName="feature-layout" workspaceClassName="feature-workspace">
      <main className="space-y-6 p-4 text-slate-800 sm:p-6 lg:p-8" dir="rtl">
        <header className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="mb-2 text-xs font-bold text-[#007681]">فريق تقديم الخدمة</p>
            <h1 className="text-2xl font-bold text-[#0A2342] sm:text-3xl">منصة بيان</h1>
            <p className="mt-2 max-w-2xl text-sm leading-7 text-slate-600">
              أنشئ مساحة المؤسسة، عيّن مسؤول تقنية المعلومات، وتابع جاهزية الخدمة—من دون الاطلاع على بيانات العمل أو محادثات الموظفين.
            </p>
          </div>
          <button type="button" onClick={() => void load()} disabled={loading}
            className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-[#0A2342] hover:bg-slate-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#007681] disabled:opacity-50">
            <RefreshCw size={16} aria-hidden="true" className={loading ? "animate-spin" : ""} />تحديث الحالة
          </button>
        </header>

        <section aria-label="نطاق وصول مدير المنصة" className="flex gap-3 rounded-xl border border-teal-200 bg-teal-50 p-4 text-sm leading-7 text-teal-950">
          <Activity className="mt-1 shrink-0 text-[#007681]" size={20} aria-hidden="true" />
          <p><strong>متابعة تشغيلية فقط.</strong> مسؤول تقنية المعلومات في كل مؤسسة يدير مصدرها ولوائحها ومشاهدها وموظفيها.</p>
        </section>

        {error && <div role="alert" className="flex gap-2 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900"><AlertCircle size={18} aria-hidden="true" />{error}</div>}

        <section aria-label="ملخص الخدمة" aria-busy={loading} className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <article className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex items-center justify-between"><p className="text-sm font-medium text-slate-600">مساحات المؤسسات</p><Building2 size={19} className="text-[#007681]" aria-hidden="true" /></div>
            <p className="mt-3 text-3xl font-bold text-[#0A2342]">{loading ? "—" : organizations.length}</p>
            <p className="mt-1 text-xs text-slate-500">ملفات خدمة مسجلة</p>
          </article>
          <article className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex items-center justify-between"><p className="text-sm font-medium text-slate-600">الخدمة مفعّلة</p><CircleCheck size={19} className="text-emerald-700" aria-hidden="true" /></div>
            <p className="mt-3 text-3xl font-bold text-[#0A2342]">{loading ? "—" : active}</p>
            <p className="mt-1 text-xs text-slate-500">مؤسسات بحالة مفعّلة</p>
          </article>
          <article className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex items-center justify-between"><p className="text-sm font-medium text-slate-600">قيد التهيئة</p><Sparkles size={19} className="text-amber-700" aria-hidden="true" /></div>
            <p className="mt-3 text-3xl font-bold text-[#0A2342]">{loading ? "—" : pending}</p>
            <p className="mt-1 text-xs text-slate-500">تحتاج متابعة مراحل الخدمة</p>
          </article>
          <article className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex items-center justify-between"><p className="text-sm font-medium text-slate-600">تحتاج مراجعة</p><AlertCircle size={19} className="text-rose-700" aria-hidden="true" /></div>
            <p className="mt-3 text-3xl font-bold text-[#0A2342]">{loading ? "—" : needsAttention}</p>
            <p className="mt-1 text-xs text-slate-500">مراجعات أو تصعيدات مفتوحة</p>
          </article>
        </section>

        <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_300px]">
          <section className="min-w-0 rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 p-5">
              <div><h2 className="font-bold text-[#0A2342]">آخر المؤسسات تحديثًا</h2><p className="mt-1 text-xs text-slate-500">بيانات حالة التهيئة فقط، من دون محتوى المؤسسة.</p></div>
              <Link href="/platform/onboarding" className="inline-flex min-h-10 items-center gap-2 rounded-lg px-3 text-sm font-semibold text-[#007681] hover:bg-teal-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-[#007681]">كل المؤسسات<ArrowLeft size={16} aria-hidden="true" /></Link>
            </div>
            {loading ? <p role="status" className="p-8 text-center text-sm text-slate-500">جارٍ تحميل الحالة…</p> : recent.length === 0 ? <p className="p-8 text-center text-sm text-slate-500">لا توجد مؤسسات بعد. ابدأ بإنشاء مساحة المؤسسة الأولى.</p> : <div className="overflow-x-auto">
              <table className="w-full min-w-[650px] text-right text-sm">
                <caption className="sr-only">حالة تهيئة المؤسسات التي يديرها فريق المنصة</caption>
                <thead className="bg-slate-50 text-xs text-slate-600"><tr><th scope="col" className="p-3">المؤسسة</th><th scope="col" className="p-3">الحالة</th><th scope="col" className="p-3">المرحلة</th><th scope="col" className="p-3">التقدم</th><th scope="col" className="p-3">آخر تحديث</th></tr></thead>
                <tbody className="divide-y divide-slate-100">{recent.map((item) => <tr key={item.id}>
                  <td className="p-3 font-semibold text-[#0A2342]">{item.name}<span className="mt-1 block text-xs font-normal text-slate-500">{item.sector || "قطاع غير محدد"}</span></td>
                  <td className="p-3"><span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${item.status === "active" ? "bg-emerald-50 text-emerald-800" : "bg-amber-50 text-amber-900"}`}>{item.status === "active" ? "مفعّلة" : "قيد التهيئة"}</span></td>
                  <td className="p-3 text-slate-700">{phaseLabels[item.current_phase] ?? item.current_phase}</td>
                  <td className="p-3"><div className="flex min-w-24 items-center gap-2"><div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100"><div className="h-full rounded-full bg-[#007681]" style={{ width: `${Math.max(0, Math.min(100, item.progress))}%` }} /></div><span className="text-xs tabular-nums">{item.progress}%</span></div></td>
                  <td className="p-3 text-xs text-slate-600">{dateLabel(item.updated_at)}</td>
                </tr>)}</tbody>
              </table>
            </div>}
          </section>

          <aside className="space-y-4">
            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <h2 className="font-bold text-[#0A2342]">إجراءات مدير المنصة</h2>
              <p className="mt-1 text-xs leading-6 text-slate-500">إدارة مساحات الخدمة وتنسيق التهيئة.</p>
              <Link href="/platform/onboarding" className="mt-4 flex min-h-11 items-center justify-between rounded-lg bg-[#007681] px-4 text-sm font-bold text-white hover:bg-[#00636D] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#007681]">إدارة المؤسسات<ArrowLeft size={16} aria-hidden="true" /></Link>
              {canConfigure && <Link href="/platform/settings" className="mt-2 flex min-h-11 items-center justify-between rounded-lg border border-slate-300 px-4 text-sm font-semibold text-[#0A2342] hover:bg-slate-50"><span className="inline-flex items-center gap-2"><Settings2 size={16} aria-hidden="true" />إعدادات المنصة</span><ArrowLeft size={16} aria-hidden="true" /></Link>}
            </section>
            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm" aria-busy={loading}>
              <h2 className="text-sm font-bold text-[#0A2342]">جاهزية خدمات المنصة</h2>
              <p className="mt-2 text-sm text-slate-700">{readiness?.status === "ready" ? "الخدمة الأساسية جاهزة" : loading ? "جارٍ الفحص…" : "تعذّر التحقق من الجاهزية"}</p>
              {readiness && <p className="mt-2 text-xs text-slate-500">بيئة التشغيل: {readiness.env}</p>}
            </section>
          </aside>
        </div>
      </main>
    </AppShell>
  );
}
