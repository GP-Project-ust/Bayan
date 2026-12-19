"use client";

import React, { useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronUp, Lightbulb, MessageSquare, PlusCircle, Send, Square } from "lucide-react";
import type { SceneItem } from "@/types";

interface ChatInputProps {
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  onStop?: () => void;
  onNewChat: () => void;
  isStreaming: boolean;
  hasConversation: boolean;
  className?: string;
  scenes?: SceneItem[];
  selectedSceneId?: string | null;
  onSceneChange?: (sceneId: string) => void;
  scenesLoading?: boolean;
  sceneNotice?: string | null;
}

const EXAMPLE_QUESTIONS = [
  "كم عدد الطلاب المسجلين في كل برنامج؟",
  "ما شروط القبول والتسجيل للطلاب المستجدين؟",
  "ما نسبة غرامة تأخير سداد الرسوم وحدّها الأقصى في الفصل؟",
  "كم عدد الطلاب المتأخرين ماليًا، وما إجراء الحرمان من الاختبارات؟",
];

export function ChatInput({
  value,
  onChange,
  onSend,
  onStop,
  onNewChat,
  isStreaming,
  hasConversation,
  className = "",
  scenes,
  selectedSceneId = null,
  onSceneChange,
  scenesLoading = false,
  sceneNotice = null,
}: ChatInputProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const [examplesOpen, setExamplesOpen] = useState(false);
  const scenePickerEnabled = Array.isArray(scenes);
  const activeScene = scenes?.find((scene) => scene.id === selectedSceneId) ?? null;
  const canSend = !isStreaming && value.trim().length >= 2 && (!scenePickerEnabled || Boolean(activeScene));

  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
      textareaRef.current.style.height = `${Math.min(
        180,
        Math.max(52, textareaRef.current.scrollHeight)
      )}px`;
    }
  }, [value]);

  const handleKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (canSend) {
        onSend();
      }
    }
  };

  const handleChipClick = (question: string) => {
    if (isStreaming) return;
    onChange(question);
    textareaRef.current?.focus();
  };

  const examples = (
    <div className="cx-examples" role="group" aria-label="أمثلة جاهزة للأسئلة">
      {EXAMPLE_QUESTIONS.map((question) => (
        <button
          key={question}
          type="button"
          className="cx-example"
          onClick={() => handleChipClick(question)}
          disabled={isStreaming}
        >
          <MessageSquare size={14} aria-hidden="true" />
          <span>{question}</span>
        </button>
      ))}
    </div>
  );

  return (
    <div className={`cx-composer ${className}`}>
      {hasConversation ? (
        <>
          <div className="cx-composer-top">
            <button
              type="button"
              className="cx-btn"
              onClick={() => setExamplesOpen((open) => !open)}
              aria-expanded={examplesOpen}
              aria-controls="cx-example-questions"
            >
              <Lightbulb size={14} aria-hidden="true" />
              <span>أمثلة الأسئلة</span>
              {examplesOpen ? (
                <ChevronUp size={14} aria-hidden="true" />
              ) : (
                <ChevronDown size={14} aria-hidden="true" />
              )}
            </button>
          </div>
          {examplesOpen && <div id="cx-example-questions">{examples}</div>}
        </>
      ) : (
        examples
      )}

      <div className="cx-box">
        {scenePickerEnabled && (
          <div className="cx-scene-picker">
            <div className="cx-scene-row">
              <label htmlFor="bayan-scene-select" className="cx-scene-label">
                اختر المشهد
              </label>
              <select
                id="bayan-scene-select"
                className="cx-scene-select"
                value={selectedSceneId ?? ""}
                onChange={(event) => onSceneChange?.(event.currentTarget.value)}
                disabled={isStreaming || scenesLoading}
                aria-describedby="bayan-scene-help"
              >
                <option value="" disabled>
                  اختر المشهد
                </option>
                {(scenes ?? []).map((scene) => (
                  <option key={scene.id} value={scene.id}>
                    {scene.name_ar}
                  </option>
                ))}
              </select>
              {activeScene && (
                <span className="cx-active-scene">
                  المشهد النشط: <strong>{activeScene.name_ar}</strong>
                </span>
              )}
            </div>
            <p id="bayan-scene-help" className="cx-scene-help">
              {scenesLoading
                ? "جارٍ تحميل المشاهد المتاحة لك…"
                : activeScene
                  ? activeScene.description
                  : scenes && scenes.length > 0
                    ? "اختر المشهد الذي تريد أن يعمل عليه المساعد قبل إرسال سؤالك."
                    : "لا توجد مشاهد متاحة لحسابك حاليًا — تواصل مع مسؤول التقنية لإتاحة مشهد."}
            </p>
            {sceneNotice && (
              <p role="alert" className="cx-scene-notice">
                {sceneNotice}
              </p>
            )}
          </div>
        )}
        <label htmlFor="bayan-chat-input" className="sr-only">
          سؤالك باللغة العربية
        </label>
        <textarea
          id="bayan-chat-input"
          ref={textareaRef}
          dir="rtl"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="اكتب سؤالك بالعربية…"
          disabled={isStreaming}
          className="cx-textarea"
          maxLength={2000}
        />

        <div className="cx-actions">
          <span className="cx-hint">
            {isStreaming
              ? "الرد قيد الإنشاء — يمكنك الإيقاف في أي وقت"
              : "Enter للإرسال، وShift+Enter لسطر جديد"}
          </span>
          {value.length >= 1600 && (
            <span className="cx-counter" aria-live="polite">
              {value.length}/2000
            </span>
          )}
          <div className="cx-actions-buttons">
            <button
              type="button"
              className="cx-btn"
              onClick={onNewChat}
              disabled={isStreaming}
              title="بدء محادثة جديدة"
            >
              <PlusCircle size={15} aria-hidden="true" />
              <span>محادثة جديدة</span>
            </button>

            {isStreaming ? (
              <button type="button" className="cx-stop" onClick={onStop}>
                <Square size={14} fill="currentColor" aria-hidden="true" />
                <span>إيقاف</span>
              </button>
            ) : (
              <button
                type="button"
                className="cx-send"
                onClick={onSend}
                disabled={!canSend}
              >
                <Send size={16} aria-hidden="true" />
                <span>إرسال</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
