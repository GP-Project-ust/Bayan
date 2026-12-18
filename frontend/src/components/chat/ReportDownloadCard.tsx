"use client";

import { useEffect, useRef, useState } from "react";
import type { ReportArtifact } from "@/types";
import { getStoredToken } from "@/lib/auth-token";
import {
  AlertCircle,
  ChevronDown,
  Download,
  FileSpreadsheet,
  FileText,
  Printer,
} from "lucide-react";

const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");
const PDF_MIME = "application/pdf";
const DOCX_MIME =
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
const XLSX_MIME =
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

type ExportFormat = "pdf" | "docx" | "xlsx";

interface ExportOption {
  id: ExportFormat;
  label: string;
  subtitle: string;
  badge: string;
}

const EXPORT_OPTIONS: ExportOption[] = [
  {
    id: "pdf",
    label: "ملف PDF (.pdf)",
    subtitle: "للاعتماد الرسمي والطباعة والأرشفة الثابتة",
    badge: "الأولوية 1",
  },
  {
    id: "docx",
    label: "مستند Word (.docx)",
    subtitle: "للتحرير والمراجعة الإدارية والتعديل",
    badge: "الأولوية 2",
  },
  {
    id: "xlsx",
    label: "جدول Excel (.xlsx)",
    subtitle: "للبيانات الرقمية والتحليل الإحصائي",
    badge: "الأولوية 3",
  },
];

export interface ReportDownloadCardProps {
  report?: ReportArtifact | null;
  className?: string;
}

function sanitizeFilename(
  rawName: string,
  reportId: string,
  ext: "pdf" | "docx" | "xlsx",
): string {
  const base = rawName.split(/[\\/]/).pop() ?? "";
  const cleaned = base.replace(/[^\w.\-]+/g, "_").replace(/^[._-]+/, "");
  if (!cleaned) {
    return `report-${reportId.slice(0, 8) || "official"}.${ext}`;
  }
  const stem = cleaned.replace(/\.(docx|xlsx|pdf)$/i, "");
  return `${stem || `report-${reportId.slice(0, 8) || "official"}`}.${ext}`;
}

