import type { Metadata } from "next";
import { OnboardingWorkspace } from "@/components/onboarding";

export const metadata: Metadata = {
  title: "التهيئة الذكية والفهرسة الدلالية | لوحة التحكم — بيان",
  description:
    "تشغيل مسار التهيئة الذكية (9 مراحل) والفهرسة الدلالية في pgvector لقاعدة بيانات المؤسسة.",
};

export default function AdminOnboardingPage() {
  return <OnboardingWorkspace />;
}
