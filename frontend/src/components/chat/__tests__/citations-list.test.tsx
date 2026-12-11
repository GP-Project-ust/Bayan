import { describe, it, expect } from "vitest";
import React from "react";
import { renderToString } from "react-dom/server";
import { CitationsList, formatCitationsCount, normalizeCitations } from "../CitationsList";
import type { CitationItem } from "@/types";

/**
 * اختبارات CitationsList — عقد CitationItem (Sprint 2).
 *
 * تُستخدم `renderToString` (SSR) بدل DOM لأن بيئة الاختبار في هذا المشروع هي
 * "node" بلا jsdom أو Testing Library، على نفس نمط results-table.test.tsx.
 */

const fullCitation: CitationItem = {
  doc_id: "doc-fees-v2",
  doc_title: "لائحة الرسوم الدراسية والسداد",
  section: "المادة 3",
  page: 2,
  excerpt: "يُغرم الطالب المتأخر عن السداد غرامة تأخير بنسبة 2% من المبلغ المتأخر عن كل شهر.",
  score: 0.87,
};

function render(citations?: CitationItem[] | null): string {
  return renderToString(React.createElement(CitationsList, { citations }));
}

describe("CitationsList — العرض الأساسي", () => {
  it("1. يعرض عنوان المستند والمقتطف النصي الداعم", () => {
    const html = render([fullCitation]);
    expect(html).toContain("لائحة الرسوم الدراسية والسداد");
    expect(html).toContain("يُغرم الطالب المتأخر عن السداد غرامة تأخير");
  });

  it("2. يعرض القسم ورقم الصفحة عند توفرهما", () => {
    const html = render([fullCitation]);
    expect(html).toContain("المادة 3");
    expect(html).toContain("الصفحة 2");
  });

  it("3. يعرض درجة التطابق كنسبة مئوية عندما تكون ضمن النطاق 0..1", () => {
    const html = render([fullCitation]);
    expect(html).toContain("درجة التطابق 87%");
  });

  it("4. يحمل عنوان المنطقة واتجاه RTL صراحةً", () => {
    const html = render([fullCitation]);
    expect(html).toContain('dir="rtl"');
    expect(html).toContain('aria-label="المصادر والمراجع"');
    expect(html).toContain('role="region"');
  });

  it("5. يظهر عنوان القسم العام «المصادر والمراجع» في الرأس", () => {
    const html = render([fullCitation]);
    expect(html).toContain("cx-results-title");
    expect(html).toContain("cx-results-head");
  });
});

describe("CitationsList — الحقوق الاختيارية في العقد", () => {
  it("6. لا يطبع «الصفحة undefined» عندما يكون page = null", () => {
    const citation: CitationItem = { ...fullCitation, page: null };
    const html = render([citation]);
    expect(html).not.toContain("undefined");
    expect(html).not.toContain("الصفحة");
  });

  it("7. لا يعرض الصفحة عندما تكون غائبة تماماً من الحمولة", () => {
    const citation: CitationItem = {
      doc_id: "doc-x",
      doc_title: "لائحة الاختبارات",
      excerpt: "مقتطف.",
    };
    const html = render([citation]);
    expect(html).not.toContain("undefined");
    expect(html).not.toContain("الصفحة");
  });

  it("8. يتجاهل رقم صفحة غير صالح (صفر أو سالب أو عشري)", () => {
    const zero = render([{ ...fullCitation, page: 0 }]);
    const negative = render([{ ...fullCitation, page: -4 }]);
    const fractional = render([{ ...fullCitation, page: 2.5 }]);

    for (const html of [zero, negative, fractional]) {
      expect(html).not.toContain("الصفحة");
      expect(html).not.toContain("undefined");
    }
  });

  it("9. يتجاهل القسم الفارغ أو المسافات فقط", () => {
    const html = render([{ ...fullCitation, section: "   " }]);
    expect(html).not.toContain("المادة 3");
    // الصفحة تبقى معروضة لأنها مستقلة عن القسم
    expect(html).toContain("الصفحة 2");
  });

  it("10. يتجاهل درجة تطابق خارج النطاق 0..1", () => {
    const html = render([{ ...fullCitation, score: 1.7 }]);
    expect(html).not.toContain("درجة التطابق");
  });

  it("11. لا يعرض حقل kind لأنه غير موجود في عقد CitationItem", () => {
    const html = render([fullCitation]);
    expect(html).not.toContain("kind");
    expect(html).not.toContain("نوع المستند");
  });
});

