import type { Metadata } from "next";
import { OnboardingAuthGate } from "@/components/onboarding";
import { PlatformDashboard } from "@/components/onboarding/PlatformDashboard";

export const metadata: Metadata = {
  title: "منصة بيان | متابعة الخدمة",
  description: "متابعة مساحات المؤسسات وتهيئتها على منصة بيان.",
};

export default function PlatformPage() {
  return (
    <OnboardingAuthGate nextPath="/platform">
      <PlatformDashboard />
    </OnboardingAuthGate>
  );
}
