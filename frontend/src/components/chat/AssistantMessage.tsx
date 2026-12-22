"use client";

import { useState } from "react";
import type { ChatMessage } from "@/types";
import { ResultsTable } from "./ResultsTable";
import { CitationsList } from "./CitationsList";
import { AnalystInsights } from "./AnalystInsights";
import { ReportDocumentView } from "./ReportDocumentView";
import { StreamingIndicator } from "./StreamingIndicator";
import { ErrorMessage } from "./ErrorMessage";
import { SQLCodeBlock } from "./SQLCodeBlock";
import { AGENT_LABELS, phaseLabelFor } from "./answer-path";
import { copyText } from "@/lib/chat/clipboard";
import { formatDuration, formatMessageTime } from "@/lib/chat/format";
import { getStoredToken } from "@/lib/auth-token";
import { getApiBaseUrl } from "@/lib/chat/sse-client";
import {
  Check,
  ChevronDown,
  ChevronUp,
  Clock,
  Copy,
  Download,
  RefreshCw,
  Route,
  Terminal,
} from "lucide-react";

interface AssistantMessageProps {
  message: ChatMessage;
  onRetry?: () => void;
  onRegenerate?: () => void;
  isLatest?: boolean;
  canRetry?: boolean;
  canRegenerate?: boolean;
  className?: string;
}

type AnswerState = "running" | "done" | "failed" | "stopped";

const STATE_LABELS: Record<AnswerState, string> = {
  running: "جارٍ المعالجة",
  done: "مكتمل",
  failed: "فشل",
  stopped: "متوقف",
};

