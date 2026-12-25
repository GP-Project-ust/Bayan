import { Suspense } from "react";
import type { Metadata } from "next";
import { ChatInterface } from "@/components/chat";
import { SetupReminderBanner } from "@/components/setup/SetupReminderBanner";
import "@/styles/chat.css";
import "@/styles/chat-conversation.css";

export const metadata: Metadata = {
  title: "المحادثة الذكية | بيان",
  description: "واجهة المحادثة التفاعلية الذكية المباشرة عبر وكلاء الذكاء الاصطناعي وبث أحداث SSE المباشر.",
};

export default function ChatPage() {
  return (
    <Suspense fallback={null}>
      <SetupReminderBanner />
      <ChatInterface />
    </Suspense>
  );
}
