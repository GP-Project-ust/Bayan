import type { Metadata } from "next";
import { OnboardingWorkspace } from "@/components/onboarding";

export const metadata: Metadata = { title: "مصادر المؤسسة ومشاهدها | بيان" };

export default function InstitutionDataPage() {
  return <OnboardingWorkspace />;
}
