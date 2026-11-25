import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockGetCurrentSession() }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({ "X-Correlation-Id": "c1" }) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { GET } from "./route";

const get = (query: string) => GET(new NextRequest(`http://localhost/api/rc3-blocking${query}`));
const IDS = "?projectId=p1&runId=r1&directionId=d1";

function backendReturns(body: string, status = 200) {
  mockFetch.mockResolvedValue({ ok: status < 400, status, text: async () => body });
}

afterEach(() => vi.unstubAllEnvs());
beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
  mockGetCurrentSession.mockReset();
  mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c", role: "user" });
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

describe("blocking proxy", () => {
  it("relays one direction's plan with the session's identity and only its three ids", async () => {
    backendReturns(JSON.stringify({ version: 1, scenes: [] }));
    const res = await get(`${IDS}&extra=1`);
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ version: 1, scenes: [] });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toBe("http://mock-backend/api/v1/rc3-blocking?project_id=p1&run_id=r1&direction_id=d1");
    expect(init.method).toBeUndefined();
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(init.headers["X-Internal-Secret"]).toBe("test-secret");
    expect(init.headers["X-Correlation-Id"]).toBe("c1");
  });

  // Owner decision of 2026-11-25: on in every environment; only the RC3 kill-switch can hide it.
  it.each([
    ["Sandbox", { NODE_ENV: "development", VERCEL_ENV: "development" }],
    ["Staging", { NODE_ENV: "production", VERCEL_ENV: "preview" }],
    ["Production", { NODE_ENV: "production", VERCEL_ENV: "production" }],
  ])("is open in %s with nothing of its own to configure", async (_name, env) => {
    for (const [key, value] of Object.entries(env)) vi.stubEnv(key, value);
    for (const leftover of [undefined, "false"]) {
      vi.stubEnv("RC3_BLOCKING_ENABLED", leftover);
      vi.stubEnv("NEXT_PUBLIC_RC3_BLOCKING_ENABLED", leftover);
      backendReturns(JSON.stringify({ version: 1, scenes: [] }));
      expect((await get(IDS)).status).toBe(200);
    }
    vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "false");
    expect((await get(IDS)).status).toBe(404);
  });

  it("refuses a missing id before calling the backend", async () => {
    for (const query of ["", "?runId=r1&directionId=d1", "?projectId=p1&directionId=d1", "?projectId=p1&runId=r1&directionId="]) {
      expect((await get(query)).status).toBe(400);
    }
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("relays the backend's refusal, with its own sentence and code", async () => {
    backendReturns(JSON.stringify({ detail: { code: "forbidden", message: "Only the project's owner" } }), 403);
    const typed = await get(IDS);
    expect(typed.status).toBe(403);
    expect(await typed.json()).toEqual({ error: "Only the project's owner", code: "forbidden" });
    backendReturns(JSON.stringify({ detail: "Not Found" }), 404);
    expect(await (await get(IDS)).json()).toEqual({ error: "Not Found" });
  });

  it("answers an unreadable or unreachable backend without throwing", async () => {
    backendReturns("<html>");
    expect((await get(IDS)).status).toBe(502);
    mockFetch.mockRejectedValue(new Error("down"));
    expect((await get(IDS)).status).toBe(500);
  });

  it("asks nothing for a signed-out visitor", async () => {
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await get(IDS)).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();
  });
});
