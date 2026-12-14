import Link from "next/link";

/** صفحة 404 عامة — عربية بسيطة مع أقصر طريق للعودة. */
export default function NotFound() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-50 p-6" dir="rtl">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-8 text-center shadow-sm">
        <p className="text-5xl font-black text-[#007681]" dir="ltr">404</p>
        <h1 className="mt-3 text-lg font-bold text-[#0A2342]">الصفحة غير موجودة</h1>
        <p className="mt-2 text-sm leading-6 text-slate-600">
          الرابط الذي فتحته غير موجود في منصة بيان — ربما تغيّر أو حُذف.
        </p>
        <div className="mt-6 flex flex-wrap items-center justify-center gap-2.5">
          <Link
            href="/chat"
            className="rounded-xl bg-[#007681] px-5 py-2.5 text-sm font-bold text-white shadow-sm hover:bg-[#00636D]"
          >
            العودة إلى المحادثة
          </Link>
          <Link
            href="/settings"
            className="rounded-xl border border-slate-300 bg-white px-5 py-2.5 text-sm font-semibold text-[#0A2342] shadow-sm hover:bg-slate-50"
          >
            الإعدادات
          </Link>
        </div>
      </div>
    </main>
  );
}
