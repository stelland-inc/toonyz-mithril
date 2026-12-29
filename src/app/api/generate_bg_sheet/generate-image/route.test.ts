import { beforeEach, describe, expect, it, vi } from "vitest";

// Handoff open item: a place sheet is drawn on the app's keys, so the route checks who asks, for which project, and
// whether the balance covers it, before any provider is called. Every provider call here is a mock.
const mockSession = vi.fn();
const mockCanWrite = vi.fn();
const mockSpend = vi.fn();
const mockCallImage = vi.fn();
const mockCredit = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockSession() }));
vi.mock("@/lib/projectAccess", () => ({ canWriteProject: (u: unknown, p: unknown) => mockCanWrite(u, p) }));
vi.mock("@/lib/credits/spendCheck", () => ({ checkSpend: (...a: unknown[]) => mockSpend(...a) }));
vi.mock("@/lib/ai/imageRouter", () => ({ callImage: (...a: unknown[]) => mockCallImage(...a) }));
vi.mock("@/lib/ai/recordCredit", () => ({ recordImageCredit: (...a: unknown[]) => mockCredit(...a) }));
vi.mock("@/components/Mithril/services/firestore/pipelineSettings", () => ({ getPipelineSettings: async () => ({}) }));
vi.mock("@/lib/ai/routing", () => ({ resolveImageRoute: () => ({ provider: "openai", model: "gpt-image" }) }));

const OWNER = { userId: "u1", email: "o@test", role: "user" };
const fetchSpy = vi.fn();

async function draw(body: Record<string, unknown>) {
  const { POST } = await import("./route");
  const { FLOW_HEADER, TEXT_TO_VIDEO } = await import("@/lib/ai/openaiImage");
  const headers = new Headers({ [FLOW_HEADER]: TEXT_TO_VIDEO });
  const res = await POST({ json: async () => body, headers } as never);
  return { status: res.status, json: await res.json() };
}

beforeEach(() => {
  vi.clearAllMocks();
  mockSession.mockResolvedValue(OWNER);
  mockCanWrite.mockResolvedValue(true);
  mockSpend.mockResolvedValue({ allowed: true });
  mockCallImage.mockResolvedValue({
    response: { candidates: [{ content: { parts: [{ inlineData: { data: "AAAA" } }] } }] },
    route: { provider: "openai", model: "gpt-image" },
    usage: {},
    attempts: 1,
  });
  vi.stubGlobal("fetch", fetchSpy);
});

describe("generate_bg_sheet/generate-image checks before drawing", () => {
  it("draws for the project's owner once the balance is checked", async () => {
    const { status, json } = await draw({ prompt: "an empty kitchen", projectId: "proj1" });
    expect(status).toBe(200);
    expect(json.imageBase64).toBe("AAAA");
    expect(mockCanWrite).toHaveBeenCalledWith(OWNER, "proj1");
    expect(mockSpend).toHaveBeenCalledWith("u1", "o@test");
    expect(mockCallImage).toHaveBeenCalledTimes(1);
  });

  it("refuses without a session, and draws nothing", async () => {
    mockSession.mockResolvedValue(null);
    const { status } = await draw({ prompt: "an empty kitchen", projectId: "proj1" });
    expect(status).toBe(401);
    expect(mockSpend).not.toHaveBeenCalled();
    expect(mockCallImage).not.toHaveBeenCalled();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("refuses another user's project before the balance is read", async () => {
    mockCanWrite.mockResolvedValue(false);
    const { status, json } = await draw({ prompt: "an empty kitchen", projectId: "theirs" });
    expect(status).toBe(403);
    expect(json.code).toBe("forbidden");
    expect(mockSpend).not.toHaveBeenCalled();
    expect(mockCallImage).not.toHaveBeenCalled();
  });

  it("passes on the balance refusal with its code, and draws nothing", async () => {
    mockSpend.mockResolvedValue({ allowed: false, body: { error: "Not enough credit", code: "balance_too_low", balanceUsd: 0.1 } });
    const { status, json } = await draw({ prompt: "an empty kitchen", projectId: "proj1" });
    expect(status).toBe(402);
    expect(json.code).toBe("balance_too_low");
    expect(mockCallImage).not.toHaveBeenCalled();
  });

  it("a sheet with no project still needs a session and the balance check", async () => {
    const { status } = await draw({ prompt: "an empty kitchen" });
    expect(status).toBe(200);
    expect(mockCanWrite).not.toHaveBeenCalled();
    expect(mockSpend).toHaveBeenCalledTimes(1);
  });
});

describe("checkSpend", () => {
  it("allowed, refused with the submit's fields, and let through when the check itself is broken", async () => {
    const { checkSpend } = await vi.importActual<typeof import("@/lib/credits/spendCheck")>("@/lib/credits/spendCheck");
    const answer = (status: number, body: unknown) =>
      vi.fn().mockResolvedValue({ status, ok: status < 400, json: async () => body });

    const ok = answer(200, { allowed: true });
    expect(await checkSpend("u1", "e", 1, ok as never)).toEqual({ allowed: true });
    const [url, init] = ok.mock.calls[0];
    expect(String(url)).toMatch(/\/api\/v1\/credits\/spend-check$/);
    expect(JSON.parse(init.body)).toEqual({ job_type: "rc3_image_draw", count: 1 });
    expect(init.headers["X-User-Id"]).toBe("u1");

    const low = answer(402, { detail: { code: "no_credits", message: "No credit left.", balanceUsd: 0 } });
    const refused = await checkSpend("u1", "e", 1, low as never);
    expect(refused).toMatchObject({ allowed: false, body: { code: "no_credits", error: "No credit left." } });

    expect(await checkSpend("u1", "e", 1, answer(500, {}) as never)).toEqual({ allowed: true });
    expect(await checkSpend("u1", "e", 1, vi.fn().mockRejectedValue(new TypeError("fetch failed")) as never)).toEqual({ allowed: true });
  });
});
