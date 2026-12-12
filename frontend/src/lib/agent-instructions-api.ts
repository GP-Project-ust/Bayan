import { getStoredToken } from "@/lib/auth";
import { getApiBaseUrl } from "@/lib/chat/sse-client";
import type {
  AgentInstructionsCatalog,
  AgentInstructionUpdate,
  AgentInstructionView,
} from "@/types/agent-instructions";

/**
 * عميل بوابة هندسة أوامر الوكلاء:
 * ‎GET  /api/v1/ai/agent-instructions
 * ‎PUT  /api/v1/ai/agent-instructions/{agent_key}
 * ‎POST /api/v1/ai/agent-instructions/{agent_key}/reset
 *
 * القراءة عامة (يُرفق التوكن عند وجوده)، والتعديل وإعادة التعيين يتطلمان
 * Bearer لمدير المنصة — بلا توكن نفشل مغلقاً قبل الشبكة برسالة عربية.
 */

const STATUS_MESSAGES: Record<number, string> = {
  400: "تعذر تنفيذ طلب هندسة الأوامر بسبب بيانات غير صالحة.",
  401: "يلزم تسجيل الدخول لإدارة أوامر الوكلاء.",
  403: "لا تملك صلاحية إدارة أوامر الوكلاء — الدور المطلوب: مدير المنصة.",
  404: "الوكيل المطلوب غير معروف في سجل الأوامر.",
  422: "قيمة التوجيهات المرسلة غير صالحة.",
  500: "تعذّرت إدارة أوامر الوكلاء بسبب خطأ في الخادم.",
  503: "خدمة هندسة الأوامر غير متاحة مؤقتًا.",
};

const INVALID_VIEW_MESSAGE = "أعادت خدمة هندسة الأوامر بيانات غير صالحة.";

export class AgentInstructionsApiError extends Error {
  readonly status: number | null;
  readonly code: string | null;

  constructor(message: string, status: number | null = null, code: string | null = null) {
    super(message);
    this.name = "AgentInstructionsApiError";
    this.status = status;
    this.code = code;
  }
}

function requireToken(): string {
  const token = getStoredToken();
  if (!token) throw new AgentInstructionsApiError(STATUS_MESSAGES[401], 401, "identity_required");
  return token;
}

function instructionsUrl(path = ""): string {
  return `${getApiBaseUrl()}/api/v1/ai/agent-instructions${path}`;
}

function requestHeaders(token?: string | null, contentType?: string): HeadersInit {
  return {
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(contentType ? { "Content-Type": contentType } : {}),
  };
}

function errorForStatus(status: number, code: string | null = null): AgentInstructionsApiError {
  return new AgentInstructionsApiError(
    STATUS_MESSAGES[status] ?? "تعذر إكمال عملية هندسة الأوامر. حاول مرة أخرى.",
    status,
    code
  );
}

async function fetchAgentInstructions(
  input: RequestInfo | URL,
  init: RequestInit
): Promise<Response> {
  try {
    return await fetch(input, init);
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new AgentInstructionsApiError(
      "تعذر الاتصال بخدمة هندسة الأوامر. تحقق من الشبكة ثم أعد المحاولة."
    );
  }
}

function isAgentInstructionView(value: unknown): value is AgentInstructionView {
  if (!value || typeof value !== "object") return false;
  const item = value as Partial<AgentInstructionView>;
  return (
    typeof item.agent_key === "string" &&
    typeof item.name === "string" &&
    typeof item.description === "string" &&
    typeof item.applies_to === "string" &&
    typeof item.instructions === "string" &&
    typeof item.default_instructions === "string" &&
    typeof item.is_default === "boolean" &&
    typeof item.can_persist === "boolean" &&
    (item.updated_at === null || typeof item.updated_at === "string") &&
    (item.updated_by === null || typeof item.updated_by === "string")
  );
}

function parseCatalog(value: unknown): AgentInstructionsCatalog {
  const item = value as Partial<AgentInstructionsCatalog> | null;
  const valid =
    item &&
    typeof item === "object" &&
    Array.isArray(item.agents) &&
    item.agents.length > 0 &&
    item.agents.every(isAgentInstructionView) &&
    typeof item.can_persist === "boolean";
  if (!valid) throw new AgentInstructionsApiError(INVALID_VIEW_MESSAGE);
  return item as AgentInstructionsCatalog;
}

function parseView(value: unknown): AgentInstructionView {
  if (!isAgentInstructionView(value)) throw new AgentInstructionsApiError(INVALID_VIEW_MESSAGE);
  return value;
}

async function parseErrorBody(response: Response): Promise<AgentInstructionsApiError> {
  if (response.status === 422) {
    const raw = (await response.json().catch(() => null)) as {
      detail?: { code?: unknown; message?: unknown };
    } | null;
    const detailMessage = raw?.detail?.message;
    const detailCode = raw?.detail?.code;
    return new AgentInstructionsApiError(
      typeof detailMessage === "string" && detailMessage.trim()
        ? detailMessage
        : STATUS_MESSAGES[422],
      422,
      typeof detailCode === "string" && detailCode ? detailCode : "invalid_instructions"
    );
  }
  return errorForStatus(response.status);
}

/** قراءة سجل توجيهات كل الوكلاء — لا يتطلب توكنًا لكن يُرفق عند وجوده. */
export async function getInstructions(signal?: AbortSignal): Promise<AgentInstructionsCatalog> {
  const token = getStoredToken();
  const response = await fetchAgentInstructions(instructionsUrl(), {
    method: "GET",
    headers: requestHeaders(token),
    cache: "no-store",
    signal,
  });
  if (!response.ok) throw errorForStatus(response.status);
  return parseCatalog(await response.json().catch(() => null));
}

/** تحديث توجيهات وكيل واحد — يتطلب Bearer لمدير المنصة. */
export async function updateInstructions(
  agentKey: string,
  payload: AgentInstructionUpdate
): Promise<AgentInstructionView> {
  const token = requireToken();
  const response = await fetchAgentInstructions(instructionsUrl(`/${encodeURIComponent(agentKey)}`), {
    method: "PUT",
    headers: requestHeaders(token, "application/json"),
    body: JSON.stringify(payload),
    cache: "no-store",
  });
  if (!response.ok) throw await parseErrorBody(response);
  return parseView(await response.json().catch(() => null));
}

/** إعادة توجيهات وكيل واحد إلى الافتراضية — يتطلب Bearer لمدير المنصة. */
export async function resetInstructions(agentKey: string): Promise<AgentInstructionView> {
  const token = requireToken();
  const response = await fetchAgentInstructions(
    instructionsUrl(`/${encodeURIComponent(agentKey)}/reset`),
    {
      method: "POST",
      headers: requestHeaders(token),
      cache: "no-store",
    }
  );
  if (!response.ok) throw await parseErrorBody(response);
  return parseView(await response.json().catch(() => null));
}

export const agentInstructionsApi = {
  getInstructions,
  updateInstructions,
  resetInstructions,
};
