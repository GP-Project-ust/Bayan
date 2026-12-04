import type { Metadata } from "next";
import { SettingsWorkspace } from "@/components/settings";

export const metadata: Metadata = {
  title: "الإعدادات | بيان",
  description: "مركز إعدادات بيان: بوابة التهيئة الذكية، حالة النظام الحية، ومعلومات الواجهة.",
};

export default function SettingsPage() {
  return <SettingsWorkspace variant="organization" />;
}
