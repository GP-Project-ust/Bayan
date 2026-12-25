"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

export default function SettingsAuditRedirectPage() {
  const router = useRouter();
  useEffect(() => {
    router.replace("/admin?tab=audit");
  }, [router]);
  return null;
}
