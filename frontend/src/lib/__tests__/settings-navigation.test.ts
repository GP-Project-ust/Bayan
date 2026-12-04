import { describe, it, expect } from "vitest";
import {
  SMART_ONBOARDING_SETTINGS_ENTRY,
  isSettingsRoute,
  isSettingsTrailRoute,
} from "../settings-navigation";
import { ORGANIZATION_ROUTES, PLATFORM_ROUTES, isPlatformRoute } from "../routes";

describe("عقد التكامل: الإعدادات ← زر التهيئة الذكية ← شاشات مع أزرار رجوع", () => {
  it("1. يوفر مساري إعدادات رسميين (نطاق المؤسسة ونطاق المنصة)", () => {
    expect(SMART_ONBOARDING_SETTINGS_ENTRY.organizationSettings).toBe("/settings");
    expect(SMART_ONBOARDING_SETTINGS_ENTRY.platformSettings).toBe("/platform/settings");
    expect(ORGANIZATION_ROUTES.settings).toBe("/settings");
    expect(PLATFORM_ROUTES.settings).toBe("/platform/settings");
  });

  it("2. زر التهيئة الذكية في الإعدادات يفتح مركز التهيئة ضمن نطاق المنصة", () => {
    const target = SMART_ONBOARDING_SETTINGS_ENTRY.smartOnboarding;
    expect(target).toBe(PLATFORM_ROUTES.onboarding);
    expect(isPlatformRoute(target)).toBe(true);
  });

  it("3. زر الرجوع في شاشة التهيئة الذكية يعود إلى الإعدادات", () => {
    expect(SMART_ONBOARDING_SETTINGS_ENTRY.backFromOnboarding).toBe(
      ORGANIZATION_ROUTES.settings
    );
  });

  it("4. زر الرجوع في سجل التهيئة يعود إلى مسار التهيئة الأم", () => {
    expect(SMART_ONBOARDING_SETTINGS_ENTRY.backFromOnboardingHistory).toBe(
      PLATFORM_ROUTES.onboarding
    );
  });

  it("5. يتعرف على مساري الإعدادات حصراً في فاحص المسارات", () => {
    expect(isSettingsRoute("/settings")).toBe(true);
    expect(isSettingsRoute("/platform/settings")).toBe(true);
    expect(isSettingsRoute("/chat")).toBe(false);
    expect(isSettingsRoute("/platform/onboarding")).toBe(false);
  });

  it("6. يبرز رابط الإعدادات كأثر تنقل نشط على شاشات التهيئة", () => {
    expect(isSettingsTrailRoute("/settings")).toBe(true);
    expect(isSettingsTrailRoute("/platform/settings")).toBe(true);
    expect(isSettingsTrailRoute(PLATFORM_ROUTES.onboarding)).toBe(true);
    expect(isSettingsTrailRoute(PLATFORM_ROUTES.onboardingHistory)).toBe(true);
    expect(isSettingsTrailRoute("/admin/users")).toBe(false);
  });

  it("7. سجل التهيئة يمكن الوصول إليه من الإعدادات مباشرة", () => {
    expect(SMART_ONBOARDING_SETTINGS_ENTRY.onboardingHistory).toBe(
      PLATFORM_ROUTES.onboardingHistory
    );
    expect(isPlatformRoute(SMART_ONBOARDING_SETTINGS_ENTRY.onboardingHistory)).toBe(true);
  });
});
