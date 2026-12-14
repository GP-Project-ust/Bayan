import type { Metadata } from "next";
import { DocumentsSettingsTab } from "@/components/settings";
import { AppShell } from "@/components/layout";

export const metadata: Metadata = {
  title: "المصادر والمراجع | بيان",
  description: "مكتبة المستندات واللوائح المفهرسة في معرفة المؤسسة — عرض ورفع وحذف.",
};

export default function SourcesPage() {
  return (
    <AppShell mode="chat" layoutClassName="feature-layout" workspaceClassName="feature-workspace">
      <div className="space-y-5 p-6" dir="rtl">
        <header>
          <h1 className="text-xl font-bold text-[#0A2342]">المصادر والمراجع</h1>
          <p className="mt-1 text-sm text-slate-600">
            مكتبة المستندات واللوائح المفهرسة دلالياً في معرفة المؤسسة —
            تُدار من الخادم مباشرة ويجيب عنها وكيل الاسترجاع في المحادثة.
          </p>
        </header>
        <DocumentsSettingsTab />
      </div>
    </AppShell>
  );
}
