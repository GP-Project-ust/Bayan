"use client";

import React, { useId, useMemo, useState } from "react";
import type { CitationItem } from "@/types";
import { BookOpenText, ChevronDown, ChevronUp, FileText } from "lucide-react";

/**
 * قائمة المصادر المرجعية الموثّقة (CitationsList) — Sprint 2.
 *
 * تعرض نتائج وكيل RAG الواردة في حدث SSE الختامي `final` (الحقل الاختياري
 * `citations`) وفق العقد الدستوري `CitationItem` في `@/types`.
 *
 * مبادئ التصميم:
 *  - العرض فقط عند توفر مصادر صالحة؛ غيابها يُعيد `null` بلا أي عنصر فارغ.
 *  - لا يُختلق أي حقل: `page` و`section` و`score` اختيارية في العقد وتُعرض
 *    حصراً عند وجودها بقيمة صالحة (وإلا ظهرت «الصفحة undefined»).
 *  - الاتساق البصري مع `ResultsTable` و`SQLCodeBlock` عبر إعادة استخدام
 *    أسماء الأنماط القائمة نفسها (`cx-results-*` و`cx-toggle` و`cx-chevron`
 *    و`cx-trace-note`) بدل إدخال تنسيق جديد.
 *  - RTL كامل: لا أنماط فيزيائية (left/right)؛ التباعد منطقي (gap/flex).
 */

export interface CitationsListProps {
  /** المصادر المرجعية الواردة من حدث `final` — قد تكون غائبة أو فارغة. */
  citations?: CitationItem[] | null;
  className?: string;
  /** فتح المقطع الأول تلقائياً لعرض مقتطف داعم فور وصول الإجابة. */
  defaultOpenFirst?: boolean;
}

/** نمط سطر البيانات الوصفية (القسم · الصفحة · الدرجة). */
const META_STYLE: React.CSSProperties = {
  display: "inline-flex",
  flexWrap: "wrap",
  alignItems: "center",
  gap: 8,
  fontSize: 11,
  lineHeight: 1.7,
  color: "var(--bayan-text-tertiary, #64748b)",
};

const TITLE_STYLE: React.CSSProperties = {
  fontSize: 12.5,
  fontWeight: 600,
  lineHeight: 1.7,
  color: "var(--bayan-navy-800, #123255)",
  overflowWrap: "anywhere",
};

const CARD_STYLE: React.CSSProperties = {
  border: "1px solid var(--bayan-border-subtle, #e2e8f0)",
  borderRadius: "var(--bayan-radius-md, 10px)",
  background: "var(--bayan-surface-card, #fff)",
  overflow: "hidden",
};

const LIST_STYLE: React.CSSProperties = {
  display: "flex",
  flexDirection: "column",
  gap: 8,
  marginTop: 8,
};

/**
 * تنقية المصادر الواردة قبل العرض.
 * يُشترط عنوان مستند نصي غير فارغ (مرتكز البطاقة)؛ أي عنصر بلا عنوان يُسقط
 * لأنه لا يمكن نسب الإجابة إليه. بقية الحقول اختيارية وفق العقد.
 */
export function normalizeCitations(value?: CitationItem[] | null): CitationItem[] {
  if (!Array.isArray(value)) return [];

  return value.filter((item): item is CitationItem => {
    if (!item || typeof item !== "object") return false;
    const candidate = item as Partial<CitationItem>;
    return typeof candidate.doc_title === "string" && candidate.doc_title.trim().length > 0;
  });
}

/** صياغة عربية سليمة لعدد المصادر. */
export function formatCitationsCount(count: number): string {
  if (count === 1) return "مصدر واحد";
  if (count === 2) return "مصدران";
  if (count >= 3 && count <= 10) return `${count} مصادر`;
  return `${count} مصدرًا`;
}

/** مفتاح ثابت للبطاقة (معرّف المستند قد يتكرر بين مواد اللائحة نفسها). */
function citationKey(citation: CitationItem, index: number): string {
  const docId =
    typeof citation.doc_id === "string" && citation.doc_id.trim()
      ? citation.doc_id.trim()
      : "doc";
  return `${docId}#${index}`;
}

/** رقم الصفحة — `page` اختياري في العقد ويُعرض فقط عند وجود عدد صحيح موجب. */
function readablePage(page?: number | null): string | null {
  if (typeof page !== "number" || !Number.isFinite(page)) return null;
  if (!Number.isInteger(page) || page < 1) return null;
  return `الصفحة ${page}`;
}

