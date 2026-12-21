import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest, NextResponse } from "next/server";

/** Stream G wave 1 (K-2): the Step 3 records proxy. Signed in first; the backend gets its own field names only. */
const { SESSION_ID } = vi.hoisted(() => ({ SESSION_ID: "0123456789abcdef".repeat(4) }));
const gate = vi.hoisted(() => ({ signedIn: true }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("../../rc3-script/orchestrator/rc3Session", () => ({
  requireRc3Session: async () =>
    gate.signedIn
      ? { session: { id: SESSION_ID, userId: "u1", email: "pd@example.test", role: "user" } }
      : { response: NextResponse.json({ error: "Authentication required" }, { status: 401 }) },
}));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({}) }));

const backend = vi.fn();

async function call(
  method: "GET" | "POST", url: string, action: string[] | undefined, body?: unknown, headers?: Record<string, string>
) {
  vi.stubGlobal("fetch", backend);
  const route = await import("./route");
  const request = new NextRequest(url, body === undefined ? { method, headers } : { method, body: JSON.stringify(body), headers });
  const handler = method === "GET" ? route.GET : route.POST;
  const response = await handler(request, { params: Promise.resolve({ action }) });
  return { status: response.status, data: await response.json() };
}

const sent = (n = 0) => ({ url: String(backend.mock.calls[n][0]), init: backend.mock.calls[n][1] as RequestInit });

beforeEach(() => {
  backend.mockReset();
  backend.mockImplementation(async () => new Response(JSON.stringify({ ok: true }), { status: 200 }));
  gate.signedIn = true;
  vi.unstubAllGlobals();
});

