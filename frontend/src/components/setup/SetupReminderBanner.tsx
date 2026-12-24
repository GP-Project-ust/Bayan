"use client";

/** بطاقة إرشاد علوية مبسطة تظهر للمالك/المسؤول في /chat عند تأجيل إعداد الذكاء أو القاعدة. */

import { useEffect, useState } from "react";
import Link from "next/link";
import { getStoredUser } from "@/lib/auth";
import { fetchSetupStatus, SetupStatus } from "@/lib/setup-api";

export function SetupReminderBanner() {
  const [status, setStatus] = useState<SetupStatus | null>(null);
  const [dismissed, setDismissed] = useState(false);

  useEffect(() => {
    const user = getStoredUser();
    const isAdmin = Boolean(
      user?.roles?.some((r) => r === "owner" || r === "admin")
    );
    if (!isAdmin) return;
    let cancelled = false;
    fetchSetupStatus().then((st) => {
      if (!cancelled) setStatus(st);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  if (dismissed || !status) return null;
  const missing: string[] = [];
  if (!status.ai_configured) missing.push("مزود الذكاء الاصطناعي");
  if (!status.db_configured) missing.push("قاعدة بيانات المؤسسة");
  if (missing.length === 0) return null;

  return (
    <div
      dir="rtl"
      className="flex items-center justify-between gap-3 border-b border-amber-200 bg-amber-50 px-4 py-2 text-xs text-amber-900"
    >
      <div>
        <strong>إكمال إعداد المنصة:</strong> لم يُضبط بعد {missing.join(" و")}.{" "}
        <Link href="/settings" className="font-semibold underline">
          افتح الإعدادات للإكمال
        </Link>
      </div>
      <button
        type="button"
        onClick={() => setDismissed(true)}
        className="rounded px-2 py-0.5 text-amber-800 hover:bg-amber-100"
      >
        إخفاء
      </button>
    </div>
  );
}
