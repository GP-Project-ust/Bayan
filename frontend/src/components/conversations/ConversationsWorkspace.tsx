"use client";

/**
 * سجل المحادثات السابقة — محادثات المستخدم الفعلية من المتصفح.
 * فتح محادثة يذهب إلى /chat?c=<id> لمتابعتها من حيث توقفت، والحذف
 * يزيلها نهائياً من السجل المحلي. لا قوائم وهمية إطلاقاً.
 */

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ArrowRight,
  ChevronLeft,
  MessageSquare,
  PlusCircle,
  RefreshCw,
  Trash2,
} from "lucide-react";

import { AppShell } from "@/components/layout";
import {
  deleteConversation,
  formatRelativeTime,
  listConversations,
  type ConversationSummary,
} from "@/lib/chat/chat-history";

export function ConversationsWorkspace() {
  const router = useRouter();
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [hydrated, setHydrated] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<string | null>(null);

  const refresh = useCallback(() => {
    setConversations(listConversations());
  }, []);

  useEffect(() => {
    refresh();
    setHydrated(true);
  }, [refresh]);

  const handleDelete = (id: string) => {
    if (pendingDelete === id) {
      deleteConversation(id);
      setPendingDelete(null);
      refresh();
      return;
    }
    setPendingDelete(id);
    // إلغاء تأكيد الحذف تلقائياً بعد مهلة قصيرة
    window.setTimeout(() => {
      setPendingDelete((current) => (current === id ? null : current));
    }, 4000);
  };

  const handleOpen = (id: string) => {
    router.push(`/chat?c=${encodeURIComponent(id)}`);
  };

  return (
    <AppShell mode="chat" layoutClassName="feature-layout" workspaceClassName="feature-workspace">
      <div className="space-y-6 p-6" dir="rtl">
        <header className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <h1 className="text-xl font-bold text-[#0A2342]">المحادثات السابقة</h1>
            <p className="mt-1 text-sm text-slate-600">
              سجل محادثاتك مع بيان — تُحفظ في متصفحك ويمكنك فتح أي محادثة لمتابعتها.
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Link
              href="/chat"
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#007681] px-3 py-1.5 text-xs font-bold text-white shadow-sm hover:bg-[#00636D]"
            >
              <PlusCircle className="h-3.5 w-3.5" />
              <span>محادثة جديدة</span>
            </Link>
            <button
              type="button"
              onClick={refresh}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#007681]/35 bg-[#EFFBFC] px-3 py-1.5 text-xs font-semibold text-[#004D54] hover:bg-[#CBF4F7]"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>تحديث</span>
            </button>
          </div>
        </header>

        {!hydrated ? (
          <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-sm font-medium text-slate-600">
            جارٍ تحميل السجل…
          </div>
        ) : conversations.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-300 bg-slate-50/60 p-12 text-center">
            <MessageSquare className="mx-auto h-8 w-8 text-slate-400" aria-hidden="true" />
            <p className="mt-3 text-sm font-bold text-[#0A2342]">لا توجد محادثات بعد</p>
            <p className="mt-1 text-xs leading-6 text-slate-600">
              ابدأ محادثتك الأولى عن بيانات الجامعة أو لوائحها وستظهر هنا تلقائياً.
            </p>
            <Link
              href="/chat"
              className="mt-5 inline-flex items-center gap-2 rounded-xl bg-[#007681] px-5 py-2.5 text-sm font-bold text-white shadow-sm hover:bg-[#00636D]"
            >
              <span>بدء أول محادثة</span>
              <ChevronLeft className="h-4 w-4" aria-hidden="true" />
            </Link>
          </div>
        ) : (
          <ul className="space-y-2.5" aria-label="قائمة المحادثات">
            {conversations.map((conversation) => {
              const confirming = pendingDelete === conversation.id;
              return (
                <li
                  key={conversation.id}
                  className="flex flex-col gap-3 rounded-2xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:flex-row sm:items-center sm:justify-between"
                >
                  <button
                    type="button"
                    onClick={() => handleOpen(conversation.id)}
                    className="flex min-w-0 items-start gap-3 text-right"
                    aria-label={`فتح محادثة: ${conversation.title}`}
                  >
                    <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#EFFBFC] text-[#007681]">
                      <MessageSquare className="h-4 w-4" aria-hidden="true" />
                    </span>
                    <span className="min-w-0">
                      <span className="block truncate text-sm font-bold text-[#0A2342]">
                        {conversation.title}
                      </span>
                      <span className="mt-1 block text-[11px] text-slate-500">
                        {formatRelativeTime(conversation.updatedAt)} · {conversation.messageCount} رسالة
                      </span>
                    </span>
                  </button>
                  <div className="flex shrink-0 items-center gap-2">
                    <button
                      type="button"
                      onClick={() => handleOpen(conversation.id)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-[#0A2342] shadow-sm hover:bg-slate-50"
                    >
                      <span>فتح المحادثة</span>
                      <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDelete(conversation.id)}
                      aria-label={confirming ? "تأكيد حذف المحادثة" : `حذف المحادثة: ${conversation.title}`}
                      title={confirming ? "اضغط مجدداً للتأكيد" : "حذف المحادثة"}
                      className={`inline-flex items-center justify-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold shadow-sm ${
                        confirming
                          ? "border-rose-500 bg-rose-600 text-white"
                          : "border-rose-300 bg-rose-50 text-rose-800 hover:bg-rose-100"
                      }`}
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{confirming ? "تأكيد الحذف" : "حذف"}</span>
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </AppShell>
  );
}
