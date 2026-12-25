import { describe, expect, it } from "vitest";
import type { AuthPrincipal } from "../auth";
import { canVisit, homeFor, isInstitutionAdmin, isPlatformOperator, loginDestination } from "../access";

function makeUser(role: string, permissions: string[] = []): AuthPrincipal {
  return { user_id: "u", tenant_id: "t", display_name: "User", roles: [role], permissions };
}
const platform = makeUser("platform_admin");
const admin = makeUser("admin", [
  "chat.use",
  "reports.create",
  "members.manage",
  "audit.read",
  "onboarding.admin",
  "documents.upload",
]);
const adminNoChat = makeUser("admin", ["members.manage", "audit.read", "onboarding.admin"]);
const employee = makeUser("user", ["chat.use", "documents.read"]);

describe("role workspace boundaries", () => {
  it("uses distinct entry points for platform, IT admin, and regular user", () => {
    expect(homeFor(platform)).toBe("/platform");
    expect(homeFor(admin)).toBe("/admin");
    expect(homeFor(employee)).toBe("/chat");
    expect(isInstitutionAdmin(admin)).toBe(true);
    expect(isInstitutionAdmin(employee)).toBe(false);
    expect(isInstitutionAdmin(platform)).toBe(false);
  });

  it("enforces chat.use permission rather than assuming it from admin role", () => {
    for (const path of ["/chat", "/conversations", "/conversations/old"]) {
      expect(canVisit(admin, path)).toBe(true);
      expect(canVisit(adminNoChat, path)).toBe(false);
      expect(canVisit(platform, path)).toBe(false);
      expect(canVisit(employee, path)).toBe(true);
    }
  });

  it("isolates admin control panel and platform routes from regular users", () => {
    for (const path of ["/admin", "/settings/members", "/settings/audit", "/settings/data"]) {
      expect(canVisit(admin, path)).toBe(true);
      expect(canVisit(employee, path)).toBe(false);
      expect(canVisit(platform, path)).toBe(false);
    }
    expect(canVisit(admin, "/platform/onboarding")).toBe(false);
    expect(canVisit(employee, "/platform/settings")).toBe(false);
    expect(canVisit(platform, "/platform/settings")).toBe(true);
  });

  it("recognizes technical roles only as single roles", () => {
    expect(isPlatformOperator(makeUser("onboarding_operator"))).toBe(true);
    expect(isPlatformOperator({ ...platform, roles: ["platform_admin", "user"] })).toBe(false);
    expect(isPlatformOperator(null)).toBe(false);
  });

  it("matches path segments rather than similarly named routes", () => {
    expect(canVisit(employee, "/chat-admin")).toBe(false);
    expect(canVisit(admin, "/admin-other")).toBe(false);
    expect(canVisit(admin, "/settings/members-other")).toBe(false);
    expect(canVisit(platform, "/platform-other")).toBe(false);
  });

  it.each([null, "https://evil.test", "//evil.test", "/\\evil.test", "/chat\n", "/unknown", "/%2f%2fevil.test"])(
    "rejects unsafe or unknown login destination %s",
    (next) => {
      expect(loginDestination(employee, next)).toBe("/chat");
    },
  );

  it("preserves authorized local deep links only", () => {
    expect(loginDestination(employee, "/chat?c=old#answer")).toBe("/chat?c=old#answer");
    expect(loginDestination(adminNoChat, "/chat?c=old")).toBe("/admin");
    expect(loginDestination(admin, "/chat?c=old")).toBe("/chat?c=old");
    expect(loginDestination(admin, "/admin?tab=users")).toBe("/admin?tab=users");
    expect(loginDestination(employee, "/admin")).toBe("/chat");
    expect(loginDestination(employee, "/platform/settings")).toBe("/chat");
    expect(loginDestination(platform, "/settings/data")).toBe("/platform");
    expect(loginDestination(platform, "/platform")).toBe("/platform");
  });
});
