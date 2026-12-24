"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import { fetchCurrentUser, type AuthPrincipal } from "@/lib/auth";
import { canVisit, homeFor, isPlatformOperator } from "@/lib/access";
import Sidebar from "@/components/Sidebar";
import TopBar from "@/components/TopBar";

type AppShellProps = {
  mode: "chat" | "admin";
  children: ReactNode;
  layoutClassName: string;
  workspaceClassName: string;
  onNewChat?: () => void;
  activeChat?: string;
  userLabel?: string;
  renderSidebar?: (props: {
    compact: boolean;
    menuOpen: boolean;
    onClose: () => void;
    onNavigate: () => void;
    asideRef: React.Ref<HTMLElement>;
  }) => ReactNode;
};

/**
 * Desktop: the approved permanent right sidebar is unchanged.
 * Tablet/mobile <= 900px: an accessible temporary navigation drawer.
 * This layer controls presentation only, never authorizes backend requests.
 */
export function AppShell({
  mode, children, layoutClassName, workspaceClassName,
  onNewChat, activeChat, userLabel,
  renderSidebar,
}: AppShellProps) {
  const pathname = usePathname();
  const router = useRouter();
  const [principal, setPrincipal] = useState<AuthPrincipal | null>(null);
  const [checking, setChecking] = useState(true);
  useEffect(() => {
    let cancelled = false;
    setChecking(true);
    fetchCurrentUser().then(user => {
      if (cancelled) return;
      setPrincipal(user);
      setChecking(false);
      if (!user) router.replace("/login?next=" + encodeURIComponent(pathname));
    });
    return () => { cancelled = true; };
  }, [pathname, router]);
  const [compact, setCompact] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const sidebarRef = useRef<HTMLElement>(null);
  const workspaceRef = useRef<HTMLElement>(null);
  const menuButtonRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const media = window.matchMedia("(max-width: 900px)");
    const update = () => {
      setCompact(media.matches);
      if (!media.matches) setMenuOpen(false);
    };
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);

  // Close the menu after route changes (including browser back navigation).
  useEffect(() => { setMenuOpen(false); }, [pathname]);

  useEffect(() => {
    // Avoid tabbing into a visually off-canvas navigation panel.
    if (sidebarRef.current) sidebarRef.current.inert = compact && !menuOpen;
    // Do not expose background actions to screen readers while the drawer is modal.
    if (workspaceRef.current) workspaceRef.current.inert = compact && menuOpen;
  }, [compact, menuOpen]);

  useEffect(() => {
    if (!compact || !menuOpen) return;
    const menu = sidebarRef.current;
    const trigger = menuButtonRef.current;
    if (!menu) return;

    const oldOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const focusables = () => Array.from(menu.querySelectorAll<HTMLElement>(
      'a[href], button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])'
    )).filter(el => el.getClientRects().length > 0);
    const closeButton = menu.querySelector<HTMLButtonElement>(".bayan-mobile-close");
    (closeButton ?? menu).focus();

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") { event.preventDefault(); setMenuOpen(false); }
      if (event.key !== "Tab") return;
      const elements = focusables();
      if (!elements.length) { event.preventDefault(); menu.focus(); return; }
      const first = elements[0], last = elements[elements.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault(); last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault(); first.focus();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = oldOverflow;
      if (trigger?.isConnected) trigger.focus();
    };
  }, [compact, menuOpen]);

  const closeMenu = () => setMenuOpen(false);
  if (checking || !principal) {
    return <main dir="rtl" className="flex min-h-screen items-center justify-center bg-slate-50 text-slate-600" role="status">جارٍ التحقق من صلاحيات مساحة العمل…</main>;
  }
  if (!canVisit(principal, pathname)) {
    return <main dir="rtl" className="flex min-h-screen items-center justify-center bg-slate-50 p-6">
      <section className="max-w-lg rounded-2xl border border-amber-200 bg-white p-7 shadow-sm" role="alert">
        <h1 className="text-xl font-bold text-slate-900">هذه المساحة غير متاحة لحسابك</h1>
        <p className="mt-3 text-sm leading-7 text-slate-600">استخدم مساحة العمل المرتبطة بصلاحياتك. دور الإدارة لا يمنح قراءة بيانات الموظفين أو محادثاتهم.</p>
        <a className="mt-5 inline-flex rounded-lg bg-[#007681] px-4 py-2 text-sm font-bold text-white" href={homeFor(principal)}>فتح مساحة عملي</a>
      </section>
    </main>;
  }
  const shellMode = isPlatformOperator(principal) ? "admin" : "chat";
  return (
    <div className={`app-layout ${layoutClassName}`} dir="rtl" data-bayan-shell={shellMode}>
      <a className="bayan-skip-link" href="#bayan-main-content">الانتقال إلى المحتوى الرئيسي</a>
      {compact && menuOpen && (
        <button className="bayan-mobile-scrim" type="button" aria-label="إغلاق القائمة الجانبية" onClick={closeMenu} tabIndex={-1} />
      )}
      {renderSidebar ? (
        renderSidebar({
          compact,
          menuOpen,
          onClose: closeMenu,
          onNavigate: closeMenu,
          asideRef: sidebarRef,
        })
      ) : (
        <Sidebar
          mode={shellMode} principal={principal} asideRef={sidebarRef} compact={compact} menuOpen={menuOpen}
          onClose={closeMenu} onNavigate={closeMenu}
          onNewChat={() => { closeMenu(); onNewChat?.(); }}
          activeChat={activeChat}
        />
      )}
      <main ref={workspaceRef} className={`workspace ${workspaceClassName}`} id="bayan-main-content" tabIndex={-1}>
        <TopBar
          admin={shellMode === "admin"} userLabel={userLabel ?? principal.display_name}
          menuOpen={menuOpen} onMenuToggle={() => setMenuOpen(open => !open)}
          menuButtonRef={menuButtonRef}
        />
        {children}
      </main>
    </div>
  );
}
