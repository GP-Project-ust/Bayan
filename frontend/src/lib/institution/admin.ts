import type { AuthPrincipal } from "@/lib/auth";
import { getStoredToken } from "@/lib/auth-token";
import { getApiBaseUrl } from "@/lib/chat/sse-client";

export const roles = {
  owner: "مسؤول تقنية المعلومات",
  admin: "مسؤول تقنية المعلومات",
  user: "مستخدم",
  analyst: "محلل (سابق)",
  viewer: "مشاهد (سابق)",
} as const;
export type Role = keyof typeof roles;

export const PRIMARY_ROLES = [
  { id: "user" as const, label: "مستخدم", description: "صلاحيات مخصصة يحددها مسؤول تقنية المعلومات" },
  { id: "admin" as const, label: "مسؤول تقنية المعلومات", description: "صلاحيات كاملة على التهيئة والمستخدمين والمصادر والمحادثة" },
] as const;

export interface PermissionOption {
  id: string;
  label_ar: string;
  description_ar: string;
}

export const USER_PERMISSIONS: PermissionOption[] = [
  {
    id: "chat.use",
    label_ar: "المحادثة الذكية",
    description_ar: "طرح الأسئلة والاستعلام من الوكلاء الذكيين",
  },
  {
    id: "reports.create",
    label_ar: "إنشاء التقارير",
    description_ar: "توليد وتحميل تقارير Word وPDF وExcel الرسمية",
  },
  {
    id: "documents.read",
    label_ar: "قراءة اللوائح والمستندات",
    description_ar: "البحث والاستشهاد من مستندات قاعدة المعرفة",
  },
  {
    id: "documents.upload",
    label_ar: "رفع وإدارة المستندات",
    description_ar: "رفع اللوائح والملفات الجديدة وفهرستها في قاعدة المعرفة",
  },
  {
    id: "conversations.export",
    label_ar: "تحميل التقارير وتصدير المحادثات",
    description_ar: "تحميل ملفات التقارير (Word/PDF/Excel) وتصدير سجل المحادثات",
  },
];

export const USER_PERMISSION_LABELS: Record<string, string> = Object.fromEntries(
  USER_PERMISSIONS.map((p) => [p.id, p.label_ar]),
);

export const USER_PERMISSION_PRESETS = [
  {
    id: "analyst_preset",
    label: "صلاحيات محلل بيانات",
    permissions: [
      "chat.use",
      "reports.create",
      "documents.read",
      "documents.upload",
      "conversations.export",
    ],
  },
  {
    id: "query_preset",
    label: "صلاحيات استعلام وتقارير فقط",
    permissions: ["chat.use", "reports.create", "documents.read", "conversations.export"],
  },
] as const;

export const events = {
  "member.create": "إضافة مستخدم",
  "member.update": "تعديل صلاحيات مستخدم",
  "member.list": "عرض المستخدمين",
  "grant.approve": "منح صلاحية",
  "grant.revoke": "سحب صلاحية",
  "audit.read": "عرض السجل",
  "audit.export": "تصدير السجل",
  "sql.query": "استعلام بيانات",
  "chat.invoke": "محادثة",
  "chat.stream": "بث محادثة",
  "document.read": "قراءة مستند",
  "source.check": "فحص مصدر",
  "catalog.preview": "معاينة الفهرسة",
  "catalog.reindex": "إعادة الفهرسة",
} as const;
export const decisions = {
  allowed: "مسموح",
  denied: "ممنوع",
  rejected: "مرفوض",
  failed: "فشل",
  cancelled: "ملغى",
} as const;

export type Member = {
  user_id: string;
  membership_id: string;
  display_name: string;
  email: string;
  role: Role | null;
  permissions?: string[];
  allowed_views: string[];
  is_active: boolean;
  account_active: boolean;
  membership_active: boolean;
};

export type AuditEvent = {
  event_id: string;
  occurred_at: string;
  actor: string;
  event_type: keyof typeof events;
  decision: keyof typeof decisions;
  rows_count: number;
  duration_ms: number;
  request_id: string | null;
  target_user_id: string | null;
  sql_query: string | null;
  agent_trace: { agent: string; status: string; duration_ms: number }[];
};

export function isManager(user: AuthPrincipal) {
  return user.roles.length === 1 && ["owner", "admin"].includes(user.roles[0]);
}
export function canEdit(user: AuthPrincipal, member: Member) {
  return (
    isManager(user) &&
    user.user_id !== member.user_id &&
    member.role !== null &&
    (member.role !== "owner" || user.roles.includes("owner"))
  );
}
export function viewNames(text: string) {
  return Array.from(new Set(text.split(/[,،\n]/u).map((s) => s.trim()).filter(Boolean)));
}
export type Filters = {
  user_id: string;
  event_type: string;
  decision: string;
  date_from: string;
  date_to: string;
};
export const emptyFilters: Filters = {
  user_id: "",
  event_type: "",
  decision: "",
  date_from: "",
  date_to: "",
};
export const pageSize = 20;
export function auditQuery(filters: Filters, offset: number, boundary: string, exportPage = false) {
  const params = new URLSearchParams({
    limit: String(pageSize + (exportPage ? 0 : 1)),
    offset: String(offset),
  });
  for (const [key, value] of Object.entries(filters)) if (value.trim()) params.set(key, value.trim());
  if (boundary) params.set("as_of", boundary);
  return params.toString();
}
export class AdminError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}
const errorMessages: Record<number, string> = {
  401: "انتهت الجلسة. سجّل الدخول مجددًا.",
  403: "لا تملك صلاحية تنفيذ هذه العملية.",
  404: "تعذّر العثور على المستخدم داخل المؤسسة.",
  409: "تعذّر حفظ العضو. راجع البريد والعضوية.",
  422: "راجع الحقول وأسماء المشاهد المسموحة.",
  503: "الخدمة غير متاحة مؤقتًا.",
};
async function responseError(res: Response) {
  const fallback = errorMessages[res.status] ?? "تعذر إتمام الطلب.";
  if (res.status !== 422 && res.status !== 409) return new AdminError(res.status, fallback);
  const body = await res.json().catch(() => null);
  const detail = body?.detail;
  const message = detail && typeof detail === "object" ? detail.message : null;
  if (typeof message === "string" && message.trim() && message.length <= 300) {
    return new AdminError(res.status, message.trim());
  }
  return new AdminError(res.status, fallback);
}
export async function request(path: string, init: RequestInit = {}) {
  const token = getStoredToken();
  if (!token) throw new AdminError(401, "سجّل الدخول للمتابعة.");
  const headers = new Headers(init.headers);
  headers.set("Authorization", "Bearer " + token);
  if (init.body) headers.set("Content-Type", "application/json");
  const res = await fetch(getApiBaseUrl() + "/api/v1" + path, { ...init, headers, cache: "no-store" });
  if (!res.ok) throw await responseError(res);
  return res;
}
export function errorText(error: unknown) {
  return error instanceof AdminError
    ? error.message
    : "تعذر الاتصال بخادم بيان. تحقق من الاتصال وحاول مجددًا.";
}
