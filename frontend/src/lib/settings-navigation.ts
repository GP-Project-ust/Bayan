/**
 * عقد التكامل بين صفحات الإعدادات وشاشات التهيئة الذكية.
 * المصدر الوحيد للحقيقة لمسار التنقل: الإعدادات ← زر التهيئة الذكية ← الشاشات مع أزرار رجوع.
 */
import { ORGANIZATION_ROUTES, PLATFORM_ROUTES } from "@/lib/routes";

export const SMART_ONBOARDING_SETTINGS_ENTRY = {
  /** صفحة الإعدادات في نطاق المؤسسة (وضع المحادثة) */
  organizationSettings: ORGANIZATION_ROUTES.settings,
  /** صفحة الإعدادات في نطاق المنصة (وضع الإدارة) */
  platformSettings: PLATFORM_ROUTES.settings,
  /** وجهة زر «فتح مركز التهيئة الذكية» */
  smartOnboarding: PLATFORM_ROUTES.onboarding,
  /** سجل التهيئة والأرشيف */
  onboardingHistory: PLATFORM_ROUTES.onboardingHistory,
  /** وجهة زر الرجوع في شاشات التهيئة الذكية */
  backFromOnboarding: ORGANIZATION_ROUTES.settings,
  /** وجهة زر الرجوع في سجل التهيئة (الشاشة الأصل) */
  backFromOnboardingHistory: PLATFORM_ROUTES.onboarding,
} as const;

/**
 * التحقق من أن المسار هو إحدى صفحتي الإعدادات المعتمدتين.
 */
export function isSettingsRoute(pathname: string): boolean {
  return pathname === ORGANIZATION_ROUTES.settings || pathname === PLATFORM_ROUTES.settings;
}

/**
 * مسارات التهيئة الذكية التي يجب أن تُبرز رابط «الإعدادات» كأثر تنقل نشط.
 */
export function isSettingsTrailRoute(pathname: string): boolean {
  return (
    isSettingsRoute(pathname) ||
    pathname === PLATFORM_ROUTES.onboarding ||
    pathname === PLATFORM_ROUTES.onboardingHistory
  );
}