export function ReportDownloadCard({ report, className = "" }: ReportDownloadCardProps) {
  const [busyFormat, setBusyFormat] = useState<ExportFormat | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [error, setError] = useState("");
  const abortRef = useRef<AbortController | null>(null);
  const menuWrapperRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (!menuOpen) return;
    function handleOutside(event: MouseEvent) {
      if (
        menuWrapperRef.current &&
        !menuWrapperRef.current.contains(event.target as Node)
      ) {
        setMenuOpen(false);
      }
    }
    function handleKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setMenuOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutside);
    document.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      document.removeEventListener("keydown", handleKey);
    };
  }, [menuOpen]);

  if (!report || typeof report !== "object") return null;
  if (!report.report_id || !report.download_url) return null;

  const format = (report.format ?? "docx").toLowerCase();
  const expectedPath = `/api/v1/reports/${encodeURIComponent(report.report_id)}/download`;
  const isTrustedRoute = report.download_url === expectedPath && format === "docx";
  const busy = busyFormat !== null;

  async function handleExport(targetFormat: ExportFormat) {
    if (!report || busy) return;
    setMenuOpen(false);
    setError("");
    setBusyFormat(targetFormat);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const token = getStoredToken();
      if (!token) {
        throw new Error("سجّل الدخول لتنزيل التقرير الرسمي.");
      }
      if (!isTrustedRoute) {
        throw new Error("رابط التقرير أو صيغته غير معتمدة.");
      }

      const query = `?format=${targetFormat}&delivery=blob`;

      const response = await fetch(`${API_URL}${expectedPath}${query}`, {
        method: "GET",
        headers: { Authorization: `Bearer ${token}` },
        cache: "no-store",
        redirect: "error",
        signal: controller.signal,
      });

      if (response.status === 401) {
        throw new Error("انتهت الجلسة. سجّل الدخول مجدداً.");
      }
      if (response.status === 403) {
        throw new Error("لا تملك صلاحية تنزيل التقارير الرسمية.");
      }
      if (response.status === 404) {
        throw new Error("التقرير غير متوفر أو انتهت صلاحيته.");
      }
      if (!response.ok) {
        throw new Error("تعذر تنزيل التقرير. أعد المحاولة.");
      }

      const contentType = (response.headers.get("content-type") ?? "").toLowerCase();
      const expectedMime =
        targetFormat === "pdf"
          ? PDF_MIME
          : targetFormat === "xlsx"
            ? XLSX_MIME
            : DOCX_MIME;
      if (
        !contentType.includes("application/vnd.bayan.report") &&
        !contentType.includes(expectedMime)
      ) {
        throw new Error("صيغة الاستجابة غير متوقعة؛ لم يتم تنزيل الملف.");
      }

      const buffer = await response.arrayBuffer();
      const blob = new Blob([buffer], { type: expectedMime });
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = sanitizeFilename(report.filename, report.report_id, targetFormat);
      link.style.display = "none";
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setError(err instanceof Error ? err.message : "تعذر تنزيل التقرير الرسمي.");
    } finally {
      setBusyFormat(null);
      if (abortRef.current === controller) {
        abortRef.current = null;
      }
    }
  }

  function renderOptionIcon(optionId: ExportFormat) {
    if (optionId === "pdf") {
      return <Printer size={16} aria-hidden="true" style={{ color: "#b5811a", flex: "0 0 auto" }} />;
    }
    if (optionId === "xlsx") {
      return (
        <FileSpreadsheet
          size={16}
          aria-hidden="true"
          style={{ color: "#15803d", flex: "0 0 auto" }}
        />
      );
    }
    return (
      <FileText
        size={16}
        aria-hidden="true"
        style={{ color: "var(--bayan-teal-700, #007681)", flex: "0 0 auto" }}
      />
    );
  }

  return (
    <section
      className={`cx-results ${className}`.trim()}
      dir="rtl"
      role="region"
      aria-label="تنزيل التقرير الرسمي"
      style={{ marginTop: 12 }}
    >
      <div
        className="cx-results-head"
        style={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 10,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0, flex: 1 }}>
          <span
            aria-hidden="true"
            style={{
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              width: 36,
              height: 36,
              borderRadius: "var(--bayan-radius-sm, 6px)",
              background: "var(--bayan-teal-50, #effbfc)",
              color: "var(--bayan-teal-700, #007681)",
              border: "1px solid var(--bayan-teal-200, #8ce5ec)",
              flex: "0 0 auto",
            }}
          >
            <FileText size={18} />
          </span>
          <div style={{ minWidth: 0 }}>
            <div
              className="cx-results-title"
              style={{
                color: "var(--bayan-navy-900, #0a2342)",
                fontWeight: 700,
                overflowWrap: "anywhere",
              }}
            >
              {report.title}
            </div>
            <div
              style={{
                fontSize: 12,
                color: "var(--bayan-text-tertiary, #64748b)",
                display: "flex",
                flexWrap: "wrap",
                gap: 8,
                alignItems: "center",
              }}
            >
              <bdi dir="ltr">{report.filename}</bdi>
              <span>·</span>
              <span>PDF · Word · Excel</span>
            </div>
          </div>
        </div>

        <div ref={menuWrapperRef} style={{ position: "relative" }}>
          <button
            type="button"
            className="cx-btn cx-btn-primary"
            onClick={() => setMenuOpen((prev) => !prev)}
            disabled={busy || !isTrustedRoute}
            aria-busy={busy || undefined}
            aria-haspopup="menu"
            aria-expanded={menuOpen}
            aria-label={`تنزيل ${report.title}`}
            style={{ display: "inline-flex", alignItems: "center", gap: 6 }}
          >
            <Download size={15} aria-hidden="true" />
            <span>
              {busyFormat === "pdf"
                ? "جارٍ تجهيز PDF..."
                : busyFormat === "xlsx"
                  ? "جارٍ تجهيز Excel..."
                  : busyFormat === "docx"
                    ? "جارٍ تنزيل Word..."
                    : "تنزيل التقرير"}
            </span>
            <ChevronDown size={14} aria-hidden="true" />
          </button>

          {menuOpen && (
            <div
              role="menu"
              aria-label="خيارات صيغة التقرير الرسمي"
              style={{
                position: "absolute",
                top: "calc(100% + 6px)",
                left: 0,
                minWidth: 270,
                background: "#ffffff",
                border: "1px solid var(--bayan-border-default, #cbd5e1)",
                borderRadius: "var(--bayan-radius-md, 10px)",
                boxShadow: "0 10px 25px rgba(10, 35, 66, 0.14)",
                padding: 6,
                zIndex: 50,
                display: "flex",
                flexDirection: "column",
                gap: 4,
              }}
            >
              {EXPORT_OPTIONS.map((option) => (
                <button
                  key={option.id}
                  type="button"
                  role="menuitem"
                  onClick={() => void handleExport(option.id)}
                  style={{
                    display: "flex",
                    alignItems: "flex-start",
                    gap: 10,
                    width: "100%",
                    textAlign: "right",
                    background: "transparent",
                    border: "none",
                    borderRadius: "var(--bayan-radius-sm, 6px)",
                    padding: "8px 10px",
                    cursor: "pointer",
                  }}
                  onMouseEnter={(e) => {
                    e.currentTarget.style.background = "var(--bayan-teal-50, #effbfc)";
                  }}
                  onMouseLeave={(e) => {
                    e.currentTarget.style.background = "transparent";
                  }}
                >
                  <span style={{ marginTop: 2 }}>{renderOptionIcon(option.id)}</span>
                  <span style={{ flex: 1, minWidth: 0 }}>
                    <span
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 8,
                        fontSize: 13,
                        fontWeight: 700,
                        color: "var(--bayan-navy-900, #0a2342)",
                      }}
                    >
                      <span>{option.label}</span>
                      <span
                        style={{
                          fontSize: 10.5,
                          fontWeight: 600,
                          padding: "1px 6px",
                          borderRadius: 999,
                          background: "var(--bayan-surface-muted, #f1f5f9)",
                          color: "var(--bayan-text-secondary, #475569)",
                        }}
                      >
                        {option.badge}
                      </span>
                    </span>
                    <span
                      style={{
                        display: "block",
                        fontSize: 11.5,
                        color: "var(--bayan-text-tertiary, #64748b)",
                        marginTop: 2,
                      }}
                    >
                      {option.subtitle}
                    </span>
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {error && (
        <div
          role="alert"
          style={{
            marginTop: 8,
            padding: "8px 12px",
            borderRadius: "var(--bayan-radius-sm, 6px)",
            background: "var(--bayan-feedback-danger-bg, #fef2f2)",
            border: "1px solid var(--bayan-feedback-danger-border, #fecaca)",
            color: "var(--bayan-feedback-danger, #dc2626)",
            fontSize: 12.5,
            display: "flex",
            alignItems: "center",
            gap: 6,
          }}
        >
          <AlertCircle size={15} aria-hidden="true" />
          <span>{error}</span>
        </div>
      )}
    </section>
  );
}
