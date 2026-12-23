import { getStoredToken } from "@/lib/auth-token";
import { getApiBaseUrl } from "@/lib/chat/sse-client";
import type { SceneItem } from "@/types";

/** الخطأ المهيكل لواجهة المشاهد (403/401/شبكة). */
export class ScenesApiError extends Error {
  readonly status: number | null;
  readonly code: string | null;

  constructor(message: string, status: number | null = null, code: string | null = null) {
    super(message);
    this.name = "ScenesApiError";
    this.status = status;
    this.code = code;
  }
}

/** قراءة المشاهد المعتمدة والمتاحة للعضوية الحالية داخل مؤسستها. */
export async function listScenes(signal?: AbortSignal): Promise<SceneItem[]> {
  const token = getStoredToken();
  if (!token) {
    throw new ScenesApiError("سجّل الدخول لعرض المشاهد المتاحة.", 401, "identity_required");
  }
  let response: Response;
  try {
    response = await fetch(`${getApiBaseUrl()}/api/v1/scenes`, {
      method: "GET",
      headers: { Authorization: `Bearer ${token}`, Accept: "application/json" },
      cache: "no-store",
      signal,
    });
  } catch {
    throw new ScenesApiError("تعذر الاتصال بخدمة المشاهد. تحقق من الشبكة ثم أعد المحاولة.");
  }
  if (!response.ok) {
    let code: string | null = null;
    let message = `تعذر تحميل المشاهد المتاحة (HTTP ${response.status}).`;
    try {
      const body = (await response.json()) as {
        detail?: { code?: unknown; message?: unknown };
      };
      if (typeof body?.detail?.code === "string") code = body.detail.code;
      if (typeof body?.detail?.message === "string") message = body.detail.message;
    } catch {
      // keep default message
    }
    throw new ScenesApiError(message, response.status, code);
  }
  const data = (await response.json().catch(() => null)) as unknown;
  if (!Array.isArray(data)) {
    throw new ScenesApiError("أعاد الخادم قائمة مشاهد غير صالحة.");
  }
  return data as SceneItem[];
}
