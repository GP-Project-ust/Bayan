/**
 * أنواع مشتركة لواجهة بيان البرمجية وعقود المحادثة الدستورية (SSE).
 */

export interface ComponentStatus {
  [name: string]: "up" | "down";
}

export interface HealthResponse {
  status: "ok" | "degraded";
  version: string;
  components: ComponentStatus;
}

/** حالة تنفيذ الوكيل */
export type AgentStatus = "done" | "failed" | "skipped" | string;

/**
 * عقد أثر تنفيذ الوكيل (AgentTraceEntry)
 * متطابق حرفياً مع backend/app/schemas/chat.py و backend/app/core/events.py
 */
export interface AgentTraceEntry {
  agent: string;
  note: string;
  status?: AgentStatus;
  sql?: string | null;
  rows_count?: number | null;
  duration_ms?: number | null;
}

/**
 * عقد المصدر المرجعي المسترجع في مسار RAG (CitationItem — Sprint 2)
 * متطابق حرفياً مع backend/app/schemas/chat.py: CitationItem
 */
export interface CitationItem {
  doc_id: string;
  doc_title: string;
  section?: string | null;
  page?: number | null;
  excerpt: string;
  score?: number | null;
}

/**
 * جدول نتائج الاستعلام (TablePayload)
 * متطابق حرفياً مع backend/app/schemas/chat.py
 */
export interface TablePayload {
  columns: string[];
  rows: unknown[][];
  truncated: boolean;
}

/**
 * عنصر قيمة شاذة مكتشفة إحصائياً (OutlierItem — Sprint 3 / FR-22)
 * متطابق حرفياً مع backend/app/schemas/chat.py: OutlierItem
 */
export interface OutlierItem {
  row_label: string;
  column: string;
  value: number;
  score?: number | null;
  reason?: string;
}

/**
 * مخرجات وكيل المحلل الإحصائية (AnalysisPayload — Sprint 3 / UC-03)
 * متطابق حرفياً مع backend/app/schemas/chat.py: AnalysisPayload
 */
export interface AnalysisPayload {
  summary?: string;
  metric_labels?: Record<string, string>;
  partial?: boolean;
  metrics?: Record<string, number | string>;
  outliers?: OutlierItem[];
  trend?: string | null;
}

/** نوع الرسم البياني المعتمد وفق وثيقة التصميم */
export type ChartType = "bar" | "line" | "pie" | "scatter";

/**
 * مواصفة الرسم البياني التلقائي (ChartPayload — Sprint 3 / FR-23, FR-25)
 * متطابق حرفياً مع backend/app/schemas/chat.py: ChartPayload
 */
export interface ChartPayload {
  chart_type: ChartType;
  title: string;
  x_label?: string;
  y_label?: string;
  labels?: string[];
  values?: number[];
  series_name?: string;
}

/** صيغ ملفات التقارير الرسمية المعتمدة */
export type ReportFormat = "docx" | "pdf" | "xlsx" | "csv";

/** مؤشر رئيسي داخل التقرير المهيكل — متطابق مع backend/app/schemas/chat.py */
export interface ReportMetric {
  key: string;
  label: string;
  value: number | string;
  formatted?: string;
}

/** جدول تفصيلي داخل التقرير المهيكل */
export interface ReportTable {
  title?: string;
  columns: string[];
  column_labels?: string[];
  rows: unknown[][];
  truncated?: boolean;
}

/** قسم منطقي من أقسام التقرير */
export interface ReportSection {
  id: string;
  title: string;
  kind: string;
  text?: string;
}

/** مصدر بيانات أو مرجع لائحي معروض في التقرير */
export interface ReportSource {
  kind: string;
  name: string;
  detail?: string;
}

/** عقد التقرير المهيكل المعروض في الواجهة العربية — متطابق مع ReportDocument */
export interface ReportDocument {
  report_id?: string | null;
  title: string;
  description?: string;
  language?: string;
  direction?: "rtl" | "ltr";
  status?: "ready" | "partial" | "failed";
  generated_at: string;
  period?: string | null;
  summary?: string;
  metrics?: ReportMetric[];
  charts?: ChartPayload[];
  tables?: ReportTable[];
  sections?: ReportSection[];
  conclusions?: string[];
  sources?: ReportSource[];
  limitations?: string[];
}

/**
 * ملف تقرير رسمي جاهز للتنزيل ينتجه وكيل التقارير (ReportArtifact — Sprint 3 / UC-03, FR-24)
 * متطابق حرفياً مع backend/app/schemas/chat.py: ReportArtifact
 */
export interface ReportArtifact {
  report_id: string;
  title: string;
  filename: string;
  format?: ReportFormat;
  download_url: string;
}

