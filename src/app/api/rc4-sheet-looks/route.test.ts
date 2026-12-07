import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest, NextResponse } from "next/server";

/** C-12 (S3-202): the sheet looks proxy. Signed in first; the backend gets the project and the run only. */
const gate = vi.hoisted(() => ({ signedIn: true }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("../rc3-script/orchestrator/rc3Session", () => ({
  requireRc3Session: async () =>
    gate.signedIn
      ? { session: { id: "s1", userId: "u1", email: "pd@example.test", role: "user" } }
      : { response: NextResponse.json({ error: "Authentication required" }, { status: 401 }) },
}));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({}) }));

const backend = vi.fn();

async function call(url: string, headers?: Record<string, string>) {
  vi.stubGlobal("fetch", backend);
  const route = await import("./route");
  const response = await route.GET(new NextRequest(url, { method: "GET", headers }));
  return { status: response.status, data: await response.json() };
}

beforeEach(() => {
  backend.mockReset();
  backend.mockImplementation(async () => new Response(JSON.stringify({ schema: "rc4.sheet_from_record.v1" }), { status: 200 }));
  gate.signedIn = true;
  vi.unstubAllGlobals();
});

describe("/api/rc4-sheet-looks", () => {
  it("reads one run's looks as the signed-in person, passing the project and the run only", async () => {
    const out = await call("http://localhost/api/rc4-sheet-looks?projectId=p1&runId=r1&by=u9", { "X-User-Id": "u9" });
    expect(out).toEqual({ status: 200, data: { schema: "rc4.sheet_from_record.v1" } });
    const [url, init] = backend.mock.calls[0];
    expect(String(url)).toMatch(/^https?:\/\/[^/]+\/api\/v1\/rc4-sheet-looks\?project_id=p1&run_id=r1$/);
    expect(init.method ?? "GET").toBe("GET");
    expect(init.headers).toMatchObject({ "X-User-Id": "u1", "X-User-Email": "pd@example.test", "X-User-Role": "user" });
    expect(init.body).toBeUndefined();
  });

  it("asks nothing of the backend for a person who is not signed in", async () => {
    gate.signedIn = false;
    expect((await call("http://localhost/api/rc4-sheet-looks?projectId=p1&runId=r1")).status).toBe(401);
    expect(backend).not.toHaveBeenCalled();
  });

  it("passes the backend's refusal on with its code", async () => {
    backend.mockImplementation(
      async () => new Response(JSON.stringify({ detail: { code: "sheet_from_record_disabled", message: "off" } }), { status: 404 })
    );
    expect(await call("http://localhost/api/rc4-sheet-looks?projectId=p1&runId=r1")).toEqual({
      status: 404,
      data: { error: "off", code: "sheet_from_record_disabled" },
    });
  });

  it("an answer that is not JSON is a bad gateway, and a failure is a server error", async () => {
    backend.mockImplementation(async () => new Response("<html>", { status: 200 }));
    expect((await call("http://localhost/api/rc4-sheet-looks?projectId=p1&runId=r1")).status).toBe(502);
    backend.mockImplementation(async () => {
      throw new Error("down");
    });
    expect((await call("http://localhost/api/rc4-sheet-looks?projectId=p1&runId=r1")).status).toBe(500);
  });
});
