import React from "react";
import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { ChatMessage } from "@/types";
import { AssistantMessage } from "../AssistantMessage";

describe("report download options", () => {
  it("shows a protected download button for each generated format", () => {
    const report = (format: "pdf" | "docx" | "xlsx") => ({
      report_id: `${format}-id`,
      title: "تقرير عدد الطلاب",
      filename: `bayan-report.${format}`,
      format,
      download_url: `/api/v1/reports/${format}-id/download`,
    });
    const message: ChatMessage = {
      id: "report-message",
      role: "assistant",
      timestamp: 1_700_000_000_000,
      content: "عدد الطلاب 12",
      reports: [report("pdf"), report("docx"), report("xlsx")],
    };

    const html = renderToString(React.createElement(AssistantMessage, { message }));

    expect(html).toContain("تنزيل التقرير PDF");
    expect(html).toContain("تنزيل التقرير DOCX");
    expect(html).toContain("تنزيل التقرير XLSX");
  });
});
