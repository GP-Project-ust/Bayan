import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const chatInputPath = resolve(process.cwd(), "src/components/chat/ChatInput.tsx");
const source = readFileSync(chatInputPath, "utf8");

const approvedQuestions = [
  "كم عدد الطلاب المسجلين في كل برنامج؟",
  "ما شروط القبول والتسجيل للطلاب المستجدين؟",
  "ما نسبة غرامة تأخير سداد الرسوم وحدّها الأقصى في الفصل؟",
  "كم عدد الطلاب المتأخرين ماليًا، وما إجراء الحرمان من الاختبارات؟",
];

describe("ChatInput — الأسئلة الافتتاحية المعتمدة", () => {
  it("يعرض الأسئلة الأربعة المعتمدة مرة واحدة فقط", () => {
    for (const question of approvedQuestions) {
      expect(source).toContain(`"${question}"`);
      expect(source.match(new RegExp(question, "g")) ?? []).toHaveLength(1);
    }
  });

  it("يحافظ على سلوك النقر والتركيز ومنع الإرسال أثناء البث", () => {
    expect(source).toContain("onClick={() => handleChipClick(question)}");
    expect(source).toContain("textareaRef.current?.focus()");
    expect(source).toContain("disabled={isStreaming}");
    expect(source).toContain('dir="rtl"');
  });

  it("لا يطلب اختيار مشهد يدوي قبل إرسال السؤال", () => {
    expect(source).not.toContain("اختر المشهد");
    expect(source).not.toContain("bayan-scene-select");
    const chatInterface = readFileSync(
      resolve(process.cwd(), "src/components/chat/ChatInterface.tsx"),
      "utf8"
    );
    expect(chatInterface).not.toContain("selectedSceneId");
    expect(chatInterface).not.toContain("scene_id:");
  });
});