export function AssistantMessage({
  message,
  onRetry,
  onRegenerate,
  isLatest = false,
  canRetry = false,
  canRegenerate = false,
  className = "",
}: AssistantMessageProps) {
  const [sqlOpen, setSqlOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const [downloadBusy, setDownloadBusy] = useState(false);
  const [downloadingFormat, setDownloadingFormat] = useState("");
  const [downloadError, setDownloadError] = useState("");

  const hasContent = Boolean(message.content && message.content.trim());
  const hasTable = Boolean(message.table);
  const citations = message.citations || [];
  const hasCitations = citations.length > 0;
  const reportDocument = message.reportDocument || null;
  const hasReportDocument = Boolean(reportDocument);
  const reportArtifacts = message.reports?.length
    ? message.reports
    : message.report
      ? [message.report]
      : [];
  const traces = message.agentTrace || [];

  // استعلام SQL الحقيقي المنفَّذ — شفافية تقنية يتحكم بها المستخدم بنفسه
  const sqlEntry = [...traces].reverse().find((trace) => typeof trace.sql === "string" && trace.sql.trim());
  const sql = sqlEntry?.sql?.trim() || "";

  const state: AnswerState = message.error
    ? "failed"
    : message.isStreaming
      ? "running"
      : message.stopped
        ? "stopped"
        : "done";

  const duration = formatDuration(message.durationMs);
  const showActions = state === "done" && (hasContent || hasTable || hasCitations || hasReportDocument);
  const lastAgent = message.isStreaming ? traces[traces.length - 1]?.agent : undefined;

  const handleCopyAnswer = async () => {
    const ok = await copyText(message.content || "");
    setCopied(ok);
    if (ok) setTimeout(() => setCopied(false), 2000);
  };

  const handleDownloadReport = async (artifact: NonNullable<ChatMessage["report"]>) => {
    if (downloadBusy) return;
    const token = getStoredToken();
    if (!token) {
      setDownloadError("انتهت الجلسة؛ سجّل الدخول ثم أعد المحاولة.");
      return;
    }
    setDownloadBusy(true);
    setDownloadingFormat(artifact.format || "docx");
    setDownloadError("");
    try {
      const response = await fetch(`${getApiBaseUrl()}${artifact.download_url}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!response.ok) throw new Error("تعذر تنزيل التقرير؛ أعد طلبه إذا انتهت صلاحيته.");
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = artifact.filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      setDownloadError(error instanceof Error ? error.message : "تعذر تنزيل التقرير.");
    } finally {
      setDownloadBusy(false);
      setDownloadingFormat("");
    }
  };

  return (
    <section
      className={`cx-answer ${isLatest ? "is-latest" : ""} ${className}`}
      aria-label="إجابة بيان"
      aria-busy={message.isStreaming || undefined}
    >
      <header className="cx-answer-head">
        <span className="cx-author">إجابة بيان</span>
        <span className={`cx-state is-${state}`}>{STATE_LABELS[state]}</span>
      </header>

      {message.isStreaming && !hasContent && (
        <StreamingIndicator
          startTime={message.timestamp}
          message={phaseLabelFor(lastAgent)}
        />
      )}

      {state === "stopped" && !hasContent && (
        <div className="cx-stopped">تم إيقاف الطلب قبل اكتمال الإجابة.</div>
      )}

      {hasReportDocument && reportDocument ? (
        <ReportDocumentView
          document={reportDocument}
          artifacts={reportArtifacts}
          downloadBusy={downloadBusy}
          downloadingFormat={downloadingFormat}
          downloadError={downloadError}
          onDownload={handleDownloadReport}
        />
      ) : (
        <>
          {hasContent && <p className="cx-answer-text">{message.content}</p>}

          {hasTable && <ResultsTable table={message.table} />}

          {(message.analysis || message.chart) && (
            <AnalystInsights analysis={message.analysis} chart={message.chart} />
          )}

          {(message.reports?.length || message.report) && (
            <section className="cx-report" aria-label="التقرير الجاهز للتنزيل">
              <div className="cx-report-copy">
                <strong>{message.report?.title || message.reports?.[0]?.title || "التقرير جاهز"}</strong>
                <span>اختر صيغة التنزيل؛ الملفات مبنية على النتائج المصرح بها.</span>
              </div>
              <div className="cx-report-options">
                {reportArtifacts.map((artifact) => (
                  <button key={artifact.format} type="button" className="cx-report-download" onClick={() => handleDownloadReport(artifact)} disabled={downloadBusy}>
                    <Download size={15} aria-hidden="true" />
                    <span>{downloadBusy && downloadingFormat === artifact.format ? "جارٍ التنزيل…" : `تنزيل التقرير ${artifact.format?.toUpperCase() || "DOCX"}`}</span>
                  </button>
                ))}
              </div>
              {downloadError && <p className="cx-report-error" role="alert">{downloadError}</p>}
            </section>
          )}
          {message.reportError && !message.report && <p className="cx-report-error" role="status">لم يُنشأ الملف: {message.reportError}</p>}

          {hasCitations && <CitationsList citations={citations} />}
        </>
      )}

      {message.error && (
        <ErrorMessage error={message.error} onRetry={canRetry ? onRetry : undefined} />
      )}

      {showActions && (
        <div className="cx-answer-actions">
          {hasContent && (
            <button
              type="button"
              className="cx-act"
              onClick={handleCopyAnswer}
              data-done={copied ? "true" : undefined}
              aria-label={copied ? "تم نسخ الإجابة" : "نسخ نص الإجابة"}
            >
              {copied ? <Check size={13} aria-hidden="true" /> : <Copy size={13} aria-hidden="true" />}
              <span>{copied ? "تم النسخ" : "نسخ الإجابة"}</span>
            </button>
          )}

          {canRegenerate && onRegenerate && (
            <button type="button" className="cx-act" onClick={onRegenerate}>
              <RefreshCw size={13} aria-hidden="true" />
              <span>إعادة التوليد</span>
            </button>
          )}
        </div>
      )}

      {sql && (
        <div className="cx-disclosures">
          <div>
            <button
              type="button"
              className="cx-toggle"
              onClick={() => setSqlOpen((value) => !value)}
              aria-expanded={sqlOpen}
              aria-controls={`cx-sql-${message.id}`}
            >
              <Terminal size={15} aria-hidden="true" />
              <span>استعلام SQL</span>
              {sqlOpen ? (
                <ChevronUp size={16} className="cx-chevron" aria-hidden="true" />
              ) : (
                <ChevronDown size={16} className="cx-chevron" aria-hidden="true" />
              )}
            </button>
            {sqlOpen && (
              <div id={`cx-sql-${message.id}`} style={{ marginTop: 8 }}>
                <SQLCodeBlock sql={sql} />
              </div>
            )}
          </div>
        </div>
      )}

      {!message.isStreaming && !message.error && (
        <footer className="cx-foot">
          {message.agents && message.agents.length > 0 && (
            <span>
              <Route size={12} aria-hidden="true" />
              اكتمل عبر: {message.agents.map((agent) => AGENT_LABELS[agent] ?? agent).join(" ← ")}
            </span>
          )}
          {duration && (
            <span>
              <Clock size={12} aria-hidden="true" />
              {duration}
            </span>
          )}
          <time dateTime={new Date(message.timestamp).toISOString()}>
            {formatMessageTime(message.timestamp)}
          </time>
        </footer>
      )}
    </section>
  );
}
