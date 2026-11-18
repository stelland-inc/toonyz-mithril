import { beforeEach, describe, expect, it, vi } from "vitest";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockGetCurrentSession() }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({ "X-Correlation-Id": "c1" }) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { GET } from "./route";

function backendReturns(data: unknown, status = 200) {
  mockFetch.mockResolvedValue({ ok: status < 400, status, text: async () => JSON.stringify(data) });
}

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
  mockGetCurrentSession.mockReset();
  mockGetCurrentSession.mockResolvedValue({ userId: "a1", email: "a@b.c", role: "admin" });
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

describe("RC4 E4c continuity rules proxy", () => {
  it("is closed without RC3 and without a session", async () => {
    vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "false");
    expect((await GET()).status).toBe(404);
    vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await GET()).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("refuses anyone who is not an admin before reaching the backend", async () => {
    for (const role of ["user", undefined, ""]) {
      mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "", role });
      const res = await GET();
      expect(res.status).toBe(403);
      expect((await res.json()).code).toBe("forbidden");
    }
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("forwards an admin's read with the role and passes the body through", async () => {
    backendReturns({ record: { status: "missing" }, rules: [] });
    const res = await GET();
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ record: { status: "missing" }, rules: [] });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toMatch(/\/api\/v1\/rc3-approvals\/continuity-rules$/);
    expect(init.method).toBe("GET");
    expect(init.headers["X-User-Id"]).toBe("a1");
    expect(init.headers["X-User-Role"]).toBe("admin");
    expect(init.headers["X-Correlation-Id"]).toBe("c1");
  });

  it("passes a refusal through with its code (not_found hides the tab)", async () => {
    backendReturns({ detail: { code: "not_found", message: "Continuity rules are not enabled here" } }, 404);
    const res = await GET();
    expect(res.status).toBe(404);
    expect(await res.json()).toEqual({ error: "Continuity rules are not enabled here", code: "not_found" });
  });

  it("a backend that is not JSON is a 502", async () => {
    mockFetch.mockResolvedValue({ ok: true, status: 200, text: async () => "<html>" });
    expect((await GET()).status).toBe(502);
  });
});
