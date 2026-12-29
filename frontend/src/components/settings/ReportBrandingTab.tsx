"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  CheckCircle2,
  ImagePlus,
  Loader2,
  Palette,
  RotateCcw,
  Save,
  Trash2,
  AlertCircle,
} from "lucide-react";

import { getApiBaseUrl } from "@/lib/chat/sse-client";
import { getStoredToken } from "@/lib/auth-token";

interface ReportBrandingState {
  institution_name: string;
  report_subtitle: string;
  approval_footer: string;
  primary_navy_hex: string;
  accent_teal_hex: string;
  accent_gold_hex: string;
  logo_width_mm: number;
  has_logo: boolean;
  logo_data_url: string | null;
  is_custom: boolean;
}

const DEFAULT_COLORS = {
  primary_navy_hex: "0A2342",
  accent_teal_hex: "007681",
  accent_gold_hex: "D29E2C",
};

const INITIAL_STATE: ReportBrandingState = {
  institution_name: "",
  report_subtitle: "التقرير المؤسسي الرسمي",
  approval_footer: "",
  ...DEFAULT_COLORS,
  logo_width_mm: 18,
  has_logo: false,
  logo_data_url: null,
  is_custom: false,
};

function authHeaders(extra?: Record<string, string>): Record<string, string> {
  const token = getStoredToken();
  return {
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(extra ?? {}),
  };
}

