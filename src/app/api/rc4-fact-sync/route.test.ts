import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest, NextResponse } from "next/server";

/** Slice 6: the fact-sync proxy. Signed in first; only the project, run, direction, storyboard and plan reach the backend. */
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

async function call(url: string) {
  vi.stubGlobal("fetch", backend);
  const route = await import("./route");
  const response = await route.GET(new NextRequest(url));
  return { status: response.status, data: await response.json() };
}

beforeEach(() => {
  backend.mockReset();
  backend.mockImplementation(async () => new Response(JSON.stringify({ status: "current", changed: [], used: {} }), { status: 200 }));
  gate.signedIn = true;
  vi.unstubAllGlobals();
});

describe("/api/rc4-fact-sync", () => {
  it("asks the backend for the project, run, direction, storyboard and plan only, without the session's ID", async () => {
    expect(await call("http://localhost/api/rc4-fact-sync?projectId=p1&runId=r1&directionId=d1&storyboardId=s1&planId=j1&by=u9")).toEqual({
      status: 200,
      data: { status: "current", changed: [], used: {} },
    });
    const [url, init] = backend.mock.calls[0];
    expect(String(url)).toBe("http://mock-backend/api/v1/rc4-fact-sync?project_id=p1&run_id=r1&direction_id=d1&storyboard_id=s1&plan_id=j1");
    expect(JSON.stringify((init as RequestInit).headers)).not.toContain(SESSION_ID);
    expect((init as RequestInit).headers).toMatchObject({ "X-User-Id": "u1" });
  });

  it("refuses a missing or unsafe ID, and a signed-out request, before asking the backend", async () => {
    for (const url of [
      "http://localhost/api/rc4-fact-sync?projectId=p1&runId=r1&directionId=d1",
      "http://localhost/api/rc4-fact-sync?runId=r1&directionId=d1&storyboardId=s1",
      "http://localhost/api/rc4-fact-sync?projectId=p1&runId=r%2F1&directionId=d1&storyboardId=s1",
      "http://localhost/api/rc4-fact-sync?projectId=p1&runId=r1&directionId=d1&storyboardId=s1&planId=..",
    ]) {
      expect((await call(url)).status).toBe(400);
    }
    gate.signedIn = false;
    expect((await call("http://localhost/api/rc4-fact-sync?projectId=p1&runId=r1&directionId=d1&storyboardId=s1")).status).toBe(401);
    expect(backend).not.toHaveBeenCalled();
  });

  it("passes the backend's refusal and code on, and an unreadable answer is 502", async () => {
    backend.mockImplementation(async () =>
      new Response(JSON.stringify({ detail: { code: "fact_sync_disabled", message: "off" } }), { status: 404 })
    );
    expect(await call("http://localhost/api/rc4-fact-sync?projectId=p1&runId=r1&directionId=d1&storyboardId=s1")).toEqual({
      status: 404,
      data: { error: "off", code: "fact_sync_disabled" },
    });
    backend.mockImplementation(async () => new Response("<html>", { status: 200 }));
    expect((await call("http://localhost/api/rc4-fact-sync?projectId=p1&runId=r1&directionId=d1&storyboardId=s1")).status).toBe(502);
  });
});
