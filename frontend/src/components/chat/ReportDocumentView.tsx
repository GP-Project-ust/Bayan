"use client";

import { useId } from "react";
import { Download, FileText } from "lucide-react";
import type { ReportArtifact, ReportDocument, ReportTable } from "@/types";
import { CHART_TYPE_LABELS, ChartView, hasRenderableChart } from "./AnalystInsights";

interface ReportDocumentViewProps {
  document: ReportDocument;
  artifacts?: ReportArtifact[];
  downloadBusy?: boolean;
  downloadingFormat?: string;
  downloadError?: string;
  onDownload?: (artifact: ReportArtifact) => void;
}

const numberFormat = new Intl.NumberFormat("ar", { maximumFractionDigits: 2 });
const dateFormat = new Intl.DateTimeFormat("ar", { dateStyle: "long", timeStyle: "short" });

const STATUS_LABELS: Record<string, string> = {
  ready: "مكتمل",
  partial: "جزئي",
  failed: "تعذر الإنشاء",
};

const SECTION_FALLBACK_TITLES: Record<string, string> = {
  summary: "الملخص التنفيذي",
  metrics: "المؤشرات الرئيسية",
  charts: "التصورات البيانية",
  table: "الجدول التفصيلي",
  insights: "النتائج والاستنتاجات",
  notes: "الملاحظات والقيود",
  sources: "مصادر البيانات",
};

function formatDate(value?: string) {
  if (!value) return "—";
  const moment = new Date(value);
  if (Number.isNaN(moment.getTime())) return value;
  return dateFormat.format(moment);
}

function formatCell(value: unknown) {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "number") return Number.isFinite(value) ? numberFormat.format(value) : "—";
  if (typeof value === "boolean") return value ? "نعم" : "لا";
  return String(value);
}

function sectionOrder(document: ReportDocument): { kind: string; title: string }[] {
  if (Array.isArray(document.sections) && document.sections.length > 0) {
    return document.sections.map((section) => ({
      kind: section.kind || section.id,
      title: section.title || SECTION_FALLBACK_TITLES[section.kind || section.id] || section.id,
    }));
  }
  const present: Record<string, boolean> = {
    summary: Boolean(document.summary?.trim()),
    metrics: Boolean(document.metrics?.length),
    charts: Boolean(document.charts?.length),
    table: Boolean(document.tables?.length),
    insights: Boolean(document.conclusions?.length),
    notes: Boolean(document.limitations?.length),
    sources: Boolean(document.sources?.length),
  };
  return Object.keys(present)
    .filter((kind) => present[kind])
    .map((kind) => ({ kind, title: SECTION_FALLBACK_TITLES[kind] }));
}

