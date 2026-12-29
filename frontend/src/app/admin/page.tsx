"use client";

import { Suspense, useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";

function AdminRedirectInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const tab = searchParams.get("tab");

  useEffect(() => {
    const target = tab ? `/settings?tab=${encodeURIComponent(tab)}` : "/settings";
    router.replace(target);
  }, [router, tab]);

  return null;
}

export default function AdminControlPanelRedirectPage() {
  return (
    <Suspense fallback={null}>
      <AdminRedirectInner />
    </Suspense>
  );
}
