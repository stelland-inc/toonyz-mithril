import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockGetCurrentSession() }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({ "X-Correlation-Id": "c1" }) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { GET, POST } from "./route";

const ctx = (...action: string[]) => ({ params: Promise.resolve({ action }) });
const get = (path: string) => new NextRequest(`http://localhost/api/rc4-room-records${path}`);
const post = (body: unknown) =>
  new NextRequest("http://localhost/api/rc4-room-records/x", { method: "POST", body: JSON.stringify(body) });

function backendReturns(data: unknown, status = 200) {
  mockFetch.mockResolvedValue({ ok: status < 400, status, text: async () => JSON.stringify(data) });
}

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
  mockGetCurrentSession.mockReset();
  mockGetCurrentSession.mockResolvedValue({ id: SESSION_ID, userId: "u1", email: "a@b.c", role: "user" });
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

const SESSION_ID = "0123456789abcdef".repeat(4);
const WRITE = { projectId: "p1", roomKey: "room_a", requestId: "rq_12345678", decisions: 3 };
const STRAY = { by: "owner:someone-else", ops: [{ op: "accept", object: "obj_x", field: "name" }], quote: "x", evil: true };

describe("S3-302 room page proxy", () => {
  it("is closed without RC3 and without a session", async () => {
    vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "false");
    expect((await GET(get("?project_id=p1"), ctx())).status).toBe(404);
    vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await GET(get("?project_id=p1"), ctx())).status).toBe(401);
    expect((await GET(get("/record?project_id=p1&room_key=room_a"), ctx("record"))).status).toBe(401);
    expect((await POST(post(WRITE), ctx("accept-wall"))).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("relays the list and one record with the session's identity and only the known parameters", async () => {
    backendReturns({ records: [], rooms: [] });
    expect((await GET(get("?project_id=p1&extra=1&room_key=room_a"), ctx())).status).toBe(200);
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toBe("http://mock-backend/api/v1/rc4-room-records?project_id=p1");
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(init.headers["X-Internal-Secret"]).toBe("test-secret");
    expect(init.headers["X-Correlation-Id"]).toBe("c1");
    expect((await GET(get("/record?project_id=p1&room_key=room_a&by=x"), ctx("record"))).status).toBe(200);
    expect(mockFetch.mock.calls[1][0]).toBe("http://mock-backend/api/v1/rc4-room-records/record?project_id=p1&room_key=room_a");
    expect((await GET(get("/pack-sources?project_id=p1&room_key=x"), ctx("pack-sources"))).status).toBe(200);
    expect(mockFetch.mock.calls[2][0]).toBe("http://mock-backend/api/v1/rc4-room-records/pack-sources?project_id=p1");
  });

  it("refuses malformed ids before calling the backend", async () => {
    for (const [path, action] of [
      ["?project_id=a%2Fb", []],
      ["?project_id=", []],
      ["/record?project_id=p1", ["record"]],
      ["/record?project_id=p1&room_key=..%2Fx", ["record"]],
    ] as const) {
      expect((await GET(get(path), ctx(...action))).status).toBe(400);
    }
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("exposes exactly its calls and nothing else", async () => {
    for (const [method, action] of [
      ["GET", ["other"]], ["GET", ["record", "x"]], ["GET", ["approve"]], ["POST", []], ["POST", ["record"]],
      ["POST", ["other"]], ["POST", ["approve", "x"]], ["POST", ["constructor"]], ["POST", ["toString"]],
    ] as const) {
      const res = method === "GET" ? await GET(get("?project_id=p1"), ctx(...action)) : await POST(post(WRITE), ctx(...action));
      expect(res.status).toBe(404);
    }
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("forwards each write with only its own fields; an actor, operations and stray fields are dropped", async () => {
    backendReturns({ ok: true });
    const cases: Array<[string, Record<string, unknown>]> = [
      ["import", { projectId: "p1", envId: "env_x", roomId: "room_x", requestId: "rq_12345678" }],
      ["accept-wall", { ...WRITE, wall: "N" }],
      ["answer-count", { ...WRITE, questionId: "q_count_ac", keep: ["obj_ac"] }],
      ["pack", { ...WRITE, action: "accept", kind: "views", entryId: "master" }],
      ["pack-import", { ...WRITE, placeKey: "BG:L_X", worldRoomId: "studio", linked: { corridor: "room_hall" } }],
      ["pack-set", { ...WRITE, kind: "zones", value: { zoneId: "z1" } }],
      // world builder review H2: the entries written in the same change go through too
      ["pack-set", { ...WRITE, kind: "designs", value: { designId: "d1" }, also: [{ kind: "objects", value: { objectId: "o1" } }] }],
      ["new-space", { projectId: "p1", name: "the corridor", requestId: "rq_12345678" }],
      ["pack-start", { ...WRITE, joinRoomKey: "room_a" }],
      ["approve", { ...WRITE, version: 1, reason: "checked" }],
      ["discard", { ...WRITE, version: 1, reason: "wrong room" }],
    ];
    for (const [i, [name, body]] of cases.entries()) {
      const res = await POST(post({ ...body, ...STRAY }), ctx(name));
      expect(res.status).toBe(200);
      const [url, init] = mockFetch.mock.calls[i];
      expect(url).toBe(`http://mock-backend/api/v1/rc4-room-records/${name}`);
      expect(init.method).toBe("POST");
      expect(JSON.parse(init.body)).toEqual(body);
      expect(init.headers["X-User-Id"]).toBe("u1");
    }
  });

  describe("SP-1: the session a decision is made in", () => {
    const FORGED = { "X-Mithril-Session-Id": "f".repeat(64), "x-internal-secret": "forged" };
    const decide = (name: string, headers?: Record<string, string>) =>
      POST(new NextRequest(`http://localhost/api/rc4-room-records/${name}`, {
        method: "POST", body: JSON.stringify({ ...WRITE, version: 1, reason: "checked" }), headers,
      }), ctx(name));

    it("approve and discard carry the session's own ID beside the internal secret, never the browser's copy", async () => {
      backendReturns({ ok: true });
      for (const name of ["approve", "discard"]) expect((await decide(name, FORGED)).status).toBe(200);
      for (const n of [0, 1]) {
        const init = mockFetch.mock.calls[n][1];
        expect(init.headers).toMatchObject({ "X-Mithril-Session-Id": SESSION_ID, "X-Internal-Secret": "test-secret", "X-User-Id": "u1" });
        expect(JSON.stringify(init.headers)).not.toContain("f".repeat(64));
        expect(JSON.stringify(init.headers)).not.toContain("forged");
        expect(String(init.body)).not.toContain(SESSION_ID);
      }
    });

    it("reads and the other writes never carry it", async () => {
      backendReturns({ ok: true });
      const forged = (path: string) => new NextRequest(`http://localhost/api/rc4-room-records${path}`, { headers: FORGED });
      await GET(forged("?project_id=p1"), ctx());
      await GET(forged("/record?project_id=p1&room_key=room_a"), ctx("record"));
      for (const [name, body] of [["import", { projectId: "p1", envId: "env_x", roomId: "room_x", requestId: "rq_12345678" }],
        ["accept-wall", { ...WRITE, wall: "N" }], ["answer-count", { ...WRITE, questionId: "q_count_ac", keep: [] }]] as const) {
        await POST(new NextRequest(`http://localhost/api/rc4-room-records/${name}`, {
          method: "POST", body: JSON.stringify(body), headers: FORGED,
        }), ctx(name));
      }
      expect(mockFetch).toHaveBeenCalledTimes(5);
      for (const [, init] of mockFetch.mock.calls) {
        expect(Object.keys(init.headers).map((k) => k.toLowerCase())).not.toContain("x-mithril-session-id");
        expect(JSON.stringify(init.headers)).not.toContain(SESSION_ID);
        expect(init.headers["X-Internal-Secret"]).toBe("test-secret");
      }
    });

    it("a page's answer to the proxy never contains it", async () => {
      backendReturns({ outcome: "written", pending: null });
      const res = await decide("approve");
      expect(res.status).toBe(200);
      expect(JSON.stringify(await res.json())).not.toContain(SESSION_ID);
    });

    it("is not sent without an internal secret", async () => {
      vi.stubEnv("INTERNAL_SERVICE_SECRET", "");
      vi.resetModules();
      try {
        const route = await import("./route");
        backendReturns({ ok: true });
        await route.POST(new NextRequest("http://localhost/api/rc4-room-records/approve", {
          method: "POST", body: JSON.stringify({ ...WRITE, version: 1, reason: "checked" }),
        }), ctx("approve"));
        const headers = mockFetch.mock.calls[0][1].headers as Record<string, string>;
        expect(headers["X-Internal-Secret"]).toBe("");
        expect(Object.keys(headers)).not.toContain("X-Mithril-Session-Id");
      } finally {
        vi.unstubAllEnvs();
        vi.resetModules();
      }
    });
  });

  it("refuses a body that is not a JSON object", async () => {
    const bad = new NextRequest("http://localhost/api/rc4-room-records/approve", { method: "POST", body: "[1,2]" });
    expect((await POST(bad, ctx("approve"))).status).toBe(400);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("relays the backend's refusal code and message", async () => {
    backendReturns({ detail: { code: "STALE", message: "read again" } }, 409);
    const res = await POST(post(WRITE), ctx("accept-wall"));
    expect([res.status, await res.json()]).toEqual([409, { error: "read again", code: "STALE" }]);
    backendReturns({ detail: { code: "room_records_off", message: "off" } }, 404);
    const off = await GET(get("?project_id=p1"), ctx());
    expect([off.status, await off.json()]).toEqual([404, { error: "off", code: "room_records_off" }]);
  });

  it("answers 502 on a backend reply that is not JSON", async () => {
    mockFetch.mockResolvedValue({ ok: true, status: 200, text: async () => "<html>" });
    expect((await GET(get("?project_id=p1"), ctx())).status).toBe(502);
  });
});
