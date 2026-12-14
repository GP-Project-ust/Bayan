"use client";
import { useEffect, useRef, useState, type Ref } from "react";
import Link from "next/link";
import { LogOut, Menu, UserRound, X } from "lucide-react";
import { ORGANIZATION_ROUTES } from "@/lib/routes";
import { getStoredUser, signOutAndRedirect } from "@/lib/auth";

/** الشريط العلوي: هوية المستخدم الحقيقية من الجلسة + خروج فعلي من الخادم. */
export default function TopBar({
  admin = false, userLabel, menuOpen = false, onMenuToggle, menuButtonRef,
}: {
  admin?: boolean; userLabel?: string; menuOpen?: boolean;
  onMenuToggle?: () => void; menuButtonRef?: Ref<HTMLButtonElement>;
}) {
  const [displayName, setDisplayName] = useState<string>(userLabel ?? "");
  const [loggingOut, setLoggingOut] = useState(false);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    const user = getStoredUser();
    if (user?.display_name && mounted.current) {
      setDisplayName(user.display_name);
    }
    return () => {
      mounted.current = false;
    };
  }, []);

  const handleLogout = async () => {
    if (loggingOut) return;
    setLoggingOut(true);
    await signOutAndRedirect();
  };

  const label = displayName || userLabel || (admin ? "مسؤول النظام" : "مستخدم الجامعة");

  return <header className="topbar">
    <button ref={menuButtonRef} type="button" className="bayan-mobile-menu-button"
      data-bayan-menu-toggle aria-controls="bayan-primary-sidebar" aria-expanded={menuOpen}
      aria-label={menuOpen ? "إغلاق القائمة" : "فتح القائمة الرئيسية"} onClick={onMenuToggle}>
      {menuOpen ? <X size={24}/> : <Menu size={24}/>}
    </button>
    <Link href={ORGANIZATION_ROUTES.profile} className="user-menu" aria-label={`الملف الشخصي: ${label}`}>
      <span className="avatar-circle"><UserRound size={23} fill="currentColor"/></span>
      <b>{label}</b>
    </Link>
    <span className="topbar-split" aria-hidden="true"/>
    <button
      type="button"
      className="topbar-icon-button"
      onClick={() => void handleLogout()}
      disabled={loggingOut}
      aria-label="تسجيل الخروج"
      title="تسجيل الخروج"
    >
      {loggingOut ? <span className="topbar-spinner" aria-hidden="true"/> : <LogOut size={24}/>}
    </button>
  </header>;
}
