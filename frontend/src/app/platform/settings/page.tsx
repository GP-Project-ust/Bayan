import type { Metadata } from "next";
import { OnboardingAuthGate } from "@/components/onboarding";
import { SettingsWorkspace } from "@/components/settings";

export const metadata: Metadata = {
  title: "إعدادات المنصة | بيان",
  description: "إعدادات نطاق المنصة في بيان: بوابة التهيئة الذكية وحالة النظام ومعلومات التشغيل.",
};

export default function PlatformSettingsPage() {
  return (
    <OnboardingAuthGate nextPath="/platform/settings">
      <SettingsWorkspace variant="platform" />
    </OnboardingAuthGate>
  );
}
