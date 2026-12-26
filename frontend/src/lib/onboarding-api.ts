import { getApiBaseUrl } from "@/lib/chat/sse-client";
import { clearSession, getStoredToken } from "@/lib/auth";
import type {
  ActivationReadinessResponse,
  CreatedOrganizationResponse,
  OfficialCatalogEntry,
  OrganizationDetail,
  OrganizationSummary,
  SemanticSearchHit,
  SystemReadinessResponse,
} from "@/types/onboarding";

export class OnboardingApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function onboardingRequest<T>(
  path: string,
  options: {
    method?: string;
    body?: unknown;
    tenantId?: string;
  } = {}
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  if (options.tenantId) {
    headers["X-Bayan-Tenant-ID"] = options.tenantId;
  }
  // توكن الجلسة الحقيقية — عقد governance: بلا توكن يرد الخادم 401 (فشل مغلق)
  const token = getStoredToken();
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  const res = await fetch(`${getApiBaseUrl()}/api/v1/onboarding${path}`, {
    method: options.method ?? "GET",
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    cache: "no-store",
  });

  if (!res.ok) {
    const raw = await res.json().catch(() => ({}));
    const detail = raw?.detail ?? raw;
    const code = String(detail?.code ?? "api_error");
    if (res.status === 401 && (code === "identity_required" || code === "invalid_credentials")) {
      // انتهت الجلسة — تنظيف محلي والعودة لصفحة الدخول
      clearSession();
      if (typeof window !== "undefined") {
        window.location.href = `/login?next=${encodeURIComponent(window.location.pathname || "/admin/onboarding")}`;
      }
    }
    throw new OnboardingApiError(
      res.status,
      code,
      String(detail?.message ?? detail ?? `خطأ HTTP ${res.status}`)
    );
  }
  return (await res.json()) as T;
}

