"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

export default function SettingsDataRedirectPage() {
  const router = useRouter();
  useEffect(() => {
    router.replace("/admin?tab=database");
  }, [router]);
  return null;
}
