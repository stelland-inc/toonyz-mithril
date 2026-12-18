import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest, NextResponse } from "next/server";

/** CC-2: the crops proxy. Signed in first; both actions are decisions (the session's ID); nothing else of the body. */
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

async function post(body: unknown) {
  vi.stubGlobal("fetch", backend);
  const route = await import("./route");
  const response = await route.POST(new NextRequest("http://localhost/api/rc4-picture-pins/crops", { method: "POST", body: JSON.stringify(body) }));
  return { status: response.status, data: await response.json() };
}

const sent = () => ({ url: String(backend.mock.calls[0][0]), init: backend.mock.calls[0][1] as RequestInit });

beforeEach(() => {
  backend.mockReset();
  backend.mockImplementation(async () => new Response(JSON.stringify({ crops: null }), { status: 200 }));
  gate.signedIn = true;
  vi.unstubAllGlobals();
});

describe("/api/rc4-picture-pins/crops", () => {
  it("a cut goes to the cut route with the session's ID and only what a cut needs", async () => {
    await post({ action: "cut", projectId: "p1", recordKey: "chr_1", stateKey: "st_1", imageRef: "https://cdn/a.png", force: true, by: "x" });
    const { url, init } = sent();
    expect(url).toBe("http://mock-backend/api/v1/rc4-picture-pins/crops");
    expect(JSON.parse(String(init.body))).toEqual({
      project_id: "p1", record_key: "chr_1", state_key: "st_1", image_ref: "https://cdn/a.png", force: true,
    });
    expect(init.headers).toMatchObject({ "X-User-Id": "u1", "X-Mithril-Session-Id": SESSION_ID });
  });

  it("a decision goes to the decision route with the session's ID", async () => {
    await post({ action: "decide", projectId: "p1", recordKey: "chr_1", stateKey: "st_1", cutId: "c1", decision: "rejected" });
    const { url, init } = sent();
    expect(url).toBe("http://mock-backend/api/v1/rc4-picture-pins/crops/decision");
    expect(JSON.parse(String(init.body))).toEqual({
      project_id: "p1", record_key: "chr_1", state_key: "st_1", cut_id: "c1", decision: "rejected",
    });
    expect(init.headers).toMatchObject({ "X-Mithril-Session-Id": SESSION_ID });
  });

  it("refuses a malformed action or a signed-out user before the backend, and passes the backend's code on", async () => {
    expect((await post({ action: "cut", projectId: "p1" })).status).toBe(400);
    gate.signedIn = false;
    expect((await post({ action: "decide", projectId: "p1", recordKey: "a", stateKey: "b", cutId: "c", decision: "approved" })).status).toBe(401);
    expect(backend).not.toHaveBeenCalled();
    gate.signedIn = true;
    backend.mockImplementation(async () => new Response(JSON.stringify({ detail: { code: "cut_changed", message: "m" } }), { status: 409 }));
    expect(await post({ action: "decide", projectId: "p1", recordKey: "a", stateKey: "b", cutId: "c", decision: "approved" })).toEqual({
      status: 409, data: { error: "m", code: "cut_changed" },
    });
  });
});
