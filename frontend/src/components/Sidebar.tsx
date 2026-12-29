"use client";

/** الشريط الجانبي لمساحة المحادثة — نظيف ومخصص حسب صلاحيات المستخدم.
 *
 * - للمستخدم العادي (user): المحادثة الجديدة، المحادثات السابقة، وقاعدة المعرفة (إن كانت مسموحة له).
 * - لمسؤول تقنية المعلومات (admin): نفس مساحة المحادثة + زر عودة مباشر إلى لوحة التحكم (/admin).
 */

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  BookOpen,
  BookOpenCheck,
  Building2,
  Clock3,
  GraduationCap,
  Home,
  MessageSquare,
  PlusCircle,
  Settings,
  UserCircle2,
  X,
} from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode, type Ref } from "react";
import { getApiBaseUrl } from "@/lib/chat/sse-client";
import { getStoredToken } from "@/lib/auth-token";
import type { AuthPrincipal } from "@/lib/auth";
import { hasPermission, isInstitutionAdmin } from "@/lib/access";

export type Screen = "chat" | "admin";

type SidebarProps = {
  principal: AuthPrincipal;
  mode: Screen;
  onNewChat?: () => void;
  activeChat?: string;
  compact?: boolean;
  menuOpen?: boolean;
  onClose?: () => void;
  onNavigate?: () => void;
  asideRef?: Ref<HTMLElement>;
};

interface ServerConversation {
  conversation_id: string;
  title: string;
  last_message_at: string | null;
  updated_at: string | null;
}

function formatWhen(value: string | null): string {
  if (!value) return "";
  try {
    return new Intl.DateTimeFormat("ar", { dateStyle: "short", timeStyle: "short" }).format(
      new Date(value),
    );
  } catch {
    return "";
  }
}

function NavigationLink({
  href,
  icon,
  children,
  selected = false,
  onNavigate,
}: {
  href: string;
  icon: ReactNode;
  children: ReactNode;
  selected?: boolean;
  onNavigate?: () => void;
}) {
  return (
    <Link
      className={`side-nav-item ${selected ? "active" : ""}`}
      href={href}
      onClick={onNavigate}
      aria-current={selected ? "page" : undefined}
    >
      {icon}
      <span>{children}</span>
    </Link>
  );
}

function ServerHistoryList({
  activeChat,
  onNavigate,
}: {
  activeChat?: string;
  onNavigate?: () => void;
}) {
  const router = useRouter();
  const [items, setItems] = useState<ServerConversation[]>([]);
  const [hasSession, setHasSession] = useState(true);

  const load = useCallback(async () => {
    try {
      const token = getStoredToken();
      if (!token) {
        setHasSession(false);
        setItems([]);
        return;
      }
      const response = await fetch(`${getApiBaseUrl()}/api/v1/conversations`, {
        headers: { Authorization: `Bearer ${token}` },
        cache: "no-store",
      });
      if (response.status === 401) {
        setHasSession(false);
        setItems([]);
        return;
      }
      if (!response.ok) return;
      const body = (await response.json()) as { conversations: ServerConversation[] };
      setItems((body.conversations ?? []).slice(0, 6));
      setHasSession(true);
    } catch {
      // تعذر الشبكة: القائمة تبقى كما هي
    }
  }, []);

  useEffect(() => {
    void load();
    return () => undefined;
  }, [load, activeChat]);

  if (!hasSession) {
    return (
      <div className="history-list">
        <Link href="/login?next=/chat" className="history-entry" onClick={onNavigate}>
          <MessageSquare size={21} />
          <span>
            <strong>سجّل الدخول لمحادثاتك</strong>
            <small>محادثاتك محفوظة باسم حسابك</small>
          </span>
        </Link>
      </div>
    );
  }

  return (
    <div className="history-list">
      {items.length === 0 && (
        <Link href="/chat" className="history-entry" onClick={onNavigate}>
          <MessageSquare size={21} />
          <span>
            <strong>لا محادثات بعد</strong>
            <small>ابدأ أول محادثة ذكية</small>
          </span>
        </Link>
      )}
      {items.map((item) => (
        <button
          type="button"
          key={item.conversation_id}
          className={`history-entry ${activeChat && item.conversation_id === activeChat ? "active" : ""}`}
          onClick={() => {
            onNavigate?.();
            router.push(`/chat?c=${encodeURIComponent(item.conversation_id)}`);
          }}
        >
          <MessageSquare size={21} />
          <span>
            <strong>{item.title || "محادثة"}</strong>
            <small>{formatWhen(item.last_message_at ?? item.updated_at)}</small>
          </span>
        </button>
      ))}
    </div>
  );
}

