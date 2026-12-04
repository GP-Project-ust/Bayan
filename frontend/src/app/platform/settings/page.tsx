import type { Metadata } from "next";
import { SettingsWorkspace } from "@/components/settings";

export const metadata: Metadata = {
  title: "إعدادات المنصة | بيان",
  description: "إعدادات نطاق المنصة في بيان: بوابة التهيئة الذكية وحالة النظام ومعلومات التشغيل.",
};

export default function PlatformSettingsPage() {
  return <SettingsWorkspace variant="platform" />;
}
