"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Building2, Plus, RefreshCw, ShieldCheck } from "lucide-react";
import { AppShell } from "@/components/layout";
import { fetchCurrentUser } from "@/lib/auth";
import { onboardingApi } from "@/lib/onboarding-api";
import type { CreatedOrganizationResponse, OrganizationSummary } from "@/types/onboarding";

/** Platform metadata only: never request organization detail, sources or conversations. */
export function PlatformOrganizations() {
  const [items, setItems] = useState<OrganizationSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [canCreate, setCanCreate] = useState(false);
  const [name, setName] = useState("");
  const [tenant, setTenant] = useState("");
  const [sector, setSector] = useState("");
  const [adminName, setAdminName] = useState("");
  const [adminEmail, setAdminEmail] = useState("");
  const [adminPassword, setAdminPassword] = useState("");
  const [reuseExistingAdmin, setReuseExistingAdmin] = useState(false);
  const [createdCredentials, setCreatedCredentials] = useState<{
    organization: string;
    admin: CreatedOrganizationResponse["initial_admin"];
    password?: string;
  } | null>(null);
  const load = useCallback(async () => {
    setLoading(true); setError("");
    try { setItems(await onboardingApi.listOrganizations()); }
    catch (e) { setItems([]); setError(e instanceof Error ? e.message : "تعذر تحميل المؤسسات."); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => {
    void load();
    let cancelled = false;
    fetchCurrentUser().then(user => {
      if (!cancelled) setCanCreate(user?.roles.length === 1 && user.roles[0] === "platform_admin");
    });
    return () => { cancelled = true; };
  }, [load]);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving || !canCreate) return;
    setSaving(true); setError(""); setNotice(""); setCreatedCredentials(null);
    try {
      const created = await onboardingApi.createOrganization({
        name: name.trim(), sector: sector.trim(), tenant_id: tenant.trim(),
        initial_admin_name: reuseExistingAdmin ? undefined : adminName.trim(),
        initial_admin_email: adminEmail.trim(),
        initial_admin_password: reuseExistingAdmin ? undefined : adminPassword,
        reuse_existing_admin: reuseExistingAdmin,
        operator_name: "مدير المنصة",
      });
      setName(""); setTenant(""); setSector("");
      setAdminName(""); setAdminEmail(""); setAdminPassword("");
      setReuseExistingAdmin(false);
      setCreatedCredentials({
        organization: created.organization.name,
        admin: created.initial_admin,
        password: created.initial_admin.reused_existing ? undefined : adminPassword,
      });
      setNotice(`تم إنشاء ${created.organization.name} وحساب مسؤول تقنية المعلومات ضمن نطاقها.`);
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر إنشاء ملف المؤسسة."); }
    finally { setSaving(false); }
  }

  return <AppShell mode="admin" layoutClassName="feature-layout" workspaceClassName="feature-workspace">
    <div className="space-y-6 p-4 text-slate-800 sm:p-6" dir="rtl">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div><p className="mb-2 text-xs font-semibold text-[#007681]">إدارة المنصة</p>
          <h1 className="text-2xl font-bold text-[#0A2342]">المؤسسات ومتابعة الخدمة</h1>
          <p className="mt-2 max-w-2xl text-sm leading-7 text-slate-600">متابعة حالة تهيئة المؤسسات دون الوصول إلى بياناتها أو مصادرها أو محادثات موظفيها.</p></div>
        <button type="button" disabled={loading || saving} onClick={() => void load()} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm disabled:opacity-50"><RefreshCw size={16} aria-hidden="true"/>تحديث</button>
      </header>
      <div className="flex gap-3 rounded-xl border border-teal-200 bg-teal-50 p-4 text-sm leading-7 text-teal-900"><ShieldCheck className="mt-1 shrink-0" size={21} aria-hidden="true"/><p>نطاق تشغيلي فقط. يتولى مسؤول تقنية المعلومات داخل كل مؤسسة إدارة المصادر واللوائح والمشاهد والأعضاء.</p></div>
      {error && <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">{error}</p>}
      {notice && <p role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-800">{notice}</p>}
      {createdCredentials && <section aria-label="بيانات الحساب الأول لمسؤول تقنية المعلومات" className="rounded-xl border border-emerald-300 bg-emerald-50 p-4 text-sm text-emerald-950">
        <h2 className="font-bold">{createdCredentials.admin.reused_existing ? "تم ربط المسؤول الموجود بالمؤسسة" : "بيانات الدخول الأولية — احفظها وشاركها مع المسؤول"}</h2>
        <p className="mt-2">المؤسسة: <strong>{createdCredentials.organization}</strong></p>
        <p className="mt-1">الصلاحية: <strong>{createdCredentials.admin.role_label}</strong> (من دون أي مشاهد ممنوحة تلقائيًا)</p>
        <dl className="mt-3 grid gap-2 sm:grid-cols-2">
          <div><dt className="text-xs text-emerald-800">البريد المستخدم للدخول</dt><dd className="mt-1 font-mono" dir="ltr">{createdCredentials.admin.email}</dd></div>
          {createdCredentials.password && <div><dt className="text-xs text-emerald-800">كلمة المرور الأولية</dt><dd className="mt-1 break-all font-mono" dir="ltr">{createdCredentials.password}</dd></div>}
        </dl>
        {createdCredentials.admin.reused_existing && <p className="mt-2 text-xs">لم تتغير كلمة مرور الحساب أو صلاحياته.</p>}
      </section>}
      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_340px]">
        <section className="min-w-0 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm" aria-busy={loading}>
          <h2 className="flex items-center gap-2 font-bold text-[#0A2342]"><Building2 size={19} aria-hidden="true"/>المؤسسات المسجلة</h2>
          {loading ? <p role="status" className="py-10 text-center text-sm text-slate-500">جارٍ تحميل حالات المؤسسات…</p> : !error && items.length === 0 ? <p className="py-10 text-center text-sm text-slate-500">لا توجد ملفات مؤسسات بعد.</p> : <div className="mt-4 overflow-x-auto"><table className="w-full whitespace-nowrap text-right text-sm"><caption className="sr-only">الحالة التشغيلية للمؤسسات دون المحتوى</caption>
            <thead className="border-b bg-slate-50 text-xs text-slate-600"><tr>{["المؤسسة", "نطاق المؤسسة", "الحالة", "التقدم"].map(label => <th key={label} scope="col" className="p-3">{label}</th>)}</tr></thead>
            <tbody className="divide-y divide-slate-100">{items.map(item => <tr key={item.id}><td className="p-3 font-semibold">{item.name}<small className="mt-1 block font-normal text-slate-500">{item.sector || "غير محدد"}</small></td><td className="p-3" dir="ltr">{item.tenant_id}</td><td className="p-3">{item.status === "active" ? "مفعلة" : "قيد التهيئة"}</td><td className="p-3">{item.progress}%</td></tr>)}</tbody>
          </table></div>}
        </section>
        {canCreate && <form onSubmit={create} className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="flex items-center gap-2 font-bold text-[#0A2342]"><Plus size={19} aria-hidden="true"/>ملف مؤسسة جديد</h2>
          <p className="text-xs leading-6 text-slate-500">ينشئ هذا النموذج مساحة المؤسسة وحساب أول مسؤول تقنية المعلومات بصلاحيات إدارة مؤسسته، من دون منح أي مشاهد تلقائيًا.</p>
          <fieldset disabled={saving} className="space-y-4">
            <label className="block text-sm font-medium">اسم المؤسسة<input className="mt-2 block w-full rounded-lg border border-slate-300 px-3 py-2" required minLength={2} maxLength={160} value={name} onChange={e => setName(e.target.value)}/></label>
            <label className="block text-sm font-medium">نطاق المؤسسة<input className="mt-2 block w-full rounded-lg border border-slate-300 px-3 py-2" required dir="ltr" minLength={3} maxLength={64} value={tenant} onChange={e => setTenant(e.target.value)}/></label>
            <label className="block text-sm font-medium">القطاع<input className="mt-2 block w-full rounded-lg border border-slate-300 px-3 py-2" maxLength={120} value={sector} onChange={e => setSector(e.target.value)}/></label>
            <div className="border-t border-slate-100 pt-4">
              <h3 className="text-sm font-bold text-[#0A2342]">مسؤول تقنية المعلومات الأول</h3>
              <label className="mt-3 flex items-start gap-2 text-sm font-medium"><input type="checkbox" className="mt-1" checked={reuseExistingAdmin} onChange={e => { setReuseExistingAdmin(e.target.checked); setAdminPassword(""); }}/><span>استخدام حساب مسؤول تقنية المعلومات الموجود في هذا النطاق (لا تغيير لكلمة المرور أو الصلاحيات)</span></label>
              {!reuseExistingAdmin && <label className="mt-3 block text-sm font-medium">الاسم<input className="mt-2 block w-full rounded-lg border border-slate-300 px-3 py-2" required minLength={1} maxLength={200} autoComplete="name" value={adminName} onChange={e => setAdminName(e.target.value)}/></label>}
              <label className="mt-3 block text-sm font-medium">البريد الإلكتروني (اسم الدخول)<input className="mt-2 block w-full rounded-lg border border-slate-300 px-3 py-2" type="email" required minLength={3} maxLength={160} autoComplete="email" dir="ltr" value={adminEmail} onChange={e => setAdminEmail(e.target.value)}/></label>
              {!reuseExistingAdmin && <label className="mt-3 block text-sm font-medium">كلمة المرور الأولية<input className="mt-2 block w-full rounded-lg border border-slate-300 px-3 py-2" type="password" required minLength={8} maxLength={128} autoComplete="new-password" dir="ltr" value={adminPassword} onChange={e => setAdminPassword(e.target.value)}/><span className="mt-1 block text-xs font-normal text-slate-500">8 أحرف على الأقل، وتتضمن حرفًا ورقمًا.</span></label>}
            </div>
            <button className="w-full rounded-lg bg-[#007681] px-4 py-2.5 text-sm font-bold text-white hover:bg-[#00636D] disabled:opacity-50" disabled={saving || loading}>{saving ? "جارٍ إنشاء المؤسسة والحساب…" : "إنشاء المؤسسة وحساب المسؤول"}</button>
          </fieldset>
        </form>}
      </div>
    </div>
  </AppShell>;
}
