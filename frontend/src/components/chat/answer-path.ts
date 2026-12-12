"use client";

/**
 * مسار الإجابة — بديل نظيف عن قائمة خطوات الوكلاء السابقة.
 *
 * أثناء البث: سطر حالة واحد يصف المرحلة الجارية بلغة مفهومة للمستخدم
 * (لا أسماء تقنية ولا تفاصيل تنفيذ). وبعد الاكتمال: سطر موجز واحد
 * يلخّص من شارك في الإجابة بأسمائها العربية.
 */

export const AGENT_LABELS: Record<string, string> = {
  supervisor: "المشرف",
  sql_agent: "وكيل SQL",
  rag_agent: "وكيل الاسترجاع",
  analyst_agent: "المحلل",
  reporter_agent: "المُعِدّ",
};

export function agentLabel(agent: string): string {
  return AGENT_LABELS[agent] ?? agent;
}

/** وصف المرحلة الجارية — مشتق من آخر وكيل أتم عمله (لغة إنسائية بلا تقنيات). */
export function phaseLabelFor(lastAgent: string | undefined): string {
  switch (lastAgent) {
    case "supervisor":
      return "فهمت سؤالك — أجهّز المسار الأنسب للإجابة…";
    case "sql_agent":
      return "أنفّذ استعلاماً آمناً على بيانات الجامعة…";
    case "rag_agent":
      return "أسترجع الإجابة من اللوائح والمصادر المعتمدة…";
    case "analyst_agent":
      return "أحلّل النتائج وأستخرج الرؤى…";
    case "reporter_agent":
      return "أصوغ الإجابة النهائية…";
    default:
      return "أفهم سؤالك…";
  }
}

/** سطر مسار الإجابة بعد الاكتمال: «اكتمل عبر: المشرف ← وكيل SQL ← المُعِدّ». */
export function pipelineText(agents: string[] | undefined | null): string {
  if (!agents || agents.length === 0) return "";
  return agents.map(agentLabel).join(" ← ");
}
