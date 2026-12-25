import type { AuthPrincipal } from "@/lib/auth";

/** Presentation policy only. The API independently authorizes every operation. */
export function isPlatformOperator(user: AuthPrincipal | null): boolean {
  return Boolean(
    user &&
      user.roles.length === 1 &&
      ["platform_admin", "onboarding_operator"].includes(user.roles[0]),
  );
}

export function hasPermission(user: AuthPrincipal | null, permission: string): boolean {
  return Boolean(user?.permissions.includes(permission));
}

export function isInstitutionAdmin(user: AuthPrincipal | null): boolean {
  if (!user || isPlatformOperator(user)) return false;
  return (
    user.roles.includes("admin") ||
    user.roles.includes("owner") ||
    hasPermission(user, "members.manage")
  );
}

export function homeFor(user: AuthPrincipal): string {
  if (isPlatformOperator(user)) return "/platform";
  if (isInstitutionAdmin(user)) return "/admin";
  return "/chat";
}

export function canVisit(user: AuthPrincipal, pathname: string): boolean {
  const within = (base: string) => pathname === base || pathname.startsWith(`${base}/`);
  if (within("/platform")) return isPlatformOperator(user);
  if (pathname === "/profile") return true;
  if (isPlatformOperator(user)) return false;
  if (within("/admin")) return isInstitutionAdmin(user);
  if (within("/settings/members")) return hasPermission(user, "members.manage");
  if (within("/settings/audit")) return hasPermission(user, "audit.read");
  if (within("/settings/data")) return hasPermission(user, "onboarding.admin");
  if (within("/sources")) {
    return hasPermission(user, "documents.read") || hasPermission(user, "documents.upload");
  }
  if (within("/chat") || within("/conversations")) return hasPermission(user, "chat.use");
  return pathname === "/settings" || pathname === "/";
}

export function loginDestination(user: AuthPrincipal, next: string | null): string {
  // Never pass an arbitrary URL (including //host or backslash forms) to router.push.
  if (next?.startsWith("/") && !next.startsWith("//") && !/[\\\u0000-\u0020]/u.test(next)) {
    const path = next.split(/[?#]/u)[0];
    const known = [
      "/admin",
      "/chat",
      "/conversations",
      "/profile",
      "/settings",
      "/settings/members",
      "/settings/audit",
      "/settings/data",
      "/sources",
      "/platform/onboarding",
      "/platform",
      "/platform/onboarding/history",
      "/platform/settings",
    ];
    if (known.includes(path) && canVisit(user, path)) return next;
  }
  return homeFor(user);
}
