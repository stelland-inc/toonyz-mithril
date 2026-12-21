import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockGetCurrentSession() }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({ "X-Correlation-Id": "c1" }) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { GET } from "./route";
import { POST as ACCEPT } from "./accept/route";
import { POST as DISMISS } from "./dismiss/route";

const post = (handler: typeof ACCEPT, path: string, body: unknown) =>
  handler(new NextRequest(`http://localhost/api/rc3-duration-advice${path}`, { method: "POST", body: JSON.stringify(body) }));

function backendReturns(body: unknown, status = 200) {
  mockFetch.mockResolvedValue({ ok: status < 400, status, text: async () => JSON.stringify(body) });
}

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
  mockGetCurrentSession.mockReset();
  mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c", role: "user" });
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

describe("length suggestion proxy", () => {
  it("reads with the session's identity and only the run's ids", async () => {
    backendReturns({ show: false, advice: null });
    const res = await GET(new NextRequest("http://localhost/api/rc3-duration-advice?projectId=p1&runId=r1&directionId=d1&x=1"));
    expect(res.status).toBe(200);
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toBe("http://mock-backend/api/v1/rc3-duration-advice?project_id=p1&run_id=r1&direction_id=d1");
    expect(init.method).toBe("GET");
    expect(init.headers["X-User-Id"]).toBe("u1");
  });

  it("accepts with the chosen length and dismisses without one", async () => {
    backendReturns({ targetSec: 48, redo: [] });
    expect((await post(ACCEPT, "/accept", { projectId: "p1", runId: "r1", toSec: 48, userId: "someone-else" })).status).toBe(200);
    expect(mockFetch.mock.calls[0][0]).toBe("http://mock-backend/api/v1/rc3-duration-advice/accept");
    expect(JSON.parse(mockFetch.mock.calls[0][1].body)).toEqual({ project_id: "p1", run_id: "r1", direction_id: null, to_sec: 48 });
    backendReturns({ targetSec: 30 });
    expect((await post(DISMISS, "/dismiss", { projectId: "p1", runId: "r1", directionId: "d1" })).status).toBe(200);
    expect(JSON.parse(mockFetch.mock.calls[1][1].body)).toEqual({ project_id: "p1", run_id: "r1", direction_id: "d1" });
  });

  it("refuses missing ids or length before calling the backend, and relays its refusals", async () => {
    expect((await GET(new NextRequest("http://localhost/api/rc3-duration-advice?projectId=p1"))).status).toBe(400);
    expect((await post(ACCEPT, "/accept", { projectId: "p1", runId: "r1" })).status).toBe(400);
    expect((await post(DISMISS, "/dismiss", { runId: "r1" })).status).toBe(400);
    expect(mockFetch).not.toHaveBeenCalled();
    backendReturns({ detail: { code: "target_duration_out_of_range", message: "between 1 and 180" } }, 400);
    const refused = await post(ACCEPT, "/accept", { projectId: "p1", runId: "r1", toSec: 500 });
    expect(refused.status).toBe(400);
    expect(await refused.json()).toEqual({ error: "between 1 and 180", code: "target_duration_out_of_range" });
  });

  it("asks nothing for a signed-out visitor", async () => {
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await GET(new NextRequest("http://localhost/api/rc3-duration-advice?projectId=p1&runId=r1"))).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();
  });
});
