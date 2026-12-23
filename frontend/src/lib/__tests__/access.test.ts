import { describe, expect, it } from "vitest";
import type { AuthPrincipal } from "../auth";
import { canVisit, homeFor, isPlatformOperator, loginDestination } from "../access";

function user(role: string, permissions: string[] = []): AuthPrincipal {
  return { user_id: "u", tenant_id: "t", display_name: "User", roles: [role], permissions };
}
const platform = user("platform_admin");
const admin = user("admin", ["members.manage", "audit.read", "onboarding.admin", "documents.upload"]);
const employee = user("viewer", ["chat.use", "documents.read"]);

describe("role workspace boundaries", () => {
  it("uses distinct entry points for platform, institution and employee", () => {
    expect(homeFor(platform)).toBe("/platform");
    expect(homeFor(admin)).toBe("/settings/members");
    expect(homeFor(employee)).toBe("/chat");
  });
  it("does not turn administrative permissions into chat access", () => {
    for (const path of ["/chat", "/conversations", "/conversations/old"]) {
      expect(canVisit(admin, path)).toBe(false);
      expect(canVisit(platform, path)).toBe(false);
      expect(canVisit(employee, path)).toBe(true);
    }
  });
  it("isolates organization management and platform routes", () => {
    for (const path of ["/settings/members", "/settings/audit", "/settings/data"]) {
      expect(canVisit(admin, path)).toBe(true);
      expect(canVisit(employee, path)).toBe(false);
      expect(canVisit(platform, path)).toBe(false);
    }
    expect(canVisit(admin, "/platform/onboarding")).toBe(false);
    expect(canVisit(employee, "/platform/settings")).toBe(false);
    expect(canVisit(platform, "/platform/settings")).toBe(true);
  });
  it("recognizes technical roles only as single roles", () => {
    expect(isPlatformOperator(user("onboarding_operator"))).toBe(true);
    expect(isPlatformOperator({ ...platform, roles: ["platform_admin", "viewer"] })).toBe(false);
    expect(isPlatformOperator(null)).toBe(false);
  });
  it("matches path segments rather than similarly named routes", () => {
    expect(canVisit(employee, "/chat-admin")).toBe(false);
    expect(canVisit(admin, "/settings/members-other")).toBe(false);
    expect(canVisit(platform, "/platform-other")).toBe(false);
  });
  it.each([null, "https://evil.test", "//evil.test", "/\\evil.test", "/chat\n", "/unknown", "/%2f%2fevil.test"])(
    "rejects unsafe or unknown login destination %s", (next) => {
      expect(loginDestination(employee, next)).toBe("/chat");
    },
  );
  it("preserves authorized local deep links only", () => {
    expect(loginDestination(employee, "/chat?c=old#answer")).toBe("/chat?c=old#answer");
    expect(loginDestination(admin, "/chat?c=old")).toBe("/settings/members");
    expect(loginDestination(employee, "/platform/settings")).toBe("/chat");
    expect(loginDestination(platform, "/settings/data")).toBe("/platform");
    expect(loginDestination(platform, "/platform")).toBe("/platform");
  });
});