export const onboardingApi = {
  getSystemReadiness: () => onboardingRequest<SystemReadinessResponse>("/readiness"),

  listOrganizations: (includeArchived = false) =>
    onboardingRequest<OrganizationSummary[]>(
      `/organizations?include_archived=${includeArchived ? "true" : "false"}`
    ),

  createOrganization: (payload: {
    tenant_id?: string;
    name: string;
    sector?: string;
    initial_admin_name?: string;
    initial_admin_email: string;
    initial_admin_password?: string;
    reuse_existing_admin?: boolean;
    owner_name?: string;
    owner_email?: string;
    goals?: string;
    operator_name: string;
  }) => onboardingRequest<CreatedOrganizationResponse>("/organizations", { method: "POST", body: payload }),

  getOrganization: (orgId: string) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}`, { tenantId: orgId }),

  approveIntake: (orgId: string, operator_name: string) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}/intake/approve`, {
      method: "POST",
      tenantId: orgId,
      body: { operator_name },
    }),

  addSource: (
    orgId: string,
    payload: {
      name: string;
      engine: string;
      host?: string;
      port?: number;
      database: string;
      schema?: string;
      username?: string;
      read_only: boolean;
      ssl_mode?: string;
    }
  ) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}/sources`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  testSource: (orgId: string, sourceId: string, payload: { operator_name: string; password: string }) =>
    onboardingRequest<{ organization: OrganizationDetail; connection_test: Record<string, unknown> }>(
      `/organizations/${orgId}/sources/${sourceId}/test`,
      { method: "POST", tenantId: orgId, body: payload }
    ),

  removeSource: (orgId: string, sourceId: string) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}/sources/${sourceId}`, {
      method: "DELETE",
      tenantId: orgId,
    }),

  startDiscovery: (
    orgId: string,
    payload: {
      operator_name: string;
      passwords?: Record<string, string>;
      source_ids?: string[];
      generate_ai_proposals?: boolean;
      approve_external_ai?: boolean;
    }
  ) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}/discovery/start`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  reviewDomain: (
    orgId: string,
    domainId: string,
    payload: { decision: string; operator_name: string; name_ar?: string; description?: string; note?: string }
  ) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}/domains/${domainId}/review`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  analyzeDomains: (
    orgId: string,
    payload: { operator_name: string; use_ai?: boolean; approve_external_ai?: boolean }
  ) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}/domains/analyze`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  moveTableToDomain: (
    orgId: string,
    payload: { table_ref: string; target_domain_id: string; operator_name: string }
  ) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}/domains/move-table`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  mergeDomains: (
    orgId: string,
    payload: { domain_ids: string[]; name_ar: string; description: string; operator_name: string }
  ) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}/domains/merge`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  bulkApproveStage: (orgId: string, stage: "domains" | "concepts" | "relationships", operator_name: string) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}/stages/${stage}/approve-all`, {
      method: "POST",
      tenantId: orgId,
      body: { operator_name },
    }),

  generateConcepts: (
    orgId: string,
    payload: { operator_name: string; regenerate?: boolean; use_ai?: boolean; approve_external_ai?: boolean }
  ) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}/concepts/generate`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  reviewConcept: (
    orgId: string,
    conceptId: string,
    payload: {
      decision: string;
      operator_name: string;
      name_ar?: string;
      description?: string;
      synonyms?: string[];
      synonyms_en?: string[];
      classification?: string;
      note?: string;
    }
  ) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}/concepts/${conceptId}/review`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  analyzeRelationships: (orgId: string, payload: { operator_name: string; use_ai?: boolean; approve_external_ai?: boolean }) =>
    onboardingRequest<Record<string, unknown>>(`/organizations/${orgId}/relationships/analyze`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  reviewRelationship: (orgId: string, relId: string, payload: { decision: string; operator_name: string; note?: string }) =>
    onboardingRequest<Record<string, unknown>>(`/organizations/${orgId}/relationships/${relId}/review`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  createManualRelationship: (
    orgId: string,
    payload: {
      source_column_refs: string[];
      target_column_refs: string[];
      cardinality: string;
      label: string;
      rationale: string;
      operator_name: string;
    }
  ) =>
    onboardingRequest<Record<string, unknown>>(`/organizations/${orgId}/relationships/manual`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  resolveEscalation: (
    orgId: string,
    escalationId: string,
    payload: { decision: "confirm" | "dismiss"; operator_name: string; note?: string }
  ) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}/escalations/${escalationId}/resolve`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  resetStage: (orgId: string, stageRef: string, payload: { operator_name: string; reason: string; confirm: boolean }) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}/stages/${stageRef}/reset`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  getActivationReadiness: (orgId: string) =>
    onboardingRequest<ActivationReadinessResponse>(`/organizations/${orgId}/activation/readiness`, {
      tenantId: orgId,
    }),

  activateOrganization: (orgId: string, payload: { operator_name: string; handover_note?: string }) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}/activate`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  getOfficialCatalog: (orgId: string) =>
    onboardingRequest<OfficialCatalogEntry[]>(`/organizations/${orgId}/catalog`, { tenantId: orgId }),

  semanticSearch: (orgId: string, query: string) =>
    onboardingRequest<SemanticSearchHit[]>(
      `/organizations/${orgId}/semantic-search?q=${encodeURIComponent(query)}`,
      { tenantId: orgId }
    ),

  monitorSchema: (
    orgId: string,
    payload: { operator_name: string; passwords?: Record<string, string>; source_ids?: string[] }
  ) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}/monitor`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  decideSchemaChange: (
    orgId: string,
    changeId: string,
    payload: { decision: string; operator_name: string; note?: string; updated_label_ar?: string }
  ) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}/schema-changes/${changeId}/decision`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  syncSemanticCatalog: (orgId: string, operator_name: string) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}/sync`, {
      method: "POST",
      tenantId: orgId,
      body: { operator_name },
    }),

  archiveOrganization: (orgId: string, operator_name: string) =>
    onboardingRequest<OrganizationDetail>(`/organizations/${orgId}/archive`, {
      method: "POST",
      tenantId: orgId,
      body: { operator_name },
    }),

  bootstrapCurrent: () =>
    onboardingRequest<{
      organization_id: string;
      data_source_id: string | null;
      already_existed: boolean;
      source_attached: boolean;
      organization: OrganizationDetail;
    }>("/bootstrap-current", {
      method: "POST",
      body: {},
    }),

  autoAnalyze: (
    orgId: string,
    payload: {
      operator_name?: string;
      use_ai?: boolean;
      passwords?: Record<string, string>;
      source_ids?: string[];
    } = {}
  ) =>
    onboardingRequest<{
      organization: OrganizationDetail;
      readiness: ActivationReadinessResponse;
      steps: { step: string; status: string; message: string }[];
      ai_used: boolean;
      ai_provider: string;
      ai_model: string;
      warnings: string[];
    }>(`/organizations/${orgId}/auto-analyze`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  autoActivate: (
    orgId: string,
    payload: { operator_name?: string; handover_note?: string } = {}
  ) =>
    onboardingRequest<{
      organization: OrganizationDetail;
      readiness: ActivationReadinessResponse;
      catalog_count: number;
      pgvector_enabled: boolean;
      state_backend: string;
    }>(`/organizations/${orgId}/auto-activate`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  startSmartIndex: (
    orgId: string,
    payload: {
      passwords?: Record<string, string>;
      use_ai?: boolean;
      active_tables_only?: boolean;
      purge_retired?: boolean;
      handover_note?: string;
    } = {}
  ) =>
    onboardingRequest<{
      organization_id: string;
      job_id: string | null;
      status: "idle" | "running" | "completed" | "failed";
      progress_pct: number;
      step_label: string;
      cards_indexed: number;
      retired_cleaned: number;
      total_discovered: number;
      warnings: string[];
      error: string | null;
      updated_at: string | null;
    }>(`/organizations/${orgId}/smart-index`, {
      method: "POST",
      tenantId: orgId,
      body: payload,
    }),

  getSmartIndexStatus: (orgId: string) =>
    onboardingRequest<{
      organization_id: string;
      job_id: string | null;
      status: "idle" | "running" | "completed" | "failed";
      progress_pct: number;
      step_label: string;
      cards_indexed: number;
      retired_cleaned: number;
      total_discovered: number;
      warnings: string[];
      error: string | null;
      updated_at: string | null;
      cards: {
        technical_name: string;
        label_ar: string;
        entry_type: string;
        columns_count: number;
        relationships_count: number;
        sample_values_count: number;
        approximate_row_count?: number | null;
      }[];
      pgvector_enabled: boolean;
      state_backend: string;
      organization_status: string | null;
    }>(`/organizations/${orgId}/smart-index/status`, {
      tenantId: orgId,
    }),
};
