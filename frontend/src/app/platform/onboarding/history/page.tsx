"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, History, RefreshCw } from "lucide-react";

import { AppShell } from "@/components/layout";
import { OnboardingAuthGate } from "@/components/onboarding";
import { onboardingApi } from "@/lib/onboarding-api";
import { SMART_ONBOARDING_SETTINGS_ENTRY } from "@/lib/settings-navigation";
import type { OrganizationSummary } from "@/types/onboarding";

export default function OnboardingHistoryPage() {
  const [items, setItems] = useState<OrganizationSummary[]>([]);
  const [error, setError] = useState<string | null>(null);

  const loadHistory = async () => {
    setError(null);
    try {
      setItems(await onboardingApi.listOrganizations(true));
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر تحميل سجل التهيئة.");
    }
  };

  useEffect(() => {
    void loadHistory();
  }, []);

  return (
    <OnboardingAuthGate nextPath="/platform/onboarding/history">
    <AppShell mode="admin" layoutClassName="feature-layout" workspaceClassName="feature-workspace">
      <div className="space-y-4 p-6 text-[#0F172A]" dir="rtl">
        <header className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <h1 className="text-xl font-bold text-[#0A2342]">سجل تشغيلات وأرشيف التهيئة الذكية</h1>
            <p className="mt-1 text-sm text-slate-600">
              عرض تاريخ المؤسسات المهيّأة والمفعّلة والمؤرشفة
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Link
              href={SMART_ONBOARDING_SETTINGS_ENTRY.backFromOnboarding}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-[#0A2342] shadow-sm hover:bg-slate-50"
            >
              <ArrowRight className="h-3.5 w-3.5" />
              <span>رجوع إلى الإعدادات</span>
            </Link>
            <Link
              href={SMART_ONBOARDING_SETTINGS_ENTRY.backFromOnboardingHistory}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-[#0A2342] shadow-sm hover:bg-slate-50"
            >
              <ArrowRight className="h-3.5 w-3.5" />
              <span>العودة لمسار التهيئة</span>
            </Link>
            <button
              type="button"
              onClick={() => void loadHistory()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#007681]/35 bg-[#EFFBFC] px-3 py-1.5 text-xs font-semibold text-[#004D54] hover:bg-[#CBF4F7]"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>تحديث</span>
            </button>
          </div>
        </header>
        {error && (
          <div className="rounded-xl border border-rose-300 bg-rose-50 p-3 text-xs font-medium text-rose-900">
            {error}
          </div>
        )}
        <div className="rounded-2xl border border-[#E2E8F0] bg-white p-4 shadow-sm">
          <h2 className="mb-3 flex items-center gap-2 text-sm font-bold text-[#0A2342]">
            <History className="h-4 w-4 text-[#007681]" />
            <span>جميع ملفات التهيئة ({items.length})</span>
          </h2>
          <div className="overflow-x-auto">
            <table className="w-full text-right text-xs">
              <thead className="border-b border-slate-200 bg-[#F1F5F9] text-[#0A2342]">
                <tr>
                  <th className="px-3 py-2 font-semibold">المؤسسة</th>
                  <th className="px-3 py-2 font-semibold">القطاع</th>
                  <th className="px-3 py-2 font-semibold">الحالة</th>
                  <th className="px-3 py-2 font-semibold">المرحلة</th>
                  <th className="px-3 py-2 font-semibold">الإنجاز</th>
                  <th className="px-3 py-2 font-semibold">الأرشفة</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200">
                {items.map((item) => (
                  <tr key={item.id} className="hover:bg-[#F8FAFC]">
                    <td className="px-3 py-2.5 font-semibold text-[#0A2342]">{item.name}</td>
                    <td className="px-3 py-2.5 text-slate-700">{item.sector || "—"}</td>
                    <td className="px-3 py-2.5 font-medium text-[#00636D]">{item.status}</td>
                    <td className="px-3 py-2.5 text-slate-700">{item.current_phase}</td>
                    <td className="px-3 py-2.5 num font-medium text-[#0F172A]">{item.progress}%</td>
                    <td className="px-3 py-2.5 text-slate-600">{item.archived_at ? "مؤرشف" : "نشط"}</td>
                  </tr>
                ))}
                {items.length === 0 && (
                  <tr>
                    <td colSpan={6} className="py-6 text-center text-slate-600">
                      لا توجد سجلات محفوظة حالياً.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </AppShell>
    </OnboardingAuthGate>
  );
}
