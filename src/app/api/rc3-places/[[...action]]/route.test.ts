import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockGetCurrentSession() }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({ "X-Correlation-Id": "c1" }) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { GET } from "./route";

const ctx = (...action: string[]) => ({ params: Promise.resolve({ action }) });
const get = (path: string) => new NextRequest(`http://localhost/api/rc3-places${path}`);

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

describe("place-set proxy, GET", () => {
  it("B-3: relays the walls a direction needs, with the session's identity and only its three ids", async () => {
    backendReturns({ backgrounds: [{ assetId: "BG:L1", walls: [] }] });
    const res = await GET(get("/needs?projectId=p1&runId=r1&directionId=d1&extra=1"), ctx("needs"));
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ backgrounds: [{ assetId: "BG:L1", walls: [] }] });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toBe("http://mock-backend/api/v1/rc3-places/needs?project_id=p1&run_id=r1&direction_id=d1");
    expect(init.method).toBeUndefined();
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(init.headers["X-Internal-Secret"]).toBe("test-secret");
    expect(init.headers["X-Correlation-Id"]).toBe("c1");
  });

  it("B-3: refuses a missing id before calling the backend, and relays the backend's refusal", async () => {
    for (const query of ["runId=r1&directionId=d1", "projectId=p1&directionId=d1", "projectId=p1&runId=r1&directionId="]) {
      expect((await GET(get(`/needs?${query}`), ctx("needs"))).status).toBe(400);
    }
    expect(mockFetch).not.toHaveBeenCalled();
    backendReturns({ detail: { code: "not_found", message: "No such direction" } }, 404);
    const res = await GET(get("/needs?projectId=p1&runId=r1&directionId=d1"), ctx("needs"));
    expect(res.status).toBe(404);
    expect(await res.json()).toEqual({ error: "No such direction", code: "not_found" });
  });

  it("keeps the place read as it was, and refuses any other action", async () => {
    backendReturns({ backgroundId: "b1", plates: [] });
    expect((await GET(get("?projectId=p1&backgroundId=b1"), ctx())).status).toBe(200);
    expect(mockFetch.mock.calls[0][0]).toBe("http://mock-backend/api/v1/rc3-places?project_id=p1&background_id=b1");
    expect((await GET(get("/read?projectId=p1"), ctx("read"))).status).toBe(404);
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });

  it("is closed without a session", async () => {
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await GET(get("/needs?projectId=p1&runId=r1&directionId=d1"), ctx("needs"))).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();
  });
});
