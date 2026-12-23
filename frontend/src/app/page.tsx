"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { fetchCurrentUser } from "@/lib/auth";
import { homeFor } from "@/lib/access";

export default function HomePage() {
  const router = useRouter();
  useEffect(() => {
    let cancelled = false;
    fetchCurrentUser().then(user => {
      if (!cancelled) router.replace(user ? homeFor(user) : "/login");
    });
    return () => { cancelled = true; };
  }, [router]);
  return <main dir="rtl" className="flex min-h-screen items-center justify-center bg-slate-50 text-slate-600" role="status">جارٍ فتح مساحة العمل…</main>;
}