describe("CitationsList — العرض الشرطي (المتطلب 5)", () => {
  it("12. لا يُخرج شيئاً عندما تكون القائمة فارغة", () => {
    expect(render([])).toBe("");
  });

  it("13. لا يُخرج شيئاً عندما تكون القيمة غير معرّفة أو null", () => {
    expect(render(undefined)).toBe("");
    expect(render(null)).toBe("");
  });

  it("14. يُسقط العناصر بلا عنوان مستند صالح", () => {
    const valid = { ...fullCitation };
    const noTitle = { ...fullCitation, doc_id: "d2", doc_title: "   " } as CitationItem;
    const html = render([noTitle, valid]);
    expect(html).toContain("لائحة الرسوم الدراسية والسداد");
    // مصدر واحد فقط بعد التنقية
    expect(html).toContain("مصدر واحد");
  });

  it("15. لا يُخرج شيئاً إذا لم يتبقَّ أي عنصر صالح بعد التنقية", () => {
    const invalid = [{ doc_id: "d", doc_title: "" } as CitationItem];
    expect(render(invalid)).toBe("");
  });
});

describe("CitationsList — صياغة العدد", () => {
  it("16. يصوغ أعداد المصادر بصيغة عربية سليمة", () => {
    expect(formatCitationsCount(1)).toBe("مصدر واحد");
    expect(formatCitationsCount(2)).toBe("مصدران");
    expect(formatCitationsCount(3)).toBe("3 مصادر");
    expect(formatCitationsCount(10)).toBe("10 مصادر");
    expect(formatCitationsCount(11)).toBe("11 مصدرًا");
  });

  it("17. يعرض العدّاد الصحيح في رأس القائمة لمصدرين", () => {
    const second: CitationItem = { ...fullCitation, doc_id: "doc-admission", doc_title: "لائحة القبول والتسجيل" };
    const html = render([fullCitation, second]);
    expect(html).toContain("مصدران");
  });

  it("18. يعرض كل المصادر الواردة بالترتيب", () => {
    const second: CitationItem = { ...fullCitation, doc_id: "doc-admission", doc_title: "لائحة القبول والتسجيل" };
    const third: CitationItem = { ...fullCitation, doc_id: "doc-exams", doc_title: "لائحة الاختبارات والدرجات" };
    const html = render([fullCitation, second, third]);

    const feesAt = html.indexOf("لائحة الرسوم الدراسية والسداد");
    const admissionAt = html.indexOf("لائحة القبول والتسجيل");
    const examsAt = html.indexOf("لائحة الاختبارات والدرجات");

    expect(feesAt).toBeGreaterThan(-1);
    expect(feesAt).toBeLessThan(admissionAt);
    expect(admissionAt).toBeLessThan(examsAt);
  });
});

describe("CitationsList — الأمان والسلامة", () => {
  it("19. يُهرّب وسوم HTML الخطرة في العنوان والمقتطف", () => {
    const citation: CitationItem = {
      doc_id: "doc-xss",
      doc_title: 'لائحة <script>alert("t")</script>',
      excerpt: 'مقتطف <img src=x onerror="alert(1)"> خطير',
    };
    const html = render([citation]);

    expect(html).not.toContain("<script>");
    expect(html).not.toContain("<img src=x");
    expect(html).toContain("&lt;script&gt;alert(&quot;t&quot;)&lt;/script&gt;");
    expect(html).toContain("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;");
  });

  it("20. لا يُصدر أي وسم <script> في الحالة الطبيعية", () => {
    const html = render([fullCitation]);
    expect(html).not.toContain("<script");
  });

  it("21. يدعم المقتطف الفارغ برسالة بديلة صريحة", () => {
    const citation: CitationItem = {
      doc_id: "doc-empty",
      doc_title: "لائحة بلا مقتطف",
      excerpt: "   ",
    };
    const html = render([citation]);
    expect(html).toContain("لا يتوفر مقتطف نصي لهذا المصدر");
  });

  it("22. يفتح المصدر الأول افتراضياً ليظهر المقتطف في الإجابة", () => {
    const html = render([fullCitation]);
    expect(html).toContain('aria-expanded="true"');
    expect(html).toContain("يُغرم الطالب");
  });
});

describe("normalizeCitations — دالة التنقية", () => {
  it("23. تُعيد مصفوفة فارغة للمدخلات غير الصالحة", () => {
    expect(normalizeCitations(undefined)).toEqual([]);
    expect(normalizeCitations(null)).toEqual([]);
    // @ts-expect-error — مدخل غير صالح مقصود لاختبار السلامة وقت التشغيل
    expect(normalizeCitations("not-an-array")).toEqual([]);
    // @ts-expect-error — مدخل غير صالح مقصود
    expect(normalizeCitations({})).toEqual([]);
  });

  it("24. تحتفظ بالعناصر الصالحة فقط", () => {
    const result = normalizeCitations([
      fullCitation,
      // @ts-expect-error — عنصر تالف مقصود
      null,
      // @ts-expect-error — عنصر بلا عنوان مقصود
      { doc_id: "x", doc_title: "" },
    ]);
    expect(result).toHaveLength(1);
    expect(result[0].doc_id).toBe("doc-fees-v2");
  });
});
