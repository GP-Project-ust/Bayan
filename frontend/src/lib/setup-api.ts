/** عميل واجهة التهيئة الأولية للنسخة المؤسسية الواحدة (/api/v1/setup). */

import { getApiBaseUrl } from "@/lib/chat/sse-client";
import { getStoredToken, TOKEN_KEY } from "@/lib/auth-token";

const USER_KEY = "bayan.auth.user";

export interface SetupStatus {
  initialized: boolean;
  setup_completed: boolean;
  requires_setup_token: boolean;
  tenant_id: string;
  institution_name: string;
  institution_type: "university" | "college" | "institute" | "organization";
  institution_logo_url: string;
  institution_description: string;
  ai_configured: boolean;
  db_configured: boolean;
  db_host_masked: string;
  db_name: string;
  allowed_views: string[];
}

export interface SetupDatabasePayload {
  dsn?: string;
  host?: string;
  port?: number;
  database?: string;
  username?: string;
  password?: string;
  sslmode?: "disable" | "allow" | "prefer" | "require";
  allowed_views?: string[];
}

export interface SetupDatabaseTestResult {
  ok: boolean;
  message: string;
  database: string;
  current_user: string;
  discovered_views: string[];
  discovered_tables: string[];
}

export interface SetupAIPayload {
  llm_provider: "ollama" | "openai" | "gemini" | "mock";
  llm_model?: string;
  embedding_model?: string;
  embedding_dimensions?: number;
  api_key?: string;
  openai_base_url?: string;
  ollama_base_url?: string;
}

export interface SetupAITestResult {
  ok?: boolean;
  checks?: Array<{ name: string; ok: boolean; detail: string }>;
  detail?: string;
}

async function setupRequest<T>(
  path: string,
  init: RequestInit = {},
  withAuth = false
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init.headers as Record<string, string> | undefined),
  };
  if (withAuth) {
    const token = getStoredToken();
    if (token) headers.Authorization = `Bearer ${token}`;
  }
  const res = await fetch(`${getApiBaseUrl()}/api/v1/setup${path}`, {
    ...init,
    headers,
  });
  if (!res.ok) {
    const raw = (await res.json().catch(() => ({}))) as {
      detail?: { message?: string } | string;
    };
    const msg =
      typeof raw?.detail === "string"
        ? raw.detail
        : raw?.detail?.message ?? `فشل الطلب (${res.status})`;
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export async function fetchSetupStatus(): Promise<SetupStatus | null> {
  try {
    return await setupRequest<SetupStatus>("/status", { method: "GET" }, false);
  } catch {
    return null;
  }
}

export async function bootstrapOwner(payload: {
  display_name: string;
  email: string;
  password: string;
  setup_token?: string;
}): Promise<{ token: string; setup: SetupStatus }> {
  const data = await setupRequest<{
    token: string;
    user: Record<string, unknown>;
    setup: SetupStatus;
  }>("/owner", { method: "POST", body: JSON.stringify(payload) }, false);
  if (typeof window !== "undefined" && data.token) {
    window.localStorage.setItem(TOKEN_KEY, data.token);
    if (data.user) {
      window.localStorage.setItem(USER_KEY, JSON.stringify(data.user));
    }
  }
  return { token: data.token, setup: data.setup };
}

export async function saveInstitution(payload: {
  institution_name: string;
  institution_type: "university" | "college" | "institute" | "organization";
  institution_logo_url?: string;
  institution_description?: string;
}): Promise<{ status: SetupStatus; generated_instructions: string }> {
  return setupRequest(
    "/institution",
    { method: "PUT", body: JSON.stringify(payload) },
    true
  );
}

export async function saveSetupAI(
  payload: SetupAIPayload
): Promise<{ ai: Record<string, unknown>; setup: SetupStatus }> {
  return setupRequest(
    "/ai",
    { method: "PUT", body: JSON.stringify(payload) },
    true
  );
}

export async function testSetupAI(): Promise<SetupAITestResult> {
  return setupRequest<SetupAITestResult>("/ai/test", { method: "POST" }, true);
}

export async function saveSetupDatabase(
  payload: SetupDatabasePayload
): Promise<Record<string, unknown>> {
  return setupRequest(
    "/database",
    { method: "PUT", body: JSON.stringify(payload) },
    true
  );
}

export async function testSetupDatabase(
  payload: SetupDatabasePayload
): Promise<SetupDatabaseTestResult> {
  return setupRequest(
    "/database/test",
    { method: "POST", body: JSON.stringify(payload) },
    true
  );
}

export async function completeSetup(): Promise<SetupStatus> {
  return setupRequest<SetupStatus>("/complete", { method: "POST" }, true);
}
