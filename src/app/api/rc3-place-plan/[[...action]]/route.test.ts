import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockGetCurrentSession() }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({ "X-Correlation-Id": "c1" }) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { GET, PATCH, POST } from "./route";

const BACKEND = "http://mock-backend/api/v1/rc3-places/plan";
const ctx = (...action: string[]) => ({ params: Promise.resolve({ action }) });
const request = (path: string, method = "GET", body?: unknown) =>
  new NextRequest(`http://localhost/api/rc3-place-plan${path}`, { method, ...(body ? { body: JSON.stringify(body) } : {}) });
const sent = () => {
  const [url, init] = mockFetch.mock.calls[0];
  return { url, method: init.method, body: init.body ? JSON.parse(init.body) : undefined, headers: init.headers };
};

function backendReturns(data: unknown, status = 200) {
  mockFetch.mockResolvedValue({ ok: status < 400, status, text: async () => JSON.stringify(data) });
}

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
  mockGetCurrentSession.mockReset();
  mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c", role: "user" });
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

describe("the place plan proxy", () => {
  it("reads the plan for the page's project and run, as the session", async () => {
    backendReturns({ groups: [] });
    expect((await GET(request("?projectId=p1&runId=r1&uid=x"), ctx())).status).toBe(200);
    expect(sent().url).toBe(`${BACKEND}?project_id=p1&run_id=r1`);
    expect(sent().headers["X-User-Id"]).toBe("u1");
  });

  it("passes on only what each action takes; the page's price never reaches the backend", async () => {
    backendReturns({ outcome: "started" });
    await POST(request("", "POST", { projectId: "p1", runId: "r1", estimateUsd: 0.2, uid: "x" }), ctx());
    expect(sent()).toMatchObject({ url: BACKEND, method: "POST", body: { project_id: "p1", run_id: "r1", places: null } });
    mockFetch.mockClear();
    await POST(request("/pictures", "POST", { projectId: "p1", place: "L1", rooms: ["L1"], count: 2, estimateUsd: 1 }), ctx("pictures"));
    expect(sent()).toMatchObject({ url: `${BACKEND}/pictures`, method: "POST" });
    expect(sent().body).toEqual({ project_id: "p1", place: "L1", rooms: ["L1"], count: 2 });
    mockFetch.mockClear();
    await PATCH(request("", "PATCH", { projectId: "p1", place: "L1", op: "remove", target: "bed" }), ctx());
    expect(sent()).toMatchObject({ url: BACKEND, method: "PATCH", body: { project_id: "p1", place: "L1", op: "remove", target: "bed", values: null } });
  });

  it("gives the page the refusal's code, and knows no other action", async () => {
    backendReturns({ detail: { code: "does_not_fit", message: "No room there" } }, 409);
    const res = await PATCH(request("", "PATCH", { projectId: "p1" }), ctx());
    expect(res.status).toBe(409);
    expect(await res.json()).toEqual({ error: "No room there", code: "does_not_fit" });
    expect((await PATCH(request("/pictures", "PATCH", {}), ctx("pictures"))).status).toBe(404);
    expect((await GET(request("/pictures"), ctx("pictures"))).status).toBe(404);
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });

  it("asks who it is first", async () => {
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await POST(request("", "POST", { projectId: "p1" }), ctx())).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();
  });
});
