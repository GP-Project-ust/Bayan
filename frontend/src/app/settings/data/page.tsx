"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

export default function SettingsDataRedirectPage() {
  const router = useRouter();
  useEffect(() => {
    router.replace("/admin/onboarding");
  }, [router]);
  return null;
}
