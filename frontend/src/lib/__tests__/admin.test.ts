import { afterEach, describe, expect, it, vi } from "vitest";
import { AdminError, request } from "../institution/admin";

function withStoredToken() {
  vi.stubGlobal("window", { localStorage: { getItem: () => "test-token" } });
}

describe("institution admin request errors", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("shows the safe 422 validation message returned by the API", async () => {
    withStoredToken();
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      status: 422,
      json: async () => ({
        detail: {
          code: "invalid_password",
          message: "كلمة المرور يجب أن تتضمن رقماً واحداً على الأقل.",
        },
      }),
    });
    vi.stubGlobal("fetch", fetchMock);

    const failure = await request("/users", { method: "POST", body: "{}" }).catch(error => error);

    expect(failure).toBeInstanceOf(AdminError);
    expect(failure).toMatchObject({
      status: 422,
      message: "كلمة المرور يجب أن تتضمن رقماً واحداً على الأقل.",
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("keeps the generic 422 fallback when the API does not return a safe message", async () => {
    withStoredToken();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: false,
      status: 422,
      json: async () => ({ detail: [{ loc: ["body", "password"], input: "secret-value" }] }),
    }));

    await expect(request("/users", { method: "POST", body: "{}" })).rejects.toMatchObject({
      status: 422,
      message: "راجع الحقول وأسماء المشاهد المسموحة.",
    });
  });

  it("shows the safe 409 conflict message returned by the API", async () => {
    withStoredToken();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: false,
      status: 409,
      json: async () => ({
        detail: {
          code: "member_conflict",
          message: "هذا البريد الإلكتروني مسجّل لحساب قائم؛ استخدم بريدًا مختلفًا لإضافة موظف جديد.",
        },
      }),
    }));

    await expect(request("/users", { method: "POST", body: "{}" })).rejects.toMatchObject({
      status: 409,
      message: "هذا البريد الإلكتروني مسجّل لحساب قائم؛ استخدم بريدًا مختلفًا لإضافة موظف جديد.",
    });
  });

  it("keeps the generic 409 fallback when the API does not return a safe message", async () => {
    withStoredToken();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: false,
      status: 409,
      json: async () => ({ detail: "account already exists: secret@example.com" }),
    }));

    await expect(request("/users", { method: "POST", body: "{}" })).rejects.toMatchObject({
      status: 409,
      message: "تعذّر حفظ العضو. راجع البريد والعضوية.",
    });
  });

  it("keeps status messages for other failures without reading sensitive bodies", async () => {
    withStoredToken();
    const json = vi.fn();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 403, json }));

    await expect(request("/users", { method: "POST", body: "{}" })).rejects.toMatchObject({
      status: 403,
      message: "لا تملك صلاحية تنفيذ هذه العملية.",
    });
    expect(json).not.toHaveBeenCalled();
  });
});
