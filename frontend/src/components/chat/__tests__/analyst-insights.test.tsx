import React from "react";
import { describe, expect, it } from "vitest";
import { renderToString } from "react-dom/server";
import type { AnalysisPayload, ChartPayload, ChatMessage } from "@/types";
import { AnalystInsights } from "../AnalystInsights";
import { AssistantMessage } from "../AssistantMessage";

const analysis: AnalysisPayload = {
  summary: "ارتفع المتوسط خلال الفترات المتاحة.",
  trend: "ارتفاع بين الفترتين.",
  metrics: { row_count: 4, "enrollment.mean": 82.5 },
  outliers: [{ row_label: "الصف 4", column: "enrollment", value: 10, score: 2, reason: "خارج النطاق المعتاد" }],
};

function htmlFor(chart: ChartPayload, suppliedAnalysis: AnalysisPayload | null = analysis) {
  return renderToString(React.createElement(AnalystInsights, { analysis: suppliedAnalysis, chart }));
}

describe("تحليل المحادثة ورسومها", () => {
  it("يعرض مؤشرات وكيل المحلل والقيم اللافتة مع رسم أعمدة متاح الوصول", () => {
    const chart: ChartPayload = {
      chart_type: "bar", title: "متوسط التسجيل حسب القسم", x_label: "القسم", y_label: "المتوسط",
      labels: ["الحاسوب", "الرياضيات"], values: [82.5, 71],
    };
    const html = htmlFor(chart);

    expect(html).toContain('aria-label="التحليل والرسم البياني"');
    expect(html).toContain('role="img"');
    expect(html).toContain("متوسط التسجيل حسب القسم");
    expect(html).toContain("الحاسوب");
    expect(html).toContain("ارتفع المتوسط خلال الفترات المتاحة.");
    expect(html).toContain("عدد الصفوف");
    expect(html).toContain("القيم اللافتة");
    expect(html).toContain("خارج النطاق المعتاد");
  });

  it("يرسم سلسلة زمنية خطية من تسميات وقيم الاستجابة", () => {
    const chart: ChartPayload = {
      chart_type: "line", title: "التسجيل عبر الزمن", x_label: "الفترة", y_label: "العدد",
      labels: ["2026-01-01", "2026-02-01", "2026-03-01"], values: [20, 35, 31],
    };
    const html = htmlFor(chart, null);

    expect(html).toContain("التسجيل عبر الزمن");
    expect(html).toContain("<polyline");
    expect(html).toContain("2026-03-01");
  });

  it("يعرض مفتاح الرسم الدائري ويحوّل النقاط المبعثرة إلى إحداثيات", () => {
    const pie: ChartPayload = {
      chart_type: "pie", title: "توزيع الحالات", labels: ["مكتمل", "قيد التنفيذ"], values: [3, 2],
    };
    const scatter: ChartPayload = {
      chart_type: "scatter", title: "العلاقة بين المتغيرين", x_label: "س", y_label: "ص",
      labels: ["1", "3"], values: [2, 5],
    };

    expect(htmlFor(pie)).toContain("مكتمل");
    expect(htmlFor(pie)).toContain("مفتاح الرسم");
    expect(htmlFor(scatter)).toContain("<circle");
    expect(htmlFor(scatter)).toContain("العلاقة بين المتغيرين");
  });

  it("لا يعرض مواصفة رسم غير صالحة أو مخططًا دائريًا بلا قطاعين فعليين", () => {
    const malformed: ChartPayload = {
      chart_type: "bar", title: "بيانات غير متطابقة", labels: ["أ", "ب"], values: [1],
    };
    const nonNumericScatter: ChartPayload = {
      chart_type: "scatter", title: "محاور غير رقمية", labels: ["أ", "ب"], values: [1, 2],
    };
    const oneSectorPie: ChartPayload = {
      chart_type: "pie", title: "قطاع واحد", labels: ["موجود", "فارغ"], values: [4, 0],
    };

    expect(htmlFor(malformed, null)).toBe("");
    expect(htmlFor(nonNumericScatter, null)).toBe("");
    expect(htmlFor(oneSectorPie, null)).toBe("");
    expect(htmlFor(malformed)).toContain("لا تتوفر بيانات كافية");
  });

  it("يوصل حمولة التحليل والرسم إلى رسالة المساعد في المحادثة", () => {
    const message: ChatMessage = {
      id: "assistant-analysis", role: "assistant", timestamp: 1_700_000_000_000,
      content: "هذه مقارنة النتائج.", analysis,
      chart: { chart_type: "bar", title: "مقارنة", labels: ["أ", "ب"], values: [1, 2] },
    };
    const html = renderToString(React.createElement(AssistantMessage, { message }));

    expect(html).toContain('aria-label="التحليل والرسم البياني"');
    expect(html).toContain("مقارنة");
    expect(html).toContain("هذه مقارنة النتائج.");
  });
});