export default function Sidebar({
  mode,
  principal,
  onNewChat,
  activeChat,
  compact = false,
  menuOpen = false,
  onClose,
  onNavigate,
  asideRef,
}: SidebarProps) {
  const path = usePathname();
  const canChat = hasPermission(principal, "chat.use");
  const isAdmin = isInstitutionAdmin(principal);
  const canSeeDocs =
    hasPermission(principal, "documents.read") || hasPermission(principal, "documents.upload");

  return (
    <aside
      ref={asideRef}
      id="bayan-primary-sidebar"
      tabIndex={-1}
      className="app-sidebar"
      data-open={menuOpen ? "true" : "false"}
      role={compact && menuOpen ? "dialog" : undefined}
      aria-modal={compact && menuOpen ? true : undefined}
      aria-label="القائمة الرئيسية"
    >
      <button
        type="button"
        className="bayan-mobile-close"
        onClick={onClose}
        aria-label="إغلاق القائمة"
      >
        <X size={23} />
      </button>
      <Link href="/" className="brand-wrap" onClick={onNavigate}>
        <div className="brand-line">
          <div className="brand-symbol">
            <GraduationCap size={57} strokeWidth={1.75} />
            <BookOpenCheck size={41} strokeWidth={1.7} />
          </div>
          <div className="brand-word">بيان</div>
        </div>
        <div className="brand-description">مساعد مؤسسي عربي ذكي</div>
      </Link>
      <div className="sidebar-rule" />
      {mode === "chat" ? (
        <>
          {canChat && (
            <button
              type="button"
              className="new-chat-button"
              onClick={() => {
                onNavigate?.();
                if (path === "/chat" && onNewChat) onNewChat();
                else window.location.href = "/chat";
              }}
            >
              <PlusCircle size={25} /> المحادثة الجديدة
            </button>
          )}
          <nav className="side-navigation">
            {canChat && (
              <NavigationLink
                onNavigate={onNavigate}
                href="/chat"
                icon={<MessageSquare />}
                selected={path === "/chat"}
              >
                المحادثة الذكية
              </NavigationLink>
            )}
            {!isAdmin && canSeeDocs && (
              <NavigationLink
                onNavigate={onNavigate}
                href="/sources"
                icon={<BookOpen />}
                selected={path.startsWith("/sources")}
              >
                قاعدة المعرفة واللوائح
              </NavigationLink>
            )}
            {isAdmin && (
              <NavigationLink
                onNavigate={onNavigate}
                href="/settings"
                icon={<Settings />}
                selected={path.startsWith("/settings") || path.startsWith("/admin")}
              >
                الإعدادات
              </NavigationLink>
            )}
            <NavigationLink
              onNavigate={onNavigate}
              href="/profile"
              icon={<UserCircle2 />}
              selected={path === "/profile"}
            >
              الملف الشخصي
            </NavigationLink>
          </nav>
          {canChat && (
            <>
              <div className="sidebar-rule history-rule" />
              <Link
                href="/conversations"
                className="history-title"
                onClick={onNavigate}
                aria-label="فتح سجل المحادثات السابقة"
              >
                <Clock3 size={24} /> المحادثات السابقة
              </Link>
              <ServerHistoryList activeChat={activeChat} onNavigate={onNavigate} />
            </>
          )}
        </>
      ) : (
        <nav className="side-navigation admin-navigation">
          <NavigationLink onNavigate={onNavigate} href="/platform" icon={<Home />} selected={path === "/platform"}>
            نظرة عامة
          </NavigationLink>
          <NavigationLink
            onNavigate={onNavigate}
            href="/platform/onboarding"
            icon={<Building2 />}
            selected={path.startsWith("/platform/onboarding")}
          >
            المؤسسات والتهيئة
          </NavigationLink>
          <NavigationLink
            onNavigate={onNavigate}
            href="/platform/settings"
            icon={<Settings />}
            selected={path === "/platform/settings"}
          >
            إعدادات المنصة
          </NavigationLink>
        </nav>
      )}
    </aside>
  );
}