/** المادة أو القسم داخل المستند — نص غير فارغ فقط. */
function readableSection(section?: string | null): string | null {
  if (typeof section !== "string") return null;
  const clean = section.trim();
  return clean.length > 0 ? clean : null;
}

/** درجة التطابق الدلالي (0..1) كنسبة مئوية مقرّبة. */
function readableScore(score?: number | null): string | null {
  if (typeof score !== "number" || !Number.isFinite(score)) return null;
  if (score < 0 || score > 1) return null;
  return `درجة التطابق ${Math.round(score * 100)}%`;
}

export function CitationsList({
  citations,
  className = "",
  defaultOpenFirst = true,
}: CitationsListProps) {
  const items = useMemo(() => normalizeCitations(citations), [citations]);
  const baseId = useId();
  /** تجاوزات المستخدم الصريحة؛ القيمة الافتراضية تُشتق من `defaultOpenFirst`. */
  const [overrides, setOverrides] = useState<Record<string, boolean>>({});

  if (items.length === 0) return null;

  const toggle = (key: string, current: boolean) => {
    setOverrides((previous) => ({ ...previous, [key]: !current }));
  };

  return (
    <section
      className={`cx-results cx-citations ${className}`.trim()}
      dir="rtl"
      role="region"
      aria-label="المصادر والمراجع"
      style={{ marginTop: 16 }}
    >
      <div className="cx-results-head">
        <span className="cx-results-title">
          <BookOpenText size={16} aria-hidden="true" />
          المصادر والمراجع
        </span>
        <span className="cx-results-count" aria-label={`عدد المصادر ${items.length}`}>
          {formatCitationsCount(items.length)}
        </span>
      </div>

      <div style={LIST_STYLE}>
        {items.map((citation, index) => {
          const key = citationKey(citation, index);
          const panelId = `${baseId}-citation-${index}`;
          const open = overrides[key] ?? (defaultOpenFirst && index === 0);

          const page = readablePage(citation.page);
          const section = readableSection(citation.section);
          const score = readableScore(citation.score);
          const hasMeta = Boolean(section || page || score);

          const excerpt =
            typeof citation.excerpt === "string" ? citation.excerpt.trim() : "";
          const hasExcerpt = excerpt.length > 0;

          return (
            <article key={key} style={CARD_STYLE}>
              <button
                type="button"
                className="cx-toggle"
                onClick={() => toggle(key, open)}
                aria-expanded={open}
                aria-controls={panelId}
                style={{
                  width: "100%",
                  padding: "9px 12px",
                  border: 0,
                  borderRadius: 0,
                  background: open ? "var(--bayan-teal-50, #effbfc)" : "transparent",
                }}
              >
                <FileText size={15} aria-hidden="true" />
                <span
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    gap: 2,
                    flex: 1,
                    minWidth: 0,
                    textAlign: "start",
                  }}
                >
                  <span style={TITLE_STYLE}>{citation.doc_title.trim()}</span>
                  {hasMeta && (
                    <span style={META_STYLE}>
                      {section && <span>{section}</span>}
                      {page && <span>{page}</span>}
                      {score && (
                        <span>
                          <bdi dir="ltr">{score}</bdi>
                        </span>
                      )}
                    </span>
                  )}
                </span>
                {open ? (
                  <ChevronUp size={16} className="cx-chevron" aria-hidden="true" />
                ) : (
                  <ChevronDown size={16} className="cx-chevron" aria-hidden="true" />
                )}
              </button>

              {open && (
                <div
                  id={panelId}
                  style={{
                    padding: "10px 12px 12px",
                    borderTop: "1px solid #eef2f7",
                    background: "var(--bayan-surface-app, #f8fafc)",
                  }}
                >
                  {hasExcerpt ? (
                    <p
                      className="cx-trace-note"
                      dir="auto"
                      style={{ margin: 0, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}
                    >
                      {excerpt}
                    </p>
                  ) : (
                    <p className="cx-trace-note" style={{ margin: 0 }}>
                      لا يتوفر مقتطف نصي لهذا المصدر.
                    </p>
                  )}
                </div>
              )}
            </article>
          );
        })}
      </div>
    </section>
  );
}
