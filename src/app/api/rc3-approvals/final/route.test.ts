import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockGetCurrentSession() }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({ "X-Correlation-Id": "c1" }) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { POST as approve } from "./route";
import { POST as withdraw } from "./withdraw/route";

const post = (body: unknown, path: string) =>
  new NextRequest(`http://localhost/api/rc3-approvals/${path}`, { method: "POST", body: JSON.stringify(body) });

function backendReturns(data: unknown, status = 200) {
  mockFetch.mockResolvedValue({ ok: status < 400, status, text: async () => JSON.stringify(data) });
}

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
  mockGetCurrentSession.mockReset();
  mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c", role: "admin" });
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

describe("#1105 final approval proxies", () => {
  it("are closed without a session", async () => {
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await approve(post({}, "final"))).status).toBe(401);
    expect((await withdraw(post({}, "final/withdraw"))).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("approve forwards the body snake_cased with the session's identity and answers {record}", async () => {
    backendReturns({ record: { kind: "approve", partIndex: 0 }, extra: "dropped" });
    const res = await approve(
      post({ projectId: "p1", cutJobId: "j1", approverName: "Kim", reason: "ok", extra: "x" }, "final")
    );
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ record: { kind: "approve", partIndex: 0 } });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toMatch(/\/api\/v1\/rc3-approvals\/final$/);
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(init.headers["X-User-Role"]).toBe("admin");
    expect(JSON.parse(init.body)).toEqual({
      project_id: "p1",
      cut_job_id: "j1",
      approver_name: "Kim",
      reason: "ok",
    });
  });

  it("approve passes an inputs_changed refusal through with its changes", async () => {
    const changes = [{ kind: "shot", id: "SH2" }];
    backendReturns(
      { detail: { code: "inputs_changed", message: "What this cut was made from changed", errors: ["shot:SH2"], changes } },
      409
    );
    const res = await approve(post({ projectId: "p1", cutJobId: "j1" }, "final"));
    expect(res.status).toBe(409);
    const body = await res.json();
    expect(body.code).toBe("inputs_changed");
    expect(body.changes).toEqual(changes);
    expect(body.errors).toEqual(["shot:SH2"]);
  });

  it("withdraw forwards project and part and answers {record}", async () => {
    backendReturns({ record: { kind: "withdraw", partIndex: 1 } });
    const res = await withdraw(post({ projectId: "p1", partIndex: 1, extra: "x" }, "final/withdraw"));
    expect(await res.json()).toEqual({ record: { kind: "withdraw", partIndex: 1 } });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toMatch(/\/api\/v1\/rc3-approvals\/final\/withdraw$/);
    expect(JSON.parse(init.body)).toEqual({ project_id: "p1", part_index: 1 });
  });
});
