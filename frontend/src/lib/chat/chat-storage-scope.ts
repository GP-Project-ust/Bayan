import { getStoredUser } from "@/lib/auth";

/** Keep browser-side chat state private to the authenticated tenant and user. */
export function chatStorageKey(key: string): string {
  let scope = "guest";
  try {
    const user = getStoredUser();
    if (user) scope = `${user.tenant_id}:${user.user_id}`;
  } catch {
    // Keep storage usable in restricted/private browser contexts.
  }
  return `${key}:${encodeURIComponent(scope)}`;
}