describe("/api/rc3-step3-records", () => {
  it("lists the project's records, as the signed-in person", async () => {
    expect(await call("GET", "http://localhost/api/rc3-step3-records?projectId=p1&by=u9", undefined)).toEqual({ status: 200, data: { ok: true } });
    const { url, init } = sent();
    expect(url).toBe("http://mock-backend/api/v1/rc3-step3-records?project_id=p1");
    expect(init.headers).toMatchObject({ "X-User-Id": "u1", "X-Internal-Secret": "test-secret", "X-User-Role": "user" });
  });

  it("reads one record by its key", async () => {
    await call("GET", "http://localhost/api/rc3-step3-records/record?projectId=p1&recordKey=chr_1", ["record"]);
    expect(sent().url).toBe("http://mock-backend/api/v1/rc3-step3-records/record?project_id=p1&record_key=chr_1");
  });

  it("passes a change on in the backend's field names, and nothing the page added", async () => {
    const ops = [{ op: "design", where: "states.st_1.outfit", text: { ko: "교복" } }];
    await call("POST", "http://localhost/api/rc3-step3-records/change", ["change"], {
      projectId: "p1", recordKey: "chr_1", requestId: "page_abcdefgh", decisions: 3, ops, reason: "why", by: "owner:u9", at: "x",
    });
    const { url, init } = sent();
    expect(url).toBe("http://mock-backend/api/v1/rc3-step3-records/change");
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({ project_id: "p1", record_key: "chr_1", request_id: "page_abcdefgh", decisions: 3, ops, reason: "why" });
  });

  it("passes an approval and an answer on in the K-2 shapes", async () => {
    await call("POST", "http://localhost/api/rc3-step3-records/approve", ["approve"], {
      projectId: "p1", recordKey: "chr_1", requestId: "page_abcdefgh", decisions: 3, version: 2, named: ["state_st_1"],
    });
    expect(JSON.parse(String(sent().init.body))).toEqual({
      project_id: "p1", record_key: "chr_1", request_id: "page_abcdefgh", decisions: 3, version: 2, named: ["state_st_1"], reason: "",
    });
    await call("POST", "http://localhost/api/rc3-step3-records/answer", ["answer"], {
      projectId: "p1", requestId: "page_abcdefgh", questionIds: ["C_A"], reply: { answer: "same", recordKey: "chr_1", states: { C_A: null }, by: "x" },
    });
    expect(JSON.parse(String(sent(1).init.body))).toEqual({
      project_id: "p1", request_id: "page_abcdefgh", question_ids: ["C_A"],
      reply: { answer: "same", record_key: "chr_1", states: { C_A: null }, ids: null, name: null },
    });
    await call("POST", "http://localhost/api/rc3-step3-records/answer", ["answer"], { projectId: "p1" });
    expect(JSON.parse(String(sent(2).init.body)).reply).toEqual({ answer: undefined, record_key: null, states: null, ids: null, name: null });
  });

  it("first records (CD-79): passes a start on with the project only, and never the session (it decides nothing)", async () => {
    const forged = { "X-Mithril-Session-Id": "f".repeat(64) };
    await call("POST", "http://localhost/api/rc3-step3-records/start", ["start"], {
      projectId: "p1", by: "owner:u9", glossary: [{ name: "x" }], requestId: "page_abcdefgh",
    }, forged);
    const { url, init } = sent();
    expect(url).toBe("http://mock-backend/api/v1/rc3-step3-records/start");
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({ project_id: "p1" });
    const headers = init.headers as Record<string, string>;
    expect(headers).toMatchObject({ "X-User-Id": "u1", "X-Internal-Secret": "test-secret" });
    expect(Object.keys(headers).map((k) => k.toLowerCase())).not.toContain("x-mithril-session-id");
    expect(JSON.stringify(headers)).not.toContain(SESSION_ID);
    expect((await call("GET", "http://localhost/api/rc3-step3-records/start?projectId=p1", ["start"])).status).toBe(404);
  });

  it("refuses an unknown action, and a read or write by the other method, before the backend", async () => {
    for (const [method, action] of [["POST", ["record"]], ["POST", ["toString"]], ["POST", undefined], ["GET", ["change"]], ["GET", ["a", "b"]]] as const) {
      expect((await call(method, "http://localhost/api/rc3-step3-records/x", action as string[] | undefined, method === "POST" ? {} : undefined)).status).toBe(404);
    }
    expect(backend).not.toHaveBeenCalled();
  });

  it("is signed in first", async () => {
    gate.signedIn = false;
    expect((await call("GET", "http://localhost/api/rc3-step3-records?projectId=p1", undefined)).status).toBe(401);
    expect((await call("POST", "http://localhost/api/rc3-step3-records/change", ["change"], {})).status).toBe(401);
    expect(backend).not.toHaveBeenCalled();
  });

  describe("SP-1: the session a decision is made in", () => {
    const FORGED = { "X-Mithril-Session-Id": "f".repeat(64), "x-internal-secret": "forged" };
    const approve = { projectId: "p1", recordKey: "chr_1", requestId: "page_abcdefgh", decisions: 3, version: 2, named: ["record"] };
    const answer = { projectId: "p1", requestId: "page_abcdefgh", questionIds: ["C_A"], reply: { answer: "new" } };

    it("approve and answer carry the session's own ID beside the internal secret, never the browser's copy", async () => {
      await call("POST", "http://localhost/api/rc3-step3-records/approve", ["approve"], approve, FORGED);
      await call("POST", "http://localhost/api/rc3-step3-records/answer", ["answer"], answer, FORGED);
      for (const n of [0, 1]) {
        const { init } = sent(n);
        expect(init.headers).toMatchObject({ "X-Mithril-Session-Id": SESSION_ID, "X-Internal-Secret": "test-secret", "X-User-Id": "u1" });
        expect(JSON.stringify(init.headers)).not.toContain("f".repeat(64));
        expect(JSON.stringify(init.headers)).not.toContain("forged");
        expect(String(init.body)).not.toContain(SESSION_ID);
      }
    });

    it("reads and changes never carry it", async () => {
      await call("GET", "http://localhost/api/rc3-step3-records?projectId=p1", undefined, undefined, FORGED);
      await call("GET", "http://localhost/api/rc3-step3-records/record?projectId=p1&recordKey=chr_1", ["record"], undefined, FORGED);
      await call("POST", "http://localhost/api/rc3-step3-records/change", ["change"], { projectId: "p1" }, FORGED);
      for (const n of [0, 1, 2]) {
        const headers = sent(n).init.headers as Record<string, string>;
        expect(Object.keys(headers).map((k) => k.toLowerCase())).not.toContain("x-mithril-session-id");
        expect(JSON.stringify(headers)).not.toContain(SESSION_ID);
        expect(headers["X-Internal-Secret"]).toBe("test-secret");
      }
    });

    it("a page's answer to the proxy never contains it", async () => {
      backend.mockResolvedValueOnce(new Response(JSON.stringify({ outcome: "written", answer: { version: 2 } }), { status: 200 }));
      const answered = await call("POST", "http://localhost/api/rc3-step3-records/approve", ["approve"], approve);
      expect(answered).toEqual({ status: 200, data: { outcome: "written", answer: { version: 2 } } });
      expect(JSON.stringify(answered)).not.toContain(SESSION_ID);
    });

    it("is not sent without an internal secret", async () => {
      vi.stubEnv("INTERNAL_SERVICE_SECRET", "");
      vi.resetModules();
      try {
        await call("POST", "http://localhost/api/rc3-step3-records/approve", ["approve"], approve);
        const headers = sent().init.headers as Record<string, string>;
        expect(headers["X-Internal-Secret"]).toBe("");
        expect(Object.keys(headers)).not.toContain("X-Mithril-Session-Id");
      } finally {
        vi.unstubAllEnvs();
        vi.resetModules();
      }
    });
  });

  it("relays a refusal's code and status for the page to word", async () => {
    backend.mockResolvedValueOnce(new Response(JSON.stringify({ detail: { code: "not_available_yet", message: "Approving a record is not available yet" } }), { status: 409 }));
    expect(await call("POST", "http://localhost/api/rc3-step3-records/approve", ["approve"], {})).toEqual({
      status: 409, data: { error: "Approving a record is not available yet", code: "not_available_yet" },
    });
    backend.mockResolvedValueOnce(new Response(JSON.stringify({ detail: "plain" }), { status: 422 }));
    expect(await call("POST", "http://localhost/api/rc3-step3-records/change", ["change"], {})).toEqual({ status: 422, data: { error: "plain", code: undefined } });
    backend.mockResolvedValueOnce(new Response("not json", { status: 200 }));
    expect((await call("GET", "http://localhost/api/rc3-step3-records?projectId=p1", undefined)).status).toBe(502);
    backend.mockRejectedValueOnce(new Error("down"));
    expect((await call("GET", "http://localhost/api/rc3-step3-records?projectId=p1", undefined)).status).toBe(500);
    backend.mockRejectedValueOnce(new Error("down"));
    expect((await call("POST", "http://localhost/api/rc3-step3-records/change", ["change"], {})).status).toBe(500);
  });
});