/**
 * دور واحد من سياق المحادثة السابق — يُرسل ليفهم المشرف الإحالات والضمائر
 * متطابق مع backend/app/schemas/chat.py: ChatTurn
 */
export interface ChatTurn {
  role: "user" | "assistant";
  content: string;
}

/**
 * طلب المحادثة الموجه إلى /api/v1/chat/stream
 * متطابق مع backend/app/schemas/chat.py: ChatRequest
 */
export interface SceneTable {
  ref: string;
  name: string;
  schema_qualified_name: string;
  label_ar: string;
}

export interface SceneColumn {
  name: string;
  label_ar: string;
  data_type: string;
  semantic_type: string;
  classification: string;
}

/** مشهد معتمد/مكتشف كما يعيده الخادم لحساب المستخدم أو للمسؤول. */
export interface SceneItem {
  id: string;
  scene_id: string;
  technical_name: string;
  name_ar: string;
  description: string;
  source_id: string;
  source_name: string;
  schema_name?: string;
  tables: SceneTable[];
  table_names: string[];
  columns?: SceneColumn[];
  classification: string;
  status: string;
  approved: boolean;
  concept_id?: string | null;
  dependencies_missing?: boolean;
}

export interface ChatRequest {
  question: string;
  conversation_id?: string | null;
  /** آخر أدوار المحادثة السابقة (بحد 10) — لفهم الإحالات والضمائر */
  history?: ChatTurn[];
  /** معرّف المشهد المعتمد المختار لهذا السؤال */
  scene_id?: string | null;
}

/**
 * حمولة حدث meta في تدفق SSE
 * متطابق مع backend/app/core/events.py: MetaPayload
 */
export interface MetaPayload {
  conversation_id: string;
  provider: string;
  model: string;
  mode: string;
  scene_id?: string | null;
  scene_name?: string | null;
  scene_tables?: string[];
}

/**
 * حمولة حدث agent_end في تدفق SSE
 * متطابق مع backend/app/core/events.py: AgentEndPayload
 */
export interface AgentEndPayload {
  agent: string;
  status: AgentStatus;
  note: string;
  sql?: string | null;
  rows_count?: number | null;
  duration_ms?: number | null;
}

/**
 * حمولة حدث final في تدفق SSE
 * متطابق مع backend/app/core/events.py: FinalPayload
 */
export interface FinalPayload {
  conversation_id: string;
  report_error?: string | null;
  answer: string;
  route: string;
  agents: string[];
  table?: TablePayload | null;
  citations?: CitationItem[];
  analysis?: AnalysisPayload | null;
  chart?: ChartPayload | null;
  report?: ReportArtifact | null;
  reports?: ReportArtifact[];
  report_document?: ReportDocument | null;
  scene_id?: string | null;
  scene_name?: string | null;
  scene_tables?: string[];
}

/**
 * حمولة حدث error في تدفق SSE
 * متطابق مع backend/app/core/events.py: ErrorPayload
 */
export interface ErrorPayload {
  code: string;
  message: string;
}

/**
 * استجابة المحادثة العادية غير المتدفقة
 */
export interface ChatResponse {
  conversation_id: string;
  report_error?: string | null;
  question: string;
  answer: string;
  route: string;
  agent_trace: AgentTraceEntry[];
  table?: TablePayload | null;
  citations?: CitationItem[];
  analysis?: AnalysisPayload | null;
  chart?: ChartPayload | null;
  report?: ReportArtifact | null;
  reports?: ReportArtifact[];
  report_document?: ReportDocument | null;
}

/**
 * دوال الاستدعاء الرجعي لأحداث SSE
 */
export interface SSEEventCallbacks {
  onMeta?: (data: MetaPayload) => void;
  onAgentEnd?: (data: AgentEndPayload) => void;
  onFinal?: (data: FinalPayload) => void;
  onError?: (data: ErrorPayload) => void;
  onDisconnect?: (reason: string) => void;
}

/**
 * نموذج رسالة المحادثة في واجهة المستخدم
 */
export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  timestamp: number;
  table?: TablePayload | null;
  citations?: CitationItem[];
  analysis?: AnalysisPayload | null;
  chart?: ChartPayload | null;
  report?: ReportArtifact | null;
  reports?: ReportArtifact[];
  reportDocument?: ReportDocument | null;
  reportError?: string | null;
  agentTrace?: AgentTraceEntry[];
  route?: string;
  agents?: string[];
  durationMs?: number | null;
  isStreaming?: boolean;
  /** Set when the reader stopped the stream before the answer completed. */
  stopped?: boolean;
  error?: ErrorPayload | null;
}
