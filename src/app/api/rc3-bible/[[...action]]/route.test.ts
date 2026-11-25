import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockGetCurrentSession() }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({ "X-Correlation-Id": "c1" }) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { GET, POST } from "./route";

const ctx = (...action: string[]) => ({ params: Promise.resolve({ action }) });
const get = (path: string) => new NextRequest(`http://localhost/api/rc3-bible/${path}`);
const post = (body: unknown) =>
  new NextRequest("http://localhost/api/rc3-bible/decisions", { method: "POST", body: JSON.stringify(body) });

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

describe("RC4 E2-3 Bible review proxy", () => {
  it("is closed without RC3 and without a session", async () => {
    vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "false");
    expect((await GET(get("project-rooms?projectId=p1"), ctx("project-rooms"))).status).toBe(404);
    vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await GET(get("project-rooms?projectId=p1"), ctx("project-rooms"))).status).toBe(401);
    expect((await POST(post({}), ctx("decisions"))).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("relays project rooms with the session's identity and only the known parameter", async () => {
    backendReturns({ projectId: "p1", roots: [], rooms: [] });
    const res = await GET(get("project-rooms?projectId=p1&extra=1&root=../x"), ctx("project-rooms"));
    expect(res.status).toBe(200);
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toBe("http://mock-backend/api/v1/rc3-bible/project-rooms?projectId=p1");
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(init.headers["X-Internal-Secret"]).toBe("test-secret");
    expect(init.headers["X-User-Role"]).toBe("user");
    expect(init.headers["X-Correlation-Id"]).toBe("c1");
  });

  it("relays a room review and refuses malformed ids before calling the backend", async () => {
    backendReturns({ roomId: "room_1" });
    const res = await GET(get("room?root=series%2FS1&envId=env_1&roomId=room_1"), ctx("room"));
    expect(res.status).toBe(200);
    expect(mockFetch.mock.calls[0][0]).toBe("http://mock-backend/api/v1/rc3-bible/room?root=series%2FS1&envId=env_1&roomId=room_1");
    for (const bad of ["room?root=series%2F..%2Fx&envId=e&roomId=r", "room?root=other%2FS1&envId=e&roomId=r", "room?root=series%2FS1&envId=e%2Fx&roomId=r", "project-rooms?projectId=a%2Fb"]) {
      const name = bad.split("?")[0];
      expect((await GET(get(bad), ctx(name))).status).toBe(400);
    }
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });

  it("exposes exactly its calls and nothing else", async () => {
    for (const [method, action] of [["GET", ["decisions"]], ["GET", ["other"]], ["GET", ["room", "x"]], ["GET", []], ["POST", ["room"]], ["POST", ["project-rooms"]], ["POST", ["decisions", "x"]], ["POST", []],
      // RC4 E2-6: only the three view POSTs and the views GET are added
      ["GET", ["views", "draw"]], ["POST", ["views"]], ["POST", ["views", "delete"]], ["POST", ["views", "draw", "x"]], ["POST", ["other", "draw"]], ["POST", ["views", "constructor"]]] as const) {
      const res = method === "GET" ? await GET(get("x"), ctx(...action)) : await POST(post({}), ctx(...action));
      expect(res.status).toBe(404);
    }
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("forwards only the decision fields the backend reads; a client-sent actor is dropped", async () => {
    backendReturns({ decision: { n: 2 }, decisionVersion: 2, replayed: false });
    const body = {
      root: "series/S1", envId: "e", roomId: "r", action: "approve", expectedDecisionVersion: 1, requestId: "rq_12345678",
      reason: "checked", checklist: { structure: "ok" }, overrideReason: "x", version: 3, to: 0, group: "A", viewId: "v",
    };
    const res = await POST(post({ ...body, by: "owner:someone-else", evil: true }), ctx("decisions"));
    expect(res.status).toBe(200);
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toBe("http://mock-backend/api/v1/rc3-bible/decisions");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual(body);
    expect(init.headers["X-User-Id"]).toBe("u1");
  });

  it("forwards the E2-4 wall-order edit fields, still dropping anything else", async () => {
    backendReturns({ decision: { n: 3 }, decisionVersion: 3, replayed: false });
    const body = {
      root: "series/S1", envId: "e", roomId: "r", action: "propose_objects", expectedDecisionVersion: 2,
      requestId: "rq_12345678", reason: "desk first", kind: "correction",
      objects: [{ objectId: "obj_desk", against: "N", order: 1 }, { name: "plant", category: "decor", against: null, order: null }],
    };
    await POST(post({ ...body, by: "owner:x", position: { x: 1 } }), ctx("decisions"));
    expect(JSON.parse(mockFetch.mock.calls[0][1].body)).toEqual(body);
  });

  it("refuses a body that is not a JSON object", async () => {
    const bad = new NextRequest("http://localhost/api/rc3-bible/decisions", { method: "POST", body: "[1,2]" });
    expect((await POST(bad, ctx("decisions"))).status).toBe(400);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("relays the whole refusal detail, including the current decision version", async () => {
    backendReturns({ detail: { code: "decision_conflict", message: "stale", currentDecisionVersion: 3 } }, 409);
    const res = await POST(post({ action: "approve" }), ctx("decisions"));
    expect(res.status).toBe(409);
    expect(await res.json()).toEqual({ error: "stale", code: "decision_conflict", currentDecisionVersion: 3 });
    backendReturns({ detail: "Not Found" }, 404);
    const gate = await GET(get("project-rooms?projectId=p1"), ctx("project-rooms"));
    expect([gate.status, await gate.json()]).toEqual([404, { error: "Not Found" }]);
  });

  it("relays the RC4 E2-6 views read with only its known parameters", async () => {
    backendReturns({ coverage: {} });
    const res = await GET(get("views?root=series%2FS1&envId=env_1&roomId=room_1&extra=1"), ctx("views"));
    expect(res.status).toBe(200);
    expect(mockFetch.mock.calls[0][0]).toBe("http://mock-backend/api/v1/rc3-bible/views?root=series%2FS1&envId=env_1&roomId=room_1");
    expect((await GET(get("views?root=..&envId=e&roomId=r"), ctx("views"))).status).toBe(400);
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });

  it("forwards each RC4 E2-6 view POST with only its own fields", async () => {
    backendReturns({ state: "done" });
    const where = { root: "series/S1", envId: "e", roomId: "r" };
    const cases: Array<[string, Record<string, unknown>]> = [
      ["draw", { ...where, wall: "E", note: "plain wall", requestId: "rq_12345678", confirmCostUsd: 0.156 }],
      ["check", { ...where, viewId: "view_1", requestId: "rq_12345679", confirmCostUsd: 0.003 }],
      ["decision", { ...where, action: "approve_view", viewId: "view_1", requestId: "rq_1234567a", reason: "ok", overrideReason: "known" }],
      // RC4 E2-4b
      ["read", { ...where, viewId: "view_1", requestId: "rq_1234567b", confirmCostUsd: 0.0043 }],
    ];
    for (const [i, [name, body]] of cases.entries()) {
      const res = await POST(post({ ...body, by: "owner:x", model: "other-model", expectedDecisionVersion: 9 }), ctx("views", name));
      expect(res.status).toBe(200);
      const [url, init] = mockFetch.mock.calls[i];
      expect(url).toBe(`http://mock-backend/api/v1/rc3-bible/views/${name}`);
      expect(init.method).toBe("POST");
      expect(JSON.parse(init.body)).toEqual(body); // no actor, no model, no stray field
      expect(init.headers["X-User-Id"]).toBe("u1");
    }
  });

  it("relays a paid action's refusal with its estimate and cost", async () => {
    backendReturns({ detail: { code: "cost_changed", message: "confirm again", estimateUsd: 0.2 } }, 409);
    const res = await POST(post({ root: "series/S1" }), ctx("views", "draw"));
    expect([res.status, await res.json()]).toEqual([409, { error: "confirm again", code: "cost_changed", estimateUsd: 0.2 }]);
  });

  it("answers 502 on a backend reply that is not JSON", async () => {
    mockFetch.mockResolvedValue({ ok: true, status: 200, text: async () => "<html>" });
    expect((await GET(get("project-rooms?projectId=p1"), ctx("project-rooms"))).status).toBe(502);
  });
});
