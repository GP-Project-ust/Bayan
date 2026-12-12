import { describe, expect, it } from "vitest";
import { AGENT_LABELS, agentLabel, phaseLabelFor, pipelineText } from "../answer-path";

describe("answer-path — المسار النظيف البديل عن خطوات الوكلاء", () => {
  it("يعرض أسماء عربية للوكلاء المعروفين ويُبقي التقنية لغير المعروفين", () => {
    expect(agentLabel("supervisor")).toBe("المشرف");
    expect(agentLabel("sql_agent")).toBe("وكيل SQL");
    expect(agentLabel("rag_agent")).toBe("وكيل الاسترجاع");
    expect(agentLabel("analyst_agent")).toBe("المحلل");
    expect(agentLabel("reporter_agent")).toBe("المُعِدّ");
    expect(agentLabel("future_agent")).toBe("future_agent");
  });

  it("يبني سطر المسار المكتمل بترتيب المشاركة", () => {
    expect(pipelineText(["supervisor", "sql_agent", "reporter_agent"])).toBe(
      "المشرف ← وكيل SQL ← المُعِدّ"
    );
    expect(pipelineText(["supervisor"])).toBe("المشرف");
    expect(pipelineText([])).toBe("");
    expect(pipelineText(null)).toBe("");
    expect(pipelineText(undefined)).toBe("");
  });

  it("يصف المرحلة الجارية بلغة مفهومة دون أسماء تقنية", () => {
    expect(phaseLabelFor(undefined)).toBe("أفهم سؤالك…");
    expect(phaseLabelFor("supervisor")).toContain("المسار الأنسب");
    expect(phaseLabelFor("sql_agent")).toContain("استعلاماً آمناً");
    expect(phaseLabelFor("rag_agent")).toContain("اللوائح");
    expect(phaseLabelFor("reporter_agent")).toContain("الإجابة النهائية");
    // وكيل مجهول أثناء البث = الرسالة الافتتاحية العامة
    expect(phaseLabelFor("unknown")).toBe("أفهم سؤالك…");
  });

  it("يغطي كل وكلاء المخطط الحقيقيين في خريطة الأسماء", () => {
    for (const agent of ["supervisor", "sql_agent", "rag_agent", "analyst_agent", "reporter_agent"]) {
      expect(AGENT_LABELS[agent]).toBeTruthy();
    }
  });
});
