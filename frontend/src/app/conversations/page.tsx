import type { Metadata } from "next";
import { ConversationsWorkspace } from "@/components/conversations/ConversationsWorkspace";
import "@/styles/chat.css";

export const metadata: Metadata = {
  title: "المحادثات السابقة | بيان",
  description: "سجل محادثاتك مع بيان — فتح أي محادثة سابقة ومتابعتها أو حذفها.",
};

export default function ConversationsPage() {
  return <ConversationsWorkspace />;
}
