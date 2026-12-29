"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  Activity,
  Bot,
  Building2,
  CheckCircle2,
  Cpu,
  Database,
  FileText,
  LayoutDashboard,
  LogOut,
  Menu,
  MessageSquare,
  Palette,
  Settings,
  Sparkles,
  UserCircle2,
  Users,
  X,
} from "lucide-react";

import { fetchCurrentUser, signOutAndRedirect, type AuthPrincipal } from "@/lib/auth";
import { isInstitutionAdmin } from "@/lib/access";
import { errorText } from "@/lib/institution/admin";
import { fetchSetupStatus, saveInstitution, type SetupStatus } from "@/lib/setup-api";
import { UsersPermissionsPanel } from "@/components/admin/UsersPermissionsPanel";
import { DatabaseSettingsPanel } from "@/components/admin/DatabaseSettingsPanel";
import { DocumentsSettingsTab } from "@/components/settings/DocumentsSettingsTab";
import { AiProviderTab } from "@/components/settings/AiProviderTab";
import { AgentInstructionsTab } from "@/components/settings/AgentInstructionsTab";
import { ReportBrandingTab } from "@/components/settings/ReportBrandingTab";
import { AuditPanel } from "@/components/institution/AuditPanel";

export type SettingsTabId =
  | "overview"
  | "branding"
  | "database"
  | "documents"
  | "ai"
  | "instructions"
  | "users"
  | "audit";

type NavItem = {
  id: SettingsTabId;
  label: string;
  icon: typeof LayoutDashboard;
};

type NavGroup = {
  title: string;
  items: NavItem[];
};

const NAV_GROUPS: NavGroup[] = [
  {
    title: "البداية والهوية",
    items: [
      { id: "overview", label: "نظرة عامة", icon: LayoutDashboard },
      { id: "branding", label: "هوية المؤسسة والتقارير", icon: Palette },
    ],
  },
  {
    title: "البيانات والمعرفة",
    items: [
      { id: "database", label: "قاعدة البيانات", icon: Database },
      { id: "documents", label: "قاعدة المعرفة واللوائح", icon: FileText },
    ],
  },
  {
    title: "الذكاء والحوكمة",
    items: [
      { id: "ai", label: "مزود الذكاء الاصطناعي", icon: Cpu },
      { id: "instructions", label: "تعليمات الوكلاء", icon: Bot },
      { id: "users", label: "المستخدمون والصلاحيات", icon: Users },
      { id: "audit", label: "سجل التدقيق", icon: Activity },
    ],
  },
];

const ALL_TABS: SettingsTabId[] = NAV_GROUPS.flatMap((group) =>
  group.items.map((item) => item.id),
);

function normalizeTab(raw: string | null): SettingsTabId {
  if (!raw) return "overview";
  if (raw === "report-branding") return "branding";
  return ALL_TABS.includes(raw as SettingsTabId) ? (raw as SettingsTabId) : "overview";
}

function InstitutionSettingsHubInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const initialTab = searchParams.get("tab");
  const [activeTab, setActiveTab] = useState<SettingsTabId>(normalizeTab(initialTab));
  const [user, setUser] = useState<AuthPrincipal | null>(null);
  const [setupStatus, setSetupStatus] = useState<SetupStatus | null>(null);
  const [checking, setChecking] = useState(true);
  const [mobileOpen, setMobileOpen] = useState(false);

  // بيانات هوية المؤسسة (داخل تبويب هوية المؤسسة والتقارير)
  const [instName, setInstName] = useState("");
  const [instDesc, setInstDesc] = useState("");
  const [instSaving, setInstSaving] = useState(false);
  const [instNotice, setInstNotice] = useState("");

  useEffect(() => {
    setActiveTab(normalizeTab(initialTab));
  }, [initialTab]);

  useEffect(() => {
    let cancelled = false;
    Promise.all([fetchCurrentUser(), fetchSetupStatus()]).then(([principal, st]) => {
      if (cancelled) return;
      if (st && !st.setup_completed) {
        router.replace("/setup");
        return;
      }
      if (!principal) {
        router.replace("/login?next=/settings");
        return;
      }
      if (!isInstitutionAdmin(principal)) {
        router.replace("/chat");
        return;
      }
      setUser(principal);
      setSetupStatus(st);
      if (st) {
        setInstName(st.institution_name || "");
        setInstDesc(st.institution_description || "");
      }
      setChecking(false);
    });
    return () => {
      cancelled = true;
    };
  }, [router]);

  const selectTab = (tab: SettingsTabId) => {
    setActiveTab(tab);
    setMobileOpen(false);
    const url = tab === "overview" ? "/settings" : `/settings?tab=${tab}`;
    window.history.replaceState(null, "", url);
  };

  const handleSaveInstitution = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!setupStatus) return;
    setInstSaving(true);
    setInstNotice("");
    try {
      const res = await saveInstitution({
        institution_name: instName.trim(),
        institution_type: setupStatus.institution_type || "university",
        institution_logo_url: setupStatus.institution_logo_url || "",
        institution_description: instDesc.trim(),
      });
      setSetupStatus(res.status);
      setInstNotice("تم تحديث بيانات المؤسسة بنجاح.");
    } catch {
      setInstNotice("تعذر حفظ بيانات المؤسسة.");
    } finally {
      setInstSaving(false);
    }
  };

  if (checking || !user) {
    return (
      <main
        dir="rtl"
        className="flex min-h-screen items-center justify-center bg-[#F8FAFC] text-sm text-slate-500"
      >
        جارٍ التحقق من صلاحيات الإعدادات…
      </main>
    );
  }

  return (
    <div dir="rtl" className="flex min-h-screen bg-[#F8FAFC] text-[#0F172A]">
      {/* خلفية الموبايل */}
      {mobileOpen && (
        <div
          className="fixed inset-0 z-30 bg-slate-900/50 lg:hidden"
          onClick={() => setMobileOpen(false)}
        />
      )}

      {/* الشريط الجانبي الموحد للإعدادات */}
      <aside
        className={`fixed inset-y-0 right-0 z-40 flex w-72 flex-col justify-between bg-[#0A2342] text-white transition-transform lg:static lg:translate-x-0 ${
          mobileOpen ? "translate-x-0" : "translate-x-full"
        }`}
      >
        <div className="flex flex-col overflow-y-auto p-5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-white/10 ring-1 ring-white/20">
                <Sparkles className="h-5 w-5 text-[#46D4DF]" />
              </div>
              <div className="min-w-0">
                <div className="truncate text-base font-bold">
                  {setupStatus?.institution_name || "منصة بيان"}
                </div>
                <div className="flex items-center gap-1 text-[11px] text-[#46D4DF]">
                  <Settings className="h-3 w-3" />
                  الإعدادات وإدارة المؤسسة
                </div>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setMobileOpen(false)}
              className="rounded-lg p-1 text-slate-300 hover:bg-white/10 lg:hidden"
              aria-label="إغلاق القائمة"
            >
              <X className="h-5 w-5" />
            </button>
          </div>

          {/* زر العودة السريعة للمحادثة */}
          <Link
            href="/chat"
            className="mt-5 flex items-center justify-center gap-2 rounded-xl bg-[#007681] px-4 py-2.5 text-xs font-bold text-white shadow-sm transition hover:bg-[#008B96]"
          >
            <MessageSquare className="h-4 w-4" />
            العودة إلى المحادثة الذكية
          </Link>

          {/* أقسام الإعدادات المرتبة في 3 مجموعات واضحة */}
          <nav className="mt-6 space-y-5" aria-label="أقسام الإعدادات">
            {NAV_GROUPS.map((group) => (
              <div key={group.title}>
                <div className="mb-1.5 px-3 text-[11px] font-bold tracking-wide text-slate-400">
                  {group.title}
                </div>
                <div className="space-y-1">
                  {group.items.map((item) => {
                    const Icon = item.icon;
                    const active = activeTab === item.id;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => selectTab(item.id)}
                        className={`flex w-full items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm font-medium transition ${
                          active
                            ? "bg-white/15 font-bold text-white ring-1 ring-white/20"
                            : "text-slate-300 hover:bg-white/8 hover:text-white"
                        }`}
                      >
                        <Icon className={`h-4 w-4 shrink-0 ${active ? "text-[#46D4DF]" : "text-slate-400"}`} />
                        <span className="truncate">{item.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
          </nav>
        </div>

        {/* تذييل الشريط الجانبي */}
        <div className="space-y-2 border-t border-white/10 p-4">
          <Link
            href="/profile"
            className="flex items-center gap-2.5 rounded-xl px-3 py-2 text-xs font-medium text-slate-200 hover:bg-white/10"
          >
            <UserCircle2 className="h-4 w-4 text-[#46D4DF]" />
            <div className="min-w-0">
              <div className="truncate font-semibold text-white">{user.display_name}</div>
              <div className="text-[10px] text-slate-400">الملف الشخصي وكلمة المرور</div>
            </div>
          </Link>
          <button
            type="button"
            onClick={() => signOutAndRedirect()}
            className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-xs font-semibold text-rose-300 hover:bg-rose-500/10"
          >
            <LogOut className="h-4 w-4" />
            تسجيل الخروج
          </button>
        </div>
      </aside>

      {/* المحتوى الرئيسي */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* شريط علوي للموبايل */}
        <header className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 lg:hidden">
          <button
            type="button"
            onClick={() => setMobileOpen(true)}
            className="rounded-lg border border-slate-200 p-2 text-slate-700"
            aria-label="فتح القائمة"
          >
            <Menu className="h-5 w-5" />
          </button>
          <span className="text-sm font-bold text-[#0A2342]">إعدادات بيان</span>
          <Link
            href="/chat"
            className="rounded-lg bg-[#007681] px-3 py-1.5 text-xs font-bold text-white"
          >
            المحادثة
          </Link>
        </header>

        <main className="mx-auto w-full max-w-6xl flex-1 p-5 sm:p-8">
          {/* 1. نظرة عامة */}
          {activeTab === "overview" && (
            <div className="space-y-6">
              <div>
                <h1 className="text-2xl font-bold text-[#0A2342]">
                  أهلاً {user.display_name} — إعدادات {setupStatus?.institution_name || "المؤسسة"}
                </h1>
                <p className="mt-1 text-sm text-slate-500">
                  مركز موحّد لتهيئة هوية المؤسسة والتقارير، مصادر البيانات واللوائح، الذكاء الاصطناعي، والصلاحيات.
                </p>
              </div>

              {/* 4 بطاقات أساسية تعكس حالة الإعداد الفعلي */}
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
                <button
                  type="button"
                  onClick={() => selectTab("database")}
                  className="rounded-2xl border border-slate-200 bg-white p-5 text-right shadow-sm transition hover:border-[#007681]"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-slate-500">قاعدة البيانات</span>
                    <Database className="h-5 w-5 text-[#007681]" />
                  </div>
                  <div
                    className={`mt-2 text-base font-bold ${
                      setupStatus?.db_configured ? "text-emerald-700" : "text-amber-600"
                    }`}
                  >
                    {setupStatus?.db_configured
                      ? setupStatus.db_name || "مربوطة"
                      : "غير مربوطة بعد"}
                  </div>
                  <div className="mt-1 text-xs text-slate-400">الاتصال والفهرسة الذكية</div>
                </button>

                <button
                  type="button"
                  onClick={() => selectTab("documents")}
                  className="rounded-2xl border border-slate-200 bg-white p-5 text-right shadow-sm transition hover:border-[#007681]"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-slate-500">قاعدة المعرفة واللوائح</span>
                    <FileText className="h-5 w-5 text-[#007681]" />
                  </div>
                  <div className="mt-2 text-base font-bold text-[#0A2342]">رفع اللوائح والمستندات</div>
                  <div className="mt-1 text-xs text-slate-400">PDF عربي مع OCR تلقائي</div>
                </button>

                <button
                  type="button"
                  onClick={() => selectTab("ai")}
                  className="rounded-2xl border border-slate-200 bg-white p-5 text-right shadow-sm transition hover:border-[#007681]"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-slate-500">الذكاء الاصطناعي</span>
                    <Cpu className="h-5 w-5 text-[#007681]" />
                  </div>
                  <div
                    className={`mt-2 text-base font-bold ${
                      setupStatus?.ai_configured ? "text-emerald-700" : "text-amber-600"
                    }`}
                  >
                    {setupStatus?.ai_configured ? "متصل ومهيأ" : "يحتاج إعداداً"}
                  </div>
                  <div className="mt-1 text-xs text-slate-400">تعديل المزود واختبار الاتصال</div>
                </button>

                <button
                  type="button"
                  onClick={() => selectTab("branding")}
                  className="rounded-2xl border border-slate-200 bg-white p-5 text-right shadow-sm transition hover:border-[#007681]"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-slate-500">هوية المؤسسة والتقارير</span>
                    <Palette className="h-5 w-5 text-[#007681]" />
                  </div>
                  <div className="mt-2 text-base font-bold text-[#0A2342]">الشعار والترويسة والتذييل</div>
                  <div className="mt-1 text-xs text-slate-400">تخصيص شكل تقارير PDF وWord</div>
                </button>
              </div>

              {/* اختصارات الحوكمة والتخصيص */}
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <button
                  type="button"
                  onClick={() => selectTab("instructions")}
                  className="flex items-start gap-3 rounded-2xl border border-slate-200 bg-white p-4 text-right shadow-sm transition hover:border-[#007681]"
                >
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#EFFBFC] text-[#007681]">
                    <Bot className="h-5 w-5" />
                  </div>
                  <div>
                    <div className="text-sm font-bold text-[#0A2342]">تعليمات الوكلاء</div>
                    <div className="mt-0.5 text-xs text-slate-500">ضبط سلوك وكلاء التحليل وSQL واللوائح</div>
                  </div>
                </button>

                <button
                  type="button"
                  onClick={() => selectTab("users")}
                  className="flex items-start gap-3 rounded-2xl border border-slate-200 bg-white p-4 text-right shadow-sm transition hover:border-[#007681]"
                >
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#EFFBFC] text-[#007681]">
                    <Users className="h-5 w-5" />
                  </div>
                  <div>
                    <div className="text-sm font-bold text-[#0A2342]">المستخدمون والصلاحيات</div>
                    <div className="mt-0.5 text-xs text-slate-500">إدارة الحسابات ونطاق الوصول للبيانات</div>
                  </div>
                </button>

                <button
                  type="button"
                  onClick={() => selectTab("audit")}
                  className="flex items-start gap-3 rounded-2xl border border-slate-200 bg-white p-4 text-right shadow-sm transition hover:border-[#007681]"
                >
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#EFFBFC] text-[#007681]">
                    <Activity className="h-5 w-5" />
                  </div>
                  <div>
                    <div className="text-sm font-bold text-[#0A2342]">سجل التدقيق</div>
                    <div className="mt-0.5 text-xs text-slate-500">متابعة العمليات الإدارية والاستعلامات</div>
                  </div>
                </button>
              </div>
            </div>
          )}

          {/* 2. هوية المؤسسة والتقارير (بيانات المؤسسة + تخصيص التقارير معاً) */}
          {activeTab === "branding" && (
            <div className="space-y-6">
              <form
                onSubmit={handleSaveInstitution}
                className="space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm"
              >
                <div className="flex items-center gap-2 text-base font-bold text-[#0A2342]">
                  <Building2 className="h-5 w-5 text-[#007681]" />
                  بيانات المؤسسة الأساسية
                </div>
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">اسم المؤسسة</label>
                    <input
                      type="text"
                      required
                      value={instName}
                      onChange={(e) => setInstName(e.target.value)}
                      className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2 text-sm text-[#0F172A] focus:border-[#007681] focus:bg-white focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">وصف مختصر</label>
                    <input
                      type="text"
                      value={instDesc}
                      onChange={(e) => setInstDesc(e.target.value)}
                      className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2 text-sm text-[#0F172A] focus:border-[#007681] focus:bg-white focus:outline-none"
                    />
                  </div>
                </div>
                <div className="flex items-center justify-between gap-3">
                  {instNotice ? (
                    <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-emerald-700">
                      <CheckCircle2 className="h-4 w-4" />
                      {instNotice}
                    </span>
                  ) : (
                    <span />
                  )}
                  <button
                    type="submit"
                    disabled={instSaving}
                    className="rounded-xl bg-[#007681] px-4 py-2 text-xs font-bold text-white hover:bg-[#00636D] disabled:opacity-60"
                  >
                    {instSaving ? "جارٍ الحفظ..." : "حفظ بيانات المؤسسة"}
                  </button>
                </div>
              </form>

              <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
                <ReportBrandingTab canEdit={true} />
              </div>
            </div>
          )}

          {/* 3. قاعدة البيانات */}
          {activeTab === "database" && <DatabaseSettingsPanel />}

          {/* 4. قاعدة المعرفة واللوائح */}
          {activeTab === "documents" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <DocumentsSettingsTab />
            </div>
          )}

          {/* 5. مزود الذكاء الاصطناعي */}
          {activeTab === "ai" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <AiProviderTab />
            </div>
          )}

          {/* 6. تعليمات الوكلاء */}
          {activeTab === "instructions" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <AgentInstructionsTab />
            </div>
          )}

          {/* 7. المستخدمون والصلاحيات */}
          {activeTab === "users" && <UsersPermissionsPanel currentUser={user} />}

          {/* 8. سجل التدقيق */}
          {activeTab === "audit" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <AuditPanel report={errorText} />
            </div>
          )}
        </main>
      </div>
    </div>
  );
}

export function InstitutionSettingsHub() {
  return (
    <Suspense
      fallback={
        <main
          dir="rtl"
          className="flex min-h-screen items-center justify-center bg-[#F8FAFC] text-sm text-slate-500"
        >
          جارٍ تحميل الإعدادات…
        </main>
      }
    >
      <InstitutionSettingsHubInner />
    </Suspense>
  );
}
