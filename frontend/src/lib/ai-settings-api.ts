import { getStoredToken } from "@/lib/auth";
import { getApiBaseUrl } from "@/lib/chat/sse-client";
import type {
  AIConnectionCheck,
  AIConnectionTestResult,
  AISettingsUpdate,
  AISettingsView,
  GeminiSettingsUpdate,
  TenantAISettingsUpdate,
} from "@/types/ai-settings";

/**
 * عميل بوابة إعدادات الذكاء الموحّد (ADR-008):
 * ‎GET/PUT /api/v1/ai/settings وPOST /api/v1/ai/settings/test.
 *
 * GET عام (يُرفق التوكن عند وجوده)، أما PUT وفحص الاتصال فيتطلبان
 * Bearer — بلا توكن نفشل مغلقاً قبل الشبكة برسالة عربية، دون أي تحويل.
 */

const STATUS_MESSAGES: Record<number, string> = {
  400: "تعذر تنفيذ طلب إعدادات الذكاء بسبب بيانات غير صالحة.",
  401: "يلزم تسجيل الدخول لإدارة إعدادات مزوّد الذكاء.",
  403: "لا تملك صلاحية إدارة مزوّد الذكاء — الدور المطلوب: مدير المنصة.",
  422: "قيم الإعدادات المرسلة غير صالحة.",
  500: "تعذّرت إدارة إعدادات الذكاء بسبب خطأ في الخادم.",
  503: "خدمة الذكاء غير متاحة مؤقتًا.",
};

const INVALID_VIEW_MESSAGE = "أعادت خدمة إعدادات الذكاء بيانات غير صالحة.";

export class AiSettingsApiError extends Error {
  readonly status: number | null;
  readonly code: string | null;

  constructor(message: string, status: number | null = null, code: string | null = null) {
    super(message);
    this.name = "AiSettingsApiError";
    this.status = status;
    this.code = code;
  }
}

function requireToken(): string {
  const token = getStoredToken();
  if (!token) throw new AiSettingsApiError(STATUS_MESSAGES[401], 401, "identity_required");
  return token;
}

function aiSettingsUrl(path = ""): string {
  return `${getApiBaseUrl()}/api/v1/ai/settings${path}`;
}

function requestHeaders(token?: string | null, contentType?: string): HeadersInit {
  return {
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(contentType ? { "Content-Type": contentType } : {}),
  };
}

function errorForStatus(status: number, code: string | null = null): AiSettingsApiError {
  return new AiSettingsApiError(
    STATUS_MESSAGES[status] ?? "تعذر إكمال عملية إعدادات الذكاء. حاول مرة أخرى.",
    status,
    code
  );
}

async function fetchAiSettings(input: RequestInfo | URL, init: RequestInit): Promise<Response> {
  try {
    return await fetch(input, init);
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new AiSettingsApiError("تعذر الاتصال بخدمة إعدادات الذكاء. تحقق من الشبكة ثم أعد المحاولة.");
  }
}

function isAIConnectionCheck(value: unknown): value is AIConnectionCheck {
  if (!value || typeof value !== "object") return false;
  const item = value as Partial<AIConnectionCheck>;
  return (
    typeof item.name === "string" &&
    typeof item.ok === "boolean" &&
    typeof item.detail === "string"
  );
}

function isAISettingsView(value: unknown): value is AISettingsView {
  if (!value || typeof value !== "object") return false;
  const item = value as Partial<AISettingsView>;
  return (
    typeof item.llm_provider === "string" &&
    typeof item.llm_model === "string" &&
    typeof item.embedding_model === "string" &&
    typeof item.embedding_model_is_default === "boolean" &&
    typeof item.embedding_dimensions === "number" &&
    Number.isInteger(item.embedding_dimensions) &&
    typeof item.ollama_base_url === "string" &&
    typeof item.openai_base_url === "string" &&
    typeof item.rag_score_threshold === "number" &&
    Array.isArray(item.supported_providers) &&
    item.supported_providers.every((provider) => typeof provider === "string") &&
    Boolean(item.provider_embedding_defaults) &&
    typeof item.provider_embedding_defaults === "object" &&
    Object.values(item.provider_embedding_defaults).every((model) => typeof model === "string") &&
    typeof item.can_persist === "boolean" &&
    (item.updated_at === null || typeof item.updated_at === "string") &&
    (item.updated_by === null || typeof item.updated_by === "string") &&
    typeof item.reindex_required === "boolean"
  );
}

function parseSettingsView(value: unknown): AISettingsView {
  if (!isAISettingsView(value)) {
    throw new AiSettingsApiError(INVALID_VIEW_MESSAGE);
  }
  return value;
}

function parseTestResult(value: unknown): AIConnectionTestResult {
  const item = value as Partial<AIConnectionTestResult> | null;
  const valid =
    item &&
    typeof item === "object" &&
    typeof item.provider === "string" &&
    typeof item.embedding_model === "string" &&
    Array.isArray(item.checks) &&
    item.checks.every((check) => isAIConnectionCheck(check)) &&
    typeof item.all_ok === "boolean";
  if (!valid) {
    throw new AiSettingsApiError(INVALID_VIEW_MESSAGE);
  }
  return value as AIConnectionTestResult;
}

