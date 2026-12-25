"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  Bot,
  CheckCircle2,
  Loader2,
  RefreshCw,
  RotateCcw,
  Save,
  ScrollText,
} from "lucide-react";
import { getStoredUser } from "@/lib/auth";
import { agentInstructionsApi } from "@/lib/agent-instructions-api";
import type { AgentInstructionView } from "@/types/agent-instructions";

export type InstructionsLoadState = "loading" | "success" | "error";
export type InstructionsNotice = { tone: "success" | "error"; message: string } | null;

export const MIN_INSTRUCTIONS_LENGTH = 10;
export const MAX_INSTRUCTIONS_LENGTH = 6000;

/** تنسيق طابع زمني ISO بشكل ثابت (غريغوري) دون الاعتماد على بيئة اللغة. */
export function formatInstructionsTimestamp(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}/${pad(date.getMonth() + 1)}/${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/** تحقق قبل الشبكة — نفس حدود عقد الخادم حرفياً. */
export function validateInstructionsText(text: string): string | null {
  const trimmed = text.trim();
  if (trimmed.length < MIN_INSTRUCTIONS_LENGTH) {
    return `التوجيهات قصيرة جداً — ${MIN_INSTRUCTIONS_LENGTH} أحرف على الأقل (أو أعد التعيين للافتراضي).`;
  }
  if (trimmed.length > MAX_INSTRUCTIONS_LENGTH) {
    return `التوجيهات أطول من الحد الأقصى (${MAX_INSTRUCTIONS_LENGTH} حرفاً).`;
  }
  return null;
}

/** التحقق من دفعة كاملة — يعيد مفتاح أول وكيل غير صالح أو null. */
export function findInvalidDraft(drafts: Record<string, string>): string | null {
  for (const [key, text] of Object.entries(drafts)) {
    if (validateInstructionsText(text)) return key;
  }
  return null;
}

interface AgentCardProps {
  agent: AgentInstructionView;
  draft: string;
  onDraftChange: (value: string) => void;
  onSave: () => void;
  onReset: () => void;
  busy: boolean;
  savingAgent: string | null;
}

function AgentCard({
  agent,
  draft,
  onDraftChange,
  onSave,
  onReset,
  busy,
  savingAgent,
}: AgentCardProps) {
  const dirty = draft.trim() !== agent.instructions.trim();
  const invalid = validateInstructionsText(draft);
  const operating = savingAgent === agent.agent_key;
  const inputId = `agent-instructions-${agent.agent_key}`;

  return (
    <section
      className="rounded-2xl border border-[#E2E8F0] bg-white p-5 shadow-sm"
      aria-labelledby={`${inputId}-title`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#EFFBFC] text-[#007681]">
            <Bot className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <h3 id={`${inputId}-title`} className="text-sm font-bold text-[#0A2342]">
              {agent.name}
              <span className="ms-2 rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-600" dir="ltr">
                {agent.agent_key}
              </span>
            </h3>
            <p className="mt-0.5 text-xs leading-5 text-slate-600">{agent.description}</p>
            <p className="mt-0.5 text-[11px] text-[#00636D]">موضع التطبيق: {agent.applies_to}</p>
          </div>
        </div>
        <span
          className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-bold ${
            agent.is_default ? "bg-slate-100 text-slate-700" : "bg-emerald-100 text-emerald-800"
          }`}
        >
          {agent.is_default ? "التوجيه الافتراضي" : "توجيه مخصص"}
        </span>
      </div>

      <label htmlFor={inputId} className="mt-4 block text-xs font-semibold text-[#0A2342]">
        توجيهات الوكيل (تُلحق ببرومبته الأساسي ولا تلغي قواعد الأمان)
      </label>
      <textarea
        id={inputId}
        value={draft}
        onChange={(event) => onDraftChange(event.currentTarget.value)}
        disabled={busy || !agent.can_persist}
        rows={5}
        aria-describedby={`${inputId}-hint`}
        aria-invalid={invalid ? "true" : undefined}
        className={`mt-2 block w-full rounded-lg border bg-white p-2.5 text-sm leading-6 text-[#0A2342] shadow-sm disabled:cursor-not-allowed disabled:opacity-60 ${
          invalid ? "border-rose-400" : "border-slate-300"
        }`}
      />
      {invalid && dirty && (
        <p className="mt-1.5 flex items-center gap-1.5 text-[11px] font-semibold text-rose-700">
          <AlertCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          {invalid}
        </p>
      )}
      <p id={`${inputId}-hint`} className="mt-1.5 text-[11px] leading-5 text-slate-500">
        {MIN_INSTRUCTIONS_LENGTH}–{MAX_INSTRUCTIONS_LENGTH} حرفاً · آخر تحديث{" "}
        {formatInstructionsTimestamp(agent.updated_at)}
        {agent.updated_by ? ` · بواسطة ${agent.updated_by}` : ""}
      </p>

      <div className="mt-4 flex flex-col gap-2.5 sm:flex-row">
        <button
          type="button"
          onClick={onSave}
          disabled={!dirty || Boolean(invalid) || busy || !agent.can_persist}
          className="inline-flex items-center justify-center gap-2 rounded-xl bg-[#007681] px-4 py-2.5 text-sm font-bold text-white shadow-sm hover:bg-[#00636D] disabled:cursor-not-allowed disabled:opacity-50 sm:w-auto"
        >
          {operating ? (
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
          ) : (
            <Save className="h-4 w-4" aria-hidden="true" />
          )}
          <span>{operating ? "جارٍ الحفظ…" : "حفظ التوجيهات"}</span>
        </button>
        <button
          type="button"
          onClick={onReset}
          disabled={busy || !agent.can_persist || agent.is_default}
          className="inline-flex items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-[#0A2342] shadow-sm hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50 sm:w-auto"
        >
          <RotateCcw className="h-4 w-4" aria-hidden="true" />
          <span>إعادة للافتراضي</span>
        </button>
      </div>
    </section>
  );
}

export function AgentInstructionsTab({ className = "" }: { className?: string }) {
  const [agents, setAgents] = useState<AgentInstructionView[]>([]);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [loadState, setLoadState] = useState<InstructionsLoadState>("loading");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [notice, setNotice] = useState<InstructionsNotice>(null);
  const [savingAgent, setSavingAgent] = useState<string | null>(null);
  const mounted = useRef(true);
  const activeLoad = useRef<AbortController | null>(null);
  const canManage = Boolean(
    getStoredUser()?.roles.some((r) => r === "platform_admin" || r === "admin" || r === "owner")
  );

  const load = useCallback(async (): Promise<boolean> => {
    activeLoad.current?.abort();
    const controller = new AbortController();
    activeLoad.current = controller;
    setLoadState("loading");
    setLoadError(null);
    try {
      const catalog = await agentInstructionsApi.getInstructions(controller.signal);
      if (!mounted.current) return false;
      setAgents(catalog.agents);
      setDrafts(Object.fromEntries(catalog.agents.map((a) => [a.agent_key, a.instructions])));
      setLoadState("success");
      return true;
    } catch (error) {
      if (
        !mounted.current ||
        (error instanceof DOMException && error.name === "AbortError")
      ) {
        return false;
      }
      setAgents([]);
      setDrafts({});
      setLoadState("error");
      setLoadError(error instanceof Error ? error.message : "تعذر تحميل أوامر الوكلاء.");
      return false;
    }
  }, []);

  useEffect(() => {
    mounted.current = true;
    void load();
    return () => {
      mounted.current = false;
      activeLoad.current?.abort();
      setAgents([]);
    };
  }, [load]);

  const handleDraftChange = useCallback((agentKey: string, value: string) => {
    setDrafts((current) => ({ ...current, [agentKey]: value }));
  }, []);

  const applyAgent = (updated: AgentInstructionView) => {
    setAgents((current) =>
      current.map((agent) => (agent.agent_key === updated.agent_key ? updated : agent))
    );
    setDrafts((current) => ({ ...current, [updated.agent_key]: updated.instructions }));
  };

  const handleSave = async (agent: AgentInstructionView) => {
    if (!canManage) {
      setNotice({ tone: "error", message: "حفظ التوجيهات يتطلب دور مدير المنصة." });
      return;
    }
    const text = (drafts[agent.agent_key] ?? "").trim();
    const invalid = validateInstructionsText(text);
    if (invalid) {
      setNotice({ tone: "error", message: `${agent.name}: ${invalid}` });
      return;
    }
    if (text === agent.instructions.trim()) return;
    setSavingAgent(agent.agent_key);
    setNotice(null);
    try {
      const updated = await agentInstructionsApi.updateInstructions(agent.agent_key, {
        instructions: text,
      });
      if (!mounted.current) return;
      applyAgent(updated);
      setNotice({ tone: "success", message: `حُفظت توجيهات «${agent.name}» وسريت فوراً في برومبته.` });
    } catch (error) {
      if (mounted.current) {
        setNotice({
          tone: "error",
          message: error instanceof Error ? error.message : "تعذر حفظ التوجيهات.",
        });
      }
    } finally {
      if (mounted.current) setSavingAgent(null);
    }
  };

  const handleReset = async (agent: AgentInstructionView) => {
    if (!canManage) {
      setNotice({ tone: "error", message: "إعادة التعيين تتطلب دور مدير المنصة." });
      return;
    }
    setSavingAgent(agent.agent_key);
    setNotice(null);
    try {
      const updated = await agentInstructionsApi.resetInstructions(agent.agent_key);
      if (!mounted.current) return;
      applyAgent(updated);
      setNotice({ tone: "success", message: `أُعيدت توجيهات «${agent.name}» إلى الافتراضي.` });
    } catch (error) {
      if (mounted.current) {
        setNotice({
          tone: "error",
          message: error instanceof Error ? error.message : "تعذر إعادة التعيين.",
        });
      }
    } finally {
      if (mounted.current) setSavingAgent(null);
    }
  };

  return (
    <div className={`space-y-4 ${className}`}>
      <section className="rounded-2xl border border-[#007681]/25 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-start gap-3">
            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-[#EFFBFC] text-[#007681]">
              <ScrollText className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <h2 className="text-base font-bold text-[#0A2342]">هندسة أوامر الوكلاء</h2>
              <p className="text-xs font-medium leading-5 text-[#00636D]">
                توجيهات قابلة للتحرير تُلحق ببرومبت كل وكيل وتسري فوراً — قواعد الأمان
                (القراءة فقط والاستناد للمصادر) محصّنة ولا تلغيها التوجيهات أبداً.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => void load()}
            disabled={loadState === "loading"}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#007681]/35 bg-[#EFFBFC] px-3 py-1.5 text-xs font-semibold text-[#004D54] hover:bg-[#CBF4F7] disabled:opacity-60"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${loadState === "loading" ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            <span>تحديث</span>
          </button>
        </div>
      </section>

      {notice && (
        <div
          role="status"
          aria-live="polite"
          className={`flex items-start gap-2 rounded-xl border px-4 py-3 text-sm font-semibold ${
            notice.tone === "success"
              ? "border-emerald-200 bg-emerald-50 text-emerald-800"
              : "border-rose-200 bg-rose-50 text-rose-800"
          }`}
        >
          {notice.tone === "success" ? (
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          ) : (
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          )}
          <span>{notice.message}</span>
        </div>
      )}

      {loadState === "loading" && (
        <div className="flex items-center justify-center gap-2 rounded-xl border border-slate-200 bg-white py-10 text-sm font-medium text-slate-600">
          <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
          <span>جارٍ تحميل أوامر الوكلاء…</span>
        </div>
      )}

      {loadState === "error" && (
        <div className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm font-medium text-amber-900">
          {loadError} — تحقق من تشغيل خدمة البيانات ثم أعد المحاولة.
        </div>
      )}

      {loadState === "success" && (
        <div className="space-y-4">
          {agents.map((agent) => (
            <AgentCard
              key={agent.agent_key}
              agent={agent}
              draft={drafts[agent.agent_key] ?? agent.instructions}
              onDraftChange={(value) => handleDraftChange(agent.agent_key, value)}
              onSave={() => void handleSave(agent)}
              onReset={() => void handleReset(agent)}
              busy={savingAgent !== null}
              savingAgent={savingAgent}
            />
          ))}
        </div>
      )}

      {!canManage && loadState === "success" && (
        <p className="flex items-center gap-1.5 text-[11px] leading-5 text-amber-800">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          تعديل التوجيهات يتطلب دور مدير المنصة — يتحقق الخادم من الصلاحية عند كل طلب.
        </p>
      )}
    </div>
  );
}
