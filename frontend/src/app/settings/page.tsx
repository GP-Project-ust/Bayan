import type { Metadata } from "next";
import { InstitutionSettingsHub } from "@/components/admin/InstitutionSettingsHub";

export const metadata: Metadata = {
  title: "الإعدادات | بيان",
  description: "إعدادات المؤسسة والتقارير وقاعدة البيانات والمعرفة والذكاء الاصطناعي والصلاحيات.",
};

export default function SettingsPage() {
  return <InstitutionSettingsHub />;
}