function asColorInput(hex: string, fallback: string): string {
  const clean = (hex || "").replace(/^#/, "").trim();
  return /^[0-9A-Fa-f]{6}$/.test(clean) ? `#${clean}` : `#${fallback}`;
}

export function ReportBrandingTab({ canEdit = true }: { canEdit?: boolean }) {
  const [form, setForm] = useState<ReportBrandingState>(INITIAL_STATE);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [uploadingLogo, setUploadingLogo] = useState(false);
  const [message, setMessage] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const apiBase = getApiBaseUrl().replace(/\/$/, "");

  const loadBranding = useCallback(async () => {
    setLoading(true);
    setMessage(null);
    try {
      const res = await fetch(`${apiBase}/api/v1/reports/branding`, {
        headers: authHeaders(),
        credentials: "include",
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.detail?.message ?? "تعذر تحميل إعدادات تخصيص التقارير.");
      }
      const data = (await res.json()) as ReportBrandingState;
      setForm(data);
    } catch (err) {
      setMessage({
        kind: "err",
        text: err instanceof Error ? err.message : "تعذر تحميل إعدادات تخصيص التقارير.",
      });
    } finally {
      setLoading(false);
    }
  }, [apiBase]);

  useEffect(() => {
    void loadBranding();
  }, [loadBranding]);

  async function handleSave(event: React.FormEvent) {
    event.preventDefault();
    if (!canEdit || saving) return;
    setSaving(true);
    setMessage(null);
    try {
      const res = await fetch(`${apiBase}/api/v1/reports/branding`, {
        method: "PUT",
        headers: authHeaders({ "Content-Type": "application/json" }),
        credentials: "include",
        body: JSON.stringify({
          institution_name: form.institution_name,
          report_subtitle: form.report_subtitle,
          approval_footer: form.approval_footer,
          primary_navy_hex: form.primary_navy_hex.replace(/^#/, ""),
          accent_teal_hex: form.accent_teal_hex.replace(/^#/, ""),
          accent_gold_hex: form.accent_gold_hex.replace(/^#/, ""),
          logo_width_mm: form.logo_width_mm,
        }),
      });
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(body?.detail?.message ?? "تعذر حفظ إعدادات التقرير.");
      }
      setForm(body as ReportBrandingState);
      setMessage({
        kind: "ok",
        text: "تم حفظ ترويسة وتذييل وهوية التقارير بنجاح — ستظهر تلقائياً في تقارير Word وPDF الجديدة.",
      });
    } catch (err) {
      setMessage({
        kind: "err",
        text: err instanceof Error ? err.message : "تعذر حفظ إعدادات التقرير.",
      });
    } finally {
      setSaving(false);
    }
  }

  async function handleLogoChange(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file || !canEdit) return;
    setUploadingLogo(true);
    setMessage(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await fetch(`${apiBase}/api/v1/reports/branding/logo`, {
        method: "POST",
        headers: authHeaders(),
        credentials: "include",
        body: fd,
      });
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(body?.detail?.message ?? "تعذر رفع الشعار.");
      }
      setForm(body as ReportBrandingState);
      setMessage({ kind: "ok", text: "تم رفع شعار المؤسسة بنجاح واعتماده في ترويسة التقارير." });
    } catch (err) {
      setMessage({
        kind: "err",
        text: err instanceof Error ? err.message : "تعذر رفع الشعار.",
      });
    } finally {
      setUploadingLogo(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  async function handleDeleteLogo() {
    if (!canEdit || uploadingLogo) return;
    setUploadingLogo(true);
    setMessage(null);
    try {
      const res = await fetch(`${apiBase}/api/v1/reports/branding/logo`, {
        method: "DELETE",
        headers: authHeaders(),
        credentials: "include",
      });
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(body?.detail?.message ?? "تعذر حذف الشعار.");
      }
      setForm(body as ReportBrandingState);
      setMessage({ kind: "ok", text: "تم حذف الشعار المخصص بنجاح." });
    } catch (err) {
      setMessage({
        kind: "err",
        text: err instanceof Error ? err.message : "تعذر حذف الشعار.",
      });
    } finally {
      setUploadingLogo(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 rounded-2xl border border-slate-200 bg-white p-10 text-sm text-slate-600">
        <Loader2 className="h-4 w-4 animate-spin text-[#007681]" />
        <span>جارٍ تحميل إعدادات تخصيص التقارير...</span>
      </div>
    );
  }

  const navy = asColorInput(form.primary_navy_hex, DEFAULT_COLORS.primary_navy_hex);
  const teal = asColorInput(form.accent_teal_hex, DEFAULT_COLORS.accent_teal_hex);
  const gold = asColorInput(form.accent_gold_hex, DEFAULT_COLORS.accent_gold_hex);

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-12" dir="rtl">
      <form
        onSubmit={(e) => void handleSave(e)}
        className="space-y-5 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm lg:col-span-7"
      >
        <div className="flex items-center justify-between border-b border-slate-100 pb-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#EFFBFC] text-[#007681]">
              <Palette className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-[#0A2342]">تخصيص شكل التقارير الرسمية</h2>
              <p className="text-xs text-slate-500">
                تُطبَّق الترويسة والتذييل والشعار والألوان تلقائياً على جميع تقارير PDF وWord الصادرة من بيان.
              </p>
            </div>
          </div>
        </div>

        {message && (
          <div
            role="status"
            className={`flex items-center gap-2 rounded-xl border px-4 py-3 text-sm ${
              message.kind === "ok"
                ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                : "border-red-200 bg-red-50 text-red-900"
            }`}
          >
            {message.kind === "ok" ? (
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
            ) : (
              <AlertCircle className="h-4 w-4 shrink-0 text-red-600" />
            )}
            <span>{message.text}</span>
          </div>
        )}

        {/* الشعار */}
        <div className="space-y-2">
          <label className="block text-sm font-semibold text-[#0A2342]">شعار المؤسسة</label>
          <div className="flex flex-wrap items-center gap-4 rounded-xl border border-dashed border-slate-300 bg-slate-50/70 p-4">
            <div className="flex h-16 w-16 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-slate-200 bg-white">
              {form.logo_data_url ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={form.logo_data_url}
                  alt="شعار المؤسسة"
                  className="max-h-14 max-w-14 object-contain"
                />
              ) : (
                <ImagePlus className="h-6 w-6 text-slate-400" />
              )}
            </div>
            <div className="flex-1 space-y-2">
              <p className="text-xs text-slate-600">
                ارفع شعاراً بصيغة PNG أو JPG أو WebP (يفضّل خلفية شفافة، بحد أقصى 2 ميجابايت).
              </p>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  onChange={(e) => void handleLogoChange(e)}
                  className="hidden"
                  disabled={!canEdit || uploadingLogo}
                />
                <button
                  type="button"
                  disabled={!canEdit || uploadingLogo}
                  onClick={() => fileInputRef.current?.click()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[#007681] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#00636D] disabled:opacity-50"
                >
                  {uploadingLogo ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <ImagePlus className="h-3.5 w-3.5" />
                  )}
                  <span>{form.has_logo ? "تغيير الشعار" : "رفع الشعار"}</span>
                </button>
                {form.has_logo && (
                  <button
                    type="button"
                    disabled={!canEdit || uploadingLogo}
                    onClick={() => void handleDeleteLogo()}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-white px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-50 disabled:opacity-50"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    <span>حذف الشعار</span>
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>

        {/* الترويسة */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="rb-institution" className="mb-1.5 block text-sm font-semibold text-[#0A2342]">
              اسم المؤسسة في الترويسة
            </label>
            <input
              id="rb-institution"
              type="text"
              required
              maxLength={120}
              disabled={!canEdit}
              value={form.institution_name}
              onChange={(e) => setForm((prev) => ({ ...prev, institution_name: e.target.value }))}
              placeholder="مثال: شركة باجيلا للتجارة والتأجير"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-[#0F172A] focus:border-[#007681] focus:outline-none disabled:bg-slate-100"
            />
          </div>
          <div>
            <label htmlFor="rb-subtitle" className="mb-1.5 block text-sm font-semibold text-[#0A2342]">
              الترويسة الفرعية للتقرير
            </label>
            <input
              id="rb-subtitle"
              type="text"
              maxLength={160}
              disabled={!canEdit}
              value={form.report_subtitle}
              onChange={(e) => setForm((prev) => ({ ...prev, report_subtitle: e.target.value }))}
              placeholder="مثال: الإدارة المالية — التقرير التحليلي الرسمي"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-[#0F172A] focus:border-[#007681] focus:outline-none disabled:bg-slate-100"
            />
          </div>
        </div>

        {/* التذييل */}
        <div>
          <label htmlFor="rb-footer" className="mb-1.5 block text-sm font-semibold text-[#0A2342]">
            نص التذييل والاعتماد أسفل الصفحات
          </label>
          <input
            id="rb-footer"
            type="text"
            maxLength={220}
            disabled={!canEdit}
            value={form.approval_footer}
            onChange={(e) => setForm((prev) => ({ ...prev, approval_footer: e.target.value }))}
            placeholder="مثال: صادر عن شركة باجيلا — للاستخدام الإداري المعتمد"
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-[#0F172A] focus:border-[#007681] focus:outline-none disabled:bg-slate-100"
          />
        </div>

        {/* الألوان وعرض الشعار */}
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          <div>
            <label htmlFor="rb-navy" className="mb-1 block text-xs font-semibold text-slate-700">
              اللون الرئيسي
            </label>
            <input
              id="rb-navy"
              type="color"
              disabled={!canEdit}
              value={navy}
              onChange={(e) =>
                setForm((prev) => ({ ...prev, primary_navy_hex: e.target.value.replace(/^#/, "") }))
              }
              className="h-9 w-full cursor-pointer rounded-lg border border-slate-300 bg-white p-1"
            />
          </div>
          <div>
            <label htmlFor="rb-teal" className="mb-1 block text-xs font-semibold text-slate-700">
              اللون الثانوي
            </label>
            <input
              id="rb-teal"
              type="color"
              disabled={!canEdit}
              value={teal}
              onChange={(e) =>
                setForm((prev) => ({ ...prev, accent_teal_hex: e.target.value.replace(/^#/, "") }))
              }
              className="h-9 w-full cursor-pointer rounded-lg border border-slate-300 bg-white p-1"
            />
          </div>
          <div>
            <label htmlFor="rb-gold" className="mb-1 block text-xs font-semibold text-slate-700">
              اللون الذهبي
            </label>
            <input
              id="rb-gold"
              type="color"
              disabled={!canEdit}
              value={gold}
              onChange={(e) =>
                setForm((prev) => ({ ...prev, accent_gold_hex: e.target.value.replace(/^#/, "") }))
              }
              className="h-9 w-full cursor-pointer rounded-lg border border-slate-300 bg-white p-1"
            />
          </div>
          <div>
            <label htmlFor="rb-logo-w" className="mb-1 block text-xs font-semibold text-slate-700">
              حجم الشعار ({Math.round(form.logo_width_mm)} مم)
            </label>
            <input
              id="rb-logo-w"
              type="range"
              min={10}
              max={36}
              step={1}
              disabled={!canEdit}
              value={form.logo_width_mm}
              onChange={(e) => setForm((prev) => ({ ...prev, logo_width_mm: Number(e.target.value) }))}
              className="mt-2 w-full accent-[#007681]"
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
          <button
            type="button"
            disabled={!canEdit}
            onClick={() => setForm((prev) => ({ ...prev, ...DEFAULT_COLORS, logo_width_mm: 18 }))}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            <span>استعادة الألوان الافتراضية</span>
          </button>
          <button
            type="submit"
            disabled={!canEdit || saving}
            className="inline-flex items-center gap-2 rounded-lg bg-[#0A2342] px-5 py-2 text-sm font-semibold text-white shadow-sm hover:bg-[#13355F] disabled:opacity-50"
          >
            {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
            <span>حفظ تخصيص التقرير</span>
          </button>
        </div>
      </form>

      {/* معاينة حية لشكل الصفحة */}
      <aside className="rounded-2xl border border-slate-200 bg-slate-50/80 p-5 shadow-sm lg:col-span-5">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="text-sm font-bold text-[#0A2342]">معاينة حية لصفحة التقرير</h3>
          <span className="rounded-full bg-white px-2.5 py-0.5 text-[11px] font-medium text-slate-500 shadow-sm">
            A4 — PDF / Word
          </span>
        </div>

        <div className="flex min-h-[420px] flex-col justify-between rounded-xl border border-slate-200 bg-white p-5 shadow-md">
          <div>
            {/* ترويسة المعاينة */}
            <div className="flex items-center justify-between gap-3 pb-3">
              <div className="flex items-center gap-2.5">
                {form.logo_data_url && (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={form.logo_data_url}
                    alt="معاينة الشعار"
                    style={{ width: `${Math.min(56, Math.max(24, form.logo_width_mm * 1.8))}px` }}
                    className="h-auto object-contain"
                  />
                )}
                <div>
                  <div className="text-sm font-bold" style={{ color: navy }}>
                    {form.institution_name || "اسم المؤسسة"}
                  </div>
                  <div className="text-[11px] font-medium text-slate-500">
                    {form.report_subtitle || "التقرير المؤسسي الرسمي"}
                  </div>
                </div>
              </div>
              <div className="text-left text-[10px] font-semibold" style={{ color: gold }}>
                REF: 8A4F1C2D
              </div>
            </div>

            <div className="h-[3px] w-full rounded-full" style={{ backgroundColor: teal }} />
            <div className="mt-0.5 h-[1px] w-full" style={{ backgroundColor: gold }} />

            {/* محتوى تجريبي للمعاينة */}
            <div className="mt-5 space-y-3">
              <div className="text-sm font-bold" style={{ color: navy }}>
                تقرير أفضل 10 عملاء حسب إجمالي المدفوعات
              </div>
              <div className="overflow-hidden rounded-lg border border-slate-200 text-[11px]">
                <div
                  className="grid grid-cols-3 px-3 py-1.5 font-semibold text-white"
                  style={{ backgroundColor: teal }}
                >
                  <span>العميل</span>
                  <span>عدد العمليات</span>
                  <span>الإجمالي</span>
                </div>
                <div className="grid grid-cols-3 bg-white px-3 py-1.5 text-slate-700">
                  <span>KARL SEAL</span>
                  <span>45</span>
                  <span>221.55</span>
                </div>
                <div className="grid grid-cols-3 bg-slate-50 px-3 py-1.5 text-slate-700">
                  <span>ELEANOR HUNT</span>
                  <span>46</span>
                  <span>216.54</span>
                </div>
              </div>
            </div>
          </div>

          {/* تذييل المعاينة */}
          <div className="mt-6 flex items-center justify-between border-t border-slate-200 pt-2.5 text-[10px] text-slate-500">
            <span className="truncate">{form.approval_footer || "تذييل الاعتماد الرسمي"}</span>
            <span className="shrink-0">صفحة 1 من 1</span>
          </div>
        </div>
      </aside>
    </div>
  );
}
