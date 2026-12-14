import type { Metadata } from "next";
import { ProfileWorkspace } from "@/components/profile/ProfileWorkspace";

export const metadata: Metadata = {
  title: "الملف الشخصي | بيان",
  description: "بيانات حسابك في بيان وتغيير كلمة المرور.",
};

export default function ProfilePage() {
  return <ProfileWorkspace />;
}
