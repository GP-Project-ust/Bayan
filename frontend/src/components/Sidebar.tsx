"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import {
  Home, BookOpen, Settings, MessageSquare, PlusCircle, GraduationCap, BookOpenCheck, X,
  Sparkles,
} from "lucide-react";
import type { ReactNode, Ref } from "react";
import { isSettingsTrailRoute } from "@/lib/settings-navigation";
import { recentConversations, formatRelativeTime, type ConversationSummary } from "@/lib/chat/chat-history";

export type Screen = "chat" | "admin";

type SidebarProps = {
  mode: Screen; onNewChat?: () => void; activeChat?: string;
  compact?: boolean; menuOpen?: boolean; onClose?: () => void; onNavigate?: () => void;
  asideRef?: Ref<HTMLElement>;
};

function NavigationLink({ href, icon, children, selected = false, onNavigate }:{href:string; icon:ReactNode; children:ReactNode;selected?:boolean;onNavigate?:()=>void}) {
  return <Link className={`side-nav-item ${selected ? "active" : ""}`} href={href} onClick={onNavigate} aria-current={selected ? "page" : undefined}>{icon}<span>{children}</span></Link>;
}

export default function Sidebar({ mode, onNewChat, activeChat, compact=false, menuOpen=false, onClose, onNavigate, asideRef }: SidebarProps) {
  const path = usePathname();
  // محادثات حقيقية من عمل المستخدم — لا قوائم وهمية
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);

  useEffect(() => {
    setConversations(recentConversations());
  }, [path]);

  return (
    <aside ref={asideRef} id="bayan-primary-sidebar" tabIndex={-1} className="app-sidebar"
      data-open={menuOpen ? "true" : "false"} role={compact && menuOpen ? "dialog" : undefined}
      aria-modal={compact && menuOpen ? true : undefined} aria-label="القائمة الرئيسية">
      <button type="button" className="bayan-mobile-close" onClick={onClose} aria-label="إغلاق القائمة"><X size={23}/></button>
      <Link href="/" className="brand-wrap" onClick={onNavigate}>
        <div className="brand-line"><div className="brand-symbol"><GraduationCap size={57} strokeWidth={1.75}/><BookOpenCheck size={41} strokeWidth={1.7}/></div><div className="brand-word">بيان</div></div>
        <div className="brand-description">مساعد مؤسسي عربي ذكي</div>
      </Link>
      <div className="sidebar-rule" />
      {mode === "chat" ? (
        <>
          <button type="button" className="new-chat-button" onClick={onNewChat}><PlusCircle size={25}/> المحادثة الجديدة</button>
          <nav className="side-navigation">
            <NavigationLink onNavigate={onNavigate} href="/" icon={<Home/>} selected={path === "/"}>الرئيسية</NavigationLink>
            <NavigationLink onNavigate={onNavigate} href="/sources" icon={<BookOpen/>} selected={path.startsWith("/sources")}>المصادر والمراجع</NavigationLink>
            <NavigationLink onNavigate={onNavigate} href="/settings" icon={<Settings/>} selected={path === "/settings"}>الإعدادات</NavigationLink>
          </nav>
          <div className="sidebar-rule history-rule" />
          <Link href="/conversations" className="history-title" onClick={onNavigate} aria-label="فتح سجل المحادثات السابقة"><MessageSquare size={24}/> المحادثات السابقة</Link>
          <div className="history-list">
            {conversations.length === 0 ? (
              <p className="history-empty">لا توجد محادثات بعد — ابدأ أول محادثة من الأعلى.</p>
            ) : (
              conversations.map((conversation) => (
                <Link
                  key={conversation.id}
                  href={`/chat?c=${encodeURIComponent(conversation.id)}`}
                  className={`history-entry ${conversation.id === activeChat ? "active" : ""}`}
                  onClick={onNavigate}
                >
                  <MessageSquare size={21}/>
                  <span>
                    <strong>{conversation.title}</strong>
                    <small>{formatRelativeTime(conversation.updatedAt)}</small>
                  </span>
                </Link>
              ))
            )}
          </div>
        </>
      ) : (
        <nav className="side-navigation admin-navigation">
          <NavigationLink onNavigate={onNavigate} href="/" icon={<Home/>}>الرئيسية</NavigationLink>
          <NavigationLink onNavigate={onNavigate} href="/platform/onboarding" icon={<Sparkles/>} selected={path.startsWith("/platform/onboarding")}>مركز التهيئة الذكية</NavigationLink>
          <NavigationLink onNavigate={onNavigate} href="/platform/settings" icon={<Settings/>} selected={isSettingsTrailRoute(path)}>الإعدادات</NavigationLink>
        </nav>
      )}
      {mode === "admin" && <div className="sidebar-rule admin-bottom-rule" />}
      <div className="sidebar-campus" aria-hidden="true" />
    </aside>
  );
}
