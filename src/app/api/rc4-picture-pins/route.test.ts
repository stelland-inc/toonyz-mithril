import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest, NextResponse } from "next/server";

/** CC-1: the picture pins proxy. Signed in first; POST is a decision (the session's ID); nothing of the browser's body. */
const { SESSION_ID } = vi.hoisted(() => ({ SESSION_ID: "0123456789abcdef".repeat(4) }));
const gate = vi.hoisted(() => ({ signedIn: true }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("../rc3-script/orchestrator/rc3Session", () => ({
  requireRc3Session: async () =>
    gate.signedIn
      ? { session: { id: SESSION_ID, userId: "u1", email: "pd@example.test", role: "user" } }
      : { response: NextResponse.json({ error: "Authentication required" }, { status: 401 }) },
}));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({}) }));

const backend = vi.fn();

async function call(method: "GET" | "POST", url: string, body?: unknown) {
  vi.stubGlobal("fetch", backend);
  const route = await import("./route");
  const request = new NextRequest(url, body === undefined ? { method } : { method, body: JSON.stringify(body) });
  const response = await (method === "GET" ? route.GET : route.POST)(request);
  return { status: response.status, data: await response.json() };
}

const sent = () => ({ url: String(backend.mock.calls[0][0]), init: backend.mock.calls[0][1] as RequestInit });

beforeEach(() => {
  backend.mockReset();
  backend.mockImplementation(async () => new Response(JSON.stringify({ ok: true }), { status: 200 }));
  gate.signedIn = true;
  vi.unstubAllGlobals();
});

describe("/api/rc4-picture-pins", () => {
  it("lists the project's pins without the session's ID", async () => {
    expect(await call("GET", "http://localhost/api/rc4-picture-pins?projectId=p1&by=u9")).toEqual({ status: 200, data: { ok: true } });
    const { url, init } = sent();
    expect(url).toBe("http://mock-backend/api/v1/rc4-picture-pins?project_id=p1");
    expect(JSON.stringify(init.headers)).not.toContain(SESSION_ID);
  });

  it("a pin carries the session's ID and only the project, the record, the state and what the owner saw", async () => {
    await call("POST", "http://localhost/api/rc4-picture-pins", {
      projectId: "p1", recordKey: "chr_1", stateKey: "st_1", imageRef: "https://cdn/a.png", version: 2, by: "owner:u9", sha256: "x",
    });
    const { url, init } = sent();
    expect(url).toBe("http://mock-backend/api/v1/rc4-picture-pins");
    expect(JSON.parse(String(init.body))).toEqual({
      project_id: "p1", record_key: "chr_1", state_key: "st_1", image_ref: "https://cdn/a.png", version: 2,
    });
    expect(init.headers).toMatchObject({ "X-User-Id": "u1", "X-Mithril-Session-Id": SESSION_ID });
  });

  it("refuses without a project or when signed out, and passes the backend's refusal code on", async () => {
    expect((await call("GET", "http://localhost/api/rc4-picture-pins")).status).toBe(400);
    expect((await call("POST", "http://localhost/api/rc4-picture-pins", { projectId: "p1" })).status).toBe(400);
    gate.signedIn = false;
    expect((await call("GET", "http://localhost/api/rc4-picture-pins?projectId=p1")).status).toBe(401);
    gate.signedIn = true;
    backend.mockImplementation(async () => new Response(JSON.stringify({ detail: { code: "not_an_approver", message: "m" } }), { status: 403 }));
    expect(await call("POST", "http://localhost/api/rc4-picture-pins", {
      projectId: "p1", recordKey: "chr_1", stateKey: "s", imageRef: "https://cdn/a.png", version: 1,
    })).toEqual({
      status: 403, data: { error: "m", code: "not_an_approver" },
    });
  });
});
