"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { Sparkles } from "lucide-react";
import { fetchCurrentUser } from "@/lib/auth";
import { homeFor } from "@/lib/access";
import { fetchSetupStatus } from "@/lib/setup-api";

export default function HomePage() {
  const router = useRouter();
  useEffect(() => {
    let cancelled = false;
    fetchSetupStatus().then((status) => {
      if (cancelled) return;
      if (status && !status.setup_completed) {
        router.replace("/setup");
        return;
      }
      fetchCurrentUser().then((user) => {
        if (!cancelled) router.replace(user ? homeFor(user) : "/login");
      });
    });
    return () => {
      cancelled = true;
    };
  }, [router]);

  return (
    <main
      dir="rtl"
      className="flex min-h-screen flex-col items-center justify-center gap-4 bg-[#F8FAFC] text-[#0F172A]"
      role="status"
    >
      <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-[#0A2342] text-white shadow-lg shadow-[#0A2342]/15">
        <Sparkles className="h-7 w-7 text-[#46D4DF]" />
      </div>
      <div className="text-center">
        <h1 className="text-xl font-bold text-[#0A2342]">منصة بيان</h1>
        <p className="mt-1 text-sm text-slate-500">جارٍ تجهيز مساحة العمل المناسبة لحسابك…</p>
      </div>
    </main>
  );
}
