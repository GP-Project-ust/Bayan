import React from "react";
import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { ChatMessage, ReportArtifact, ReportDocument } from "@/types";
import { ReportDocumentView } from "../ReportDocumentView";
import { AssistantMessage } from "../AssistantMessage";

const reportDocument: ReportDocument = {
  report_id: "r-1",
  title: "تقرير عن عدد الطلاب حسب البرنامج",
  description: "تقرير إحصائي أُنشئ آليًا من نتائج الاستعلام المصرح بها.",
  language: "ar",
  direction: "rtl",
  status: "partial",
  generated_at: "2026-12-22T10:30:00+00:00",
  period: "خلال الفصل الأول 2026",
  summary: "بلغ عدد الطلاب 120 طالبًا موزعين على برنامجين.",
  metrics: [
    { key: "row_count", label: "عدد الصفوف", value: 2, formatted: "2" },
    { key: "student_count.sum", label: "المجموع · عدد الطلاب", value: 120, formatted: "120" },
  ],
  charts: [
    {
      chart_type: "bar",
      title: "عدد الطلاب حسب البرنامج",
      x_label: "البرنامج",
      y_label: "عدد الطلاب",
      labels: ["الهندسة", "الطب"],
      values: [70, 50],
    },
  ],
  tables: [
    {
      title: "نتائج الاستعلام التفصيلية",
      columns: ["program_name", "student_count"],
      column_labels: ["البرنامج", "عدد الطلاب"],
      rows: [["الهندسة", 70], ["الطب", 50]],
      truncated: false,
    },
  ],
  sections: [
    { id: "summary", title: "الملخص التنفيذي", kind: "summary", text: "" },
    { id: "metrics", title: "المؤشرات الرئيسية", kind: "metrics", text: "" },
    { id: "charts", title: "التصورات البيانية", kind: "charts", text: "" },
    { id: "table", title: "الجدول التفصيلي", kind: "table", text: "" },
    { id: "insights", title: "النتائج التحليلية", kind: "insights", text: "" },
    { id: "notes", title: "الملاحظات والقيود", kind: "notes", text: "" },
    { id: "sources", title: "مصادر البيانات", kind: "sources", text: "" },
  ],
  conclusions: ["أعلى قيمة في «عدد الطلاب حسب البرنامج» هي الهندسة (70)."],
  sources: [{ kind: "scene", name: "البرامج والطلاب", detail: "المشهد المعتمد المستخدم في الاستعلام." }],
  limitations: ["النتائج مقتطعة؛ التقرير يغطي الصفوف المستلمة فقط."],
};

const artifacts: ReportArtifact[] = [
  {
    report_id: "r-1",
    title: reportDocument.title,
    filename: "bayan-report.pdf",
    format: "pdf",
    download_url: "/api/v1/reports/r-1/download",
  },
  {
    report_id: "r-2",
    title: reportDocument.title,
    filename: "bayan-report.xlsx",
    format: "xlsx",
    download_url: "/api/v1/reports/r-2/download",
  },
];

describe("واجهة التقرير المهيكل العربية", () => {
  it("تعرض رأس التقرير والأقسام والمؤشرات والجدول والرسوم والتنزيل", () => {
    const html = renderToString(
      React.createElement(ReportDocumentView, {
        document: reportDocument,
        artifacts,
        onDownload: () => undefined,
      }),
    );

    expect(html).toContain('dir="rtl"');
    expect(html).toContain('lang="ar"');
    expect(html).toContain("تقرير عن عدد الطلاب حسب البرنامج");
    expect(html).toContain("تاريخ الإنشاء");
    expect(html).toContain("خلال الفصل الأول 2026");
    expect(html).toContain("الملخص التنفيذي");
    expect(html).toContain("بلغ عدد الطلاب 120 طالبًا");
    expect(html).toContain("المؤشرات الرئيسية");
    expect(html).toContain("المجموع · عدد الطلاب");
    expect(html).toContain("التصورات البيانية");
    expect(html).toContain("عدد الطلاب حسب البرنامج");
    expect(html).toContain("<svg");
    expect(html).toContain("الجدول التفصيلي");
    expect(html).toContain(">البرنامج</th>");
    expect(html).toContain(">عدد الطلاب</th>");
    expect(html).toContain("النتائج التحليلية");
    expect(html).toContain("الملاحظات والقيود");
    expect(html).toContain("النتائج مقتطعة");
    expect(html).toContain("مصادر البيانات");
    expect(html).toContain("البرامج والطلاب");
    expect(html).toContain("تنزيل التقرير PDF");
    expect(html).toContain("تنزيل التقرير XLSX");
    expect(html).toContain("هذا التقرير جزئي");
  });

  it("يهرّب النصوص الواردة من البيانات ولا يفسرها كـ HTML", () => {
    const html = renderToString(
      React.createElement(ReportDocumentView, {
        document: {
          ...reportDocument,
          summary: '<script>alert("x")</script> ملخص آمن',
          sections: [{ id: "summary", title: "الملخص التنفيذي", kind: "summary" }],
        },
      }),
    );

    expect(html).not.toContain("<script>");
    expect(html).toContain("&lt;script&gt;");
  });

  it("يعرض التقرير المهيكل بدل التكرار في رسالة المساعد", () => {
    const message: ChatMessage = {
      id: "report-message",
      role: "assistant",
      timestamp: 1_700_000_000_000,
      content: "نص الإجابة",
      table: { columns: ["a"], rows: [[1]], truncated: false },
      analysis: { summary: "تحليل", metrics: { row_count: 1 } },
      chart: { chart_type: "bar", title: "رسم", labels: ["أ"], values: [1] },
      reports: artifacts,
      reportDocument,
    };

    const html = renderToString(React.createElement(AssistantMessage, { message }));

    expect(html).toContain("cx-reportdoc");
    expect(html).toContain("تقرير عن عدد الطلاب حسب البرنامج");
    expect(html).toContain("تنزيل التقرير PDF");
    expect(html).not.toContain("cx-answer-text");
    expect(html).not.toContain('aria-label="التحليل والرسم البياني"');
    expect(html).not.toContain("cx-results");
  });
});