/** قراءة العرض العام للإعدادات — لا يتطلب توكنًا لكن يُرفق عند وجوده. */
export async function getSettings(signal?: AbortSignal): Promise<AISettingsView> {
  const token = getStoredToken();
  const response = await fetchAiSettings(aiSettingsUrl(), {
    method: "GET",
    headers: requestHeaders(token),
    cache: "no-store",
    signal,
  });
  if (!response.ok) throw errorForStatus(response.status);
  return parseSettingsView(await response.json().catch(() => null));
}

/** تحديث جزئي للإعدادات — يتطلب Bearer لمدير المنصة، ويفشل مغلقًا بدونه. */
export async function updateSettings(payload: AISettingsUpdate): Promise<AISettingsView> {
  const token = requireToken();
  const response = await fetchAiSettings(aiSettingsUrl(), {
    method: "PUT",
    headers: requestHeaders(token, "application/json"),
    body: JSON.stringify(payload),
    cache: "no-store",
  });
  if (!response.ok) {
    if (response.status === 422) {
      const raw = (await response.json().catch(() => null)) as {
        detail?: { code?: unknown; message?: unknown };
      } | null;
      const detailMessage = raw?.detail?.message;
      const detailCode = raw?.detail?.code;
      throw new AiSettingsApiError(
        typeof detailMessage === "string" && detailMessage.trim()
          ? detailMessage
          : STATUS_MESSAGES[422],
        422,
        typeof detailCode === "string" && detailCode ? detailCode : "invalid_settings"
      );
    }
    throw errorForStatus(response.status);
  }
  return parseSettingsView(await response.json().catch(() => null));
}

async function parseErrorResponse(response: Response, fallbackCode: string): Promise<AiSettingsApiError> {
  if (response.status === 422) {
    const raw = (await response.json().catch(() => null)) as {
      detail?: { code?: unknown; message?: unknown };
    } | null;
    const message = raw?.detail?.message;
    const code = raw?.detail?.code;
    return new AiSettingsApiError(
      typeof message === "string" && message.trim()
        ? message
        : STATUS_MESSAGES[422],
      422,
      typeof code === "string" && code ? code : fallbackCode
    );
  }
  const error = errorForStatus(response.status);
  return error;
}

/** قراءة إعدادات النموذج المحفوظة للمؤسسة الحالية (بلا أي مفاتيح). */
export async function getOrganizationSettings(signal?: AbortSignal): Promise<AISettingsView> {
  const token = requireToken();
  const response = await fetchAiSettings(aiSettingsUrl("/organization"), {
    method: "GET",
    headers: requestHeaders(token),
    cache: "no-store",
    signal,
  });
  if (!response.ok) throw await parseErrorResponse(response, "invalid_settings");
  return parseSettingsView(await response.json().catch(() => null));
}

/** تحديث إعدادات النموذج للمؤسسة الحالية، والمفتاح يُرسل مرة واحدة ولا يُعاد. */
export async function updateOrganizationSettings(
  payload: TenantAISettingsUpdate
): Promise<AISettingsView> {
  const token = requireToken();
  const response = await fetchAiSettings(aiSettingsUrl("/organization"), {
    method: "PUT",
    headers: requestHeaders(token, "application/json"),
    body: JSON.stringify(payload),
    cache: "no-store",
  });
  if (!response.ok) throw await parseErrorResponse(response, "invalid_settings");
  return parseSettingsView(await response.json().catch(() => null));
}

/** فحص اتصال النموذج للمؤسسة الحالية (لا يرسل بيانات مؤسسة). */
export async function testOrganizationConnection(): Promise<AIConnectionTestResult> {
  const token = requireToken();
  const response = await fetchAiSettings(aiSettingsUrl("/organization/test"), {
    method: "POST",
    headers: requestHeaders(token),
    cache: "no-store",
  });
  if (!response.ok) throw await parseErrorResponse(response, "invalid_settings");
  return parseTestResult(await response.json().catch(() => null));
}

/** تفعيل Gemini وإرسال المفتاح إلى الذاكرة المؤقتة للخادم دون تخزينه. */
export async function configureGemini(payload: GeminiSettingsUpdate): Promise<AISettingsView> {
  const token = requireToken();
  const response = await fetchAiSettings(aiSettingsUrl("/gemini"), {
    method: "PUT",
    headers: requestHeaders(token, "application/json"),
    body: JSON.stringify(payload),
    cache: "no-store",
  });
  if (!response.ok) {
    if (response.status === 422) {
      const raw = (await response.json().catch(() => null)) as {
        detail?: { code?: unknown; message?: unknown };
      } | null;
      const message = raw?.detail?.message;
      throw new AiSettingsApiError(
        typeof message === "string" && message.trim() ? message : STATUS_MESSAGES[422],
        422,
        "invalid_gemini_settings"
      );
    }
    throw errorForStatus(response.status);
  }
  return parseSettingsView(await response.json().catch(() => null));
}

/** فحص حي لاتصال المزوّد والتضمين — يتطلب Bearer لمدير المنصة. */
export async function testConnection(): Promise<AIConnectionTestResult> {
  const token = requireToken();
  const response = await fetchAiSettings(aiSettingsUrl("/test"), {
    method: "POST",
    headers: requestHeaders(token),
    cache: "no-store",
  });
  if (!response.ok) throw errorForStatus(response.status);
  return parseTestResult(await response.json().catch(() => null));
}

export const aiSettingsApi = {
  getSettings,
  updateSettings,
  configureGemini,
  testConnection,
  getOrganizationSettings,
  updateOrganizationSettings,
  testOrganizationConnection,
};
