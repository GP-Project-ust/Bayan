/**
 * مسارات منصة بيان — ثوابت الأقسام الموجودة فعلاً فقط.
 *
 * كل مسار هنا يقابل صفحة حقيقية في app/ — لا ثوابت لشاشات غير موجودة
 * (كانت تسرب روابط 404 إلى القوائم والواجهات).
 */

export const ORGANIZATION_ROUTES = {
  home: "/",
  chat: "/chat",

  // المحادثات المحلية (سجل المتصفح)
  conversations: "/conversations",
  conversationOpen: (id: string) => `/chat?c=${encodeURIComponent(id)}`,

  // مكتبة المستندات واللوائح
  sources: "/sources",

  // المستخدم
  settings: "/settings",
  profile: "/profile",

  // المصادقة
  login: "/login",
} as const;

export const PLATFORM_ROUTES = {
  settings: "/platform/settings",
  onboarding: "/platform/onboarding",
  onboardingHistory: "/platform/onboarding/history",
} as const;

export const APP_ROUTES = {
  org: ORGANIZATION_ROUTES,
  platform: PLATFORM_ROUTES,
} as const;

/**
 * Checks whether a given path belongs to the sovereign Platform scope.
 */
export function isPlatformRoute(pathname: string): boolean {
  return pathname.startsWith("/platform");
}