function ReportTableBlock({ table }: { table: ReportTable }) {
  const columns = Array.isArray(table.columns) ? table.columns : [];
  const rows = Array.isArray(table.rows) ? table.rows : [];
  const labels = Array.isArray(table.column_labels) && table.column_labels.length === columns.length
    ? table.column_labels
    : columns;
  const columnCount = Math.max(columns.length, rows.reduce((max, row) => Math.max(max, Array.isArray(row) ? row.length : 0), 0));
  if (columnCount === 0) return null;

  return (
    <div className="cx-reportdoc-table-block">
      {table.title && <h4 className="cx-reportdoc-table-title">{table.title}</h4>}
      <div
        className="cx-reportdoc-table-wrap"
        tabIndex={0}
        role="region"
        aria-label={table.title || "جدول نتائج التقرير"}
      >
        <table className="cx-reportdoc-table" dir="rtl">
          <thead>
            <tr>
              {Array.from({ length: columnCount }).map((_, index) => (
                <th key={`head-${index}`} scope="col">
                  {labels[index] ?? columns[index] ?? "—"}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, rowIndex) => {
              const cells = Array.isArray(row) ? row : [row];
              return (
                <tr key={`row-${rowIndex}`}>
                  {Array.from({ length: columnCount }).map((_, cellIndex) => {
                    const value = cells[cellIndex];
                    return (
                      <td
                        key={`cell-${rowIndex}-${cellIndex}`}
                        className={typeof value === "number" ? "is-num" : undefined}
                      >
                        {formatCell(value)}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
            {rows.length === 0 && (
              <tr>
                <td colSpan={columnCount} className="is-empty">لا توجد بيانات.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {table.truncated && (
        <p className="cx-reportdoc-inline-note" role="status">
          النتائج مقتطعة؛ يعرض الجدول الصفوف المستلمة فقط.
        </p>
      )}
    </div>
  );
}

export function ReportDocumentView({
  document,
  artifacts = [],
  downloadBusy = false,
  downloadingFormat = "",
  downloadError = "",
  onDownload,
}: ReportDocumentViewProps) {
  const rawId = useId();
  const id = rawId.replace(/[^a-zA-Z0-9_-]/g, "");
  const status = document.status || "ready";
  const statusLabel = STATUS_LABELS[status] ?? status;
  const ordered = sectionOrder(document);
  const titleId = `report-title-${id}`;

  const renderBody = (kind: string) => {
    switch (kind) {
      case "summary":
        return document.summary ? (
          <p className="cx-reportdoc-summary">{document.summary}</p>
        ) : null;
      case "metrics":
        return document.metrics?.length ? (
          <dl className="cx-reportdoc-metrics">
            {document.metrics.map((metric) => (
              <div className="cx-reportdoc-metric" key={metric.key}>
                <dt>{metric.label}</dt>
                <dd>
                  <bdi>{metric.formatted || formatCell(metric.value)}</bdi>
                </dd>
              </div>
            ))}
          </dl>
        ) : null;
      case "charts": {
        const renderable = (document.charts || []).filter((chart) => hasRenderableChart(chart));
        if (renderable.length === 0) {
          return document.charts?.length ? (
            <p className="cx-chart-unavailable">لا تتوفر بيانات كافية أو مناسبة لإنشاء رسم بياني لهذه النتيجة.</p>
          ) : null;
        }
        return (
          <div className="cx-reportdoc-charts">
            {renderable.map((chart, index) => (
              <figure className="cx-chart-card" key={`${chart.title}-${index}`}>
                <div className="cx-chart-head">
                  <figcaption className="cx-chart-title">{chart.title}</figcaption>
                  <span className="cx-chart-badge">
                    {CHART_TYPE_LABELS[chart.chart_type] ?? chart.chart_type}
                  </span>
                </div>
                <ChartView chart={chart} />
              </figure>
            ))}
          </div>
        );
      }
      case "table":
        return document.tables?.length ? (
          <div className="cx-reportdoc-tables">
            {document.tables.map((table, index) => (
              <ReportTableBlock key={`${table.title || "table"}-${index}`} table={table} />
            ))}
          </div>
        ) : null;
      case "insights":
        return document.conclusions?.length ? (
          <ol className="cx-reportdoc-list cx-reportdoc-insights">
            {document.conclusions.map((item, index) => (
              <li key={`conclusion-${index}`}>{item}</li>
            ))}
          </ol>
        ) : null;
      case "notes":
        return document.limitations?.length ? (
          <ul className="cx-reportdoc-list cx-reportdoc-notes">
            {document.limitations.map((item, index) => (
              <li key={`limitation-${index}`}>{item}</li>
            ))}
          </ul>
        ) : null;
      case "sources":
        return document.sources?.length ? (
          <ul className="cx-reportdoc-sources">
            {document.sources.map((source, index) => (
              <li key={`source-${index}`}>
                <strong>{source.name}</strong>
                {source.detail && <span>{source.detail}</span>}
              </li>
            ))}
          </ul>
        ) : null;
      default:
        return null;
    }
  };

  const sections = ordered
    .map(({ kind, title }, index) => ({ kind, title, body: renderBody(kind), index }))
    .filter((section) => section.body !== null);

  return (
    <article
      className="cx-reportdoc"
      dir={document.direction === "ltr" ? "ltr" : "rtl"}
      lang={document.language || "ar"}
      aria-labelledby={titleId}
    >
      <header className="cx-reportdoc-head">
        <div className="cx-reportdoc-heading">
          <span className="cx-reportdoc-kicker">
            <FileText size={15} aria-hidden="true" />
            تقرير بيان
          </span>
          <h2 id={titleId}>{document.title}</h2>
          {document.description && <p className="cx-reportdoc-desc">{document.description}</p>}
          <dl className="cx-reportdoc-meta">
            <div>
              <dt>تاريخ الإنشاء</dt>
              <dd>
                <time dateTime={document.generated_at}>{formatDate(document.generated_at)}</time>
              </dd>
            </div>
            {document.period && (
              <div>
                <dt>الفترة الزمنية</dt>
                <dd>{document.period}</dd>
              </div>
            )}
            <div>
              <dt>حالة التقرير</dt>
              <dd>
                <span className={`cx-reportdoc-status is-${status}`}>{statusLabel}</span>
              </dd>
            </div>
          </dl>
        </div>

        {artifacts.length > 0 && (
          <div className="cx-reportdoc-actions" aria-label="خيارات تصدير التقرير">
            <span className="cx-reportdoc-actions-label">تصدير التقرير</span>
            <div className="cx-reportdoc-options">
              {artifacts.map((artifact) => (
                <button
                  key={`${artifact.format}-${artifact.report_id}`}
                  type="button"
                  className="cx-report-download"
                  onClick={() => onDownload?.(artifact)}
                  disabled={downloadBusy}
                >
                  <Download size={15} aria-hidden="true" />
                  <span>
                    {downloadBusy && downloadingFormat === artifact.format
                      ? "جارٍ التنزيل…"
                      : `تنزيل التقرير ${artifact.format?.toUpperCase() || "DOCX"}`}
                  </span>
                </button>
              ))}
            </div>
          </div>
        )}
      </header>

      {downloadError && (
        <p className="cx-reportdoc-error" role="alert">{downloadError}</p>
      )}

      {status === "partial" && (
        <p className="cx-reportdoc-banner" role="status">
          هذا التقرير جزئي: بعض النتائج محسوبة على الصفوف المستلمة فقط، وتظهر القيود أدناه.
        </p>
      )}

      <div className="cx-reportdoc-body">
        {sections.map((section) => (
          <section className="cx-reportdoc-section" key={`${section.kind}-${section.index}`}>
            <h3 className="cx-reportdoc-section-title">{section.title}</h3>
            {section.body}
          </section>
        ))}
      </div>
    </article>
  );
}
