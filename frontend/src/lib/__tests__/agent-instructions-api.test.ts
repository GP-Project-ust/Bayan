import { afterEach, describe, expect, it, vi } from "vitest";
import {
  AgentInstructionsApiError,
  agentInstructionsApi,
  getInstructions,
  resetInstructions,
  updateInstructions,
} from "../agent-instructions-api";
import type { AgentInstructionsCatalog } from "@/types/agent-instructions";

/** عينة سجل صالحة مطابقة لعقد الخادم. */
const catalog: AgentInstructionsCatalog = {
  can_persist: true,
  agents: [
    {
      agent_key: "supervisor",
      name: "المشرف",
      description: "يوجّه الأسئلة ويجيب مباشرة عن الاستشارات العامة",
      applies_to: "برومبت التوجيه والإجابة المباشرة",
      instructions: "توجيه افتراضي للمشرف",
      default_instructions: "توجيه افتراضي للمشرف",
      is_default: true,
      can_persist: true,
      updated_at: null,
      updated_by: null,
    },
    {
      agent_key: "sql_agent",
      name: "وكيل SQL",
      description: "يحوّل السؤال إلى استعلام قراءة فقط",
      applies_to: "رسالة النظام في برومبت توليد SQL",
      instructions: "توجيه مخصص من المدير",
      default_instructions: "التوجيه الافتراضي",
      is_default: false,
      can_persist: true,
      updated_at: "2026-12-12T10:00:00Z",
      updated_by: "مدير المنصة",
    },
  ],
};

function installSession(roles = ["platform_admin"]): void {
  const values = new Map([
    ["bayan.auth.token", "test-token"],
    ["bayan.auth.user", JSON.stringify({ roles })],
  ]);
  vi.stubGlobal("window", {
    localStorage: {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => values.set(key, value),
      removeItem: (key: string) => values.delete(key),
    },
  });
}

function response(status: number, body?: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("agent-instructions-api — قراءة السجل العام", () => {
  it("يقرأ السجل دون توكن (نقطة عامة) ويرفض الحمولة غير الصالحة", async () => {
    const fetchMock = vi.fn().mockResolvedValue(response(200, catalog));
    vi.stubGlobal("fetch", fetchMock);
    await expect(getInstructions()).resolves.toEqual(catalog);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("http://localhost:8000/api/v1/ai/agent-instructions");
    expect(init.method).toBe("GET");

    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response(200, { agents: [] })));
    await expect(getInstructions()).rejects.toThrow("بيانات غير صالحة");
  });

  it("يرفض استجابة 503 برسالة عربية", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response(503)));
    await expect(getInstructions()).rejects.toMatchObject({
      status: 503,
      message: "خدمة هندسة الأوامر غير متاحة مؤقتًا.",
    });
  });
});

describe("agent-instructions-api — التحديث وإعادة التعيين", () => {
  it("يفشل مغلقاً قبل الشبكة بلا جلسة", async () => {
    vi.stubGlobal("window", { localStorage: { getItem: () => null } });
    await expect(
      agentInstructionsApi.updateInstructions("sql_agent", { instructions: "توجيه جديد" })
    ).rejects.toMatchObject({ status: 401, code: "identity_required" });
    await expect(agentInstructionsApi.resetInstructions("sql_agent")).rejects.toBeInstanceOf(
      AgentInstructionsApiError
    );
  });

  it("يرسل PUT بالتوكن والحمولة الصحيحة", async () => {
    installSession();
    const updated = catalog.agents[1];
    const fetchMock = vi.fn().mockResolvedValue(response(200, updated));
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      updateInstructions("sql_agent", { instructions: "توجيه جديد من المدير" })
    ).resolves.toEqual(updated);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("http://localhost:8000/api/v1/ai/agent-instructions/sql_agent");
    expect(init.method).toBe("PUT");
    expect(init.headers).toMatchObject({
      Authorization: "Bearer test-token",
      "Content-Type": "application/json",
    });
    expect(JSON.parse(String(init.body))).toEqual({ instructions: "توجيه جديد من المدير" });
  });

  it("يرسل reset كـ POST ويحترم رسالة 422 التفصيلية", async () => {
    installSession();
    const fetchMock = vi.fn().mockResolvedValue(response(200, catalog.agents[1]));
    vi.stubGlobal("fetch", fetchMock);
    await expect(agentInstructionsApi.resetInstructions("sql_agent")).resolves.toEqual(
      catalog.agents[1]
    );
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("http://localhost:8000/api/v1/ai/agent-instructions/sql_agent/reset");
    expect(init.method).toBe("POST");

    const rejection = response(422, {
      detail: { code: "invalid_instructions", message: "التوجيهات قصيرة جداً" },
    });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(rejection));
    await expect(
      agentInstructionsApi.updateInstructions("sql_agent", { instructions: "قصير" })
    ).rejects.toMatchObject({ status: 422, message: "التوجيهات قصيرة جداً" });
  });

  it("يرفض 404 للوكيل غير المعروف", async () => {
    installSession();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response(404)));
    await expect(
      agentInstructionsApi.updateInstructions("not_an_agent", { instructions: "توجيه" })
    ).rejects.toMatchObject({ status: 404 });
  });
});
