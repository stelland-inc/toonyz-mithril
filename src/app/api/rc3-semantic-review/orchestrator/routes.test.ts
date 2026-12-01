import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockGetCurrentSession() }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({}) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { POST as submit } from "./submit/route";
import { GET as status } from "./status/route";

const USER = { userId: "u2", email: "x@y.z", role: "user" };
const BODY = { projectId: "p1", runId: "run1", scriptDigest: "d1" };
const post = () => submit(new NextRequest("http://localhost/s", { method: "POST", body: JSON.stringify(BODY) }));
const get = (query = "?jobId=j1") => status(new NextRequest(`http://localhost/s${query}`, { method: "GET" }));
const backendReturns = (data: unknown, statusCode = 200) =>
  mockFetch.mockResolvedValue({ ok: statusCode < 400, status: statusCode, text: async () => JSON.stringify(data) });

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
  mockGetCurrentSession.mockReset().mockResolvedValue(USER);
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

describe("RC3 semantic review proxies (#1059)", () => {
  it.each([["submit", post], ["status", get]] as const)("%s: kill-switch 404, no session 401", async (_n, call) => {
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await call()).status).toBe(401);
    vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "false");
    expect((await call()).status).toBe(404);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("submit forwards any session's request with its user", async () => {
    backendReturns({ job_id: "j1", status: "pending", created_at: "t" });
    expect(await (await post()).json()).toEqual({ jobId: "j1", status: "pending", createdAt: "t" });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain("/api/v1/rc3-semantic-review-jobs/submit");
    expect(init.headers["X-User-Id"]).toBe("u2");
    expect(JSON.parse(init.body)).toEqual({ project_id: "p1", run_id: "run1", script_digest: "d1" });
  });

  it.each([
    [404, { code: "semantic_review_disabled", message: "off" }],
    [409, { code: "script_changed", message: "changed" }],
    [402, { code: "balance_too_low", message: "low", balanceUsd: 0.01, estimateUsd: 0.1 }],
  ])("submit passes a %i refusal through with its code", async (code, detail) => {
    backendReturns({ detail }, code);
    const response = await post();
    expect(response.status).toBe(code);
    expect(await response.json()).toMatchObject({ code: detail.code, error: detail.message });
  });

  it("status needs a job id and maps the reply", async () => {
    expect((await get("")).status).toBe(400);
    backendReturns({ job_id: "j1", status: "failed", run_id: "run1", error: { code: "c", message: "m", retryable: false } });
    expect(await (await get()).json()).toMatchObject({ jobId: "j1", runId: "run1", error: { code: "c" } });
    expect(mockFetch.mock.calls[0][0].toString()).toContain("/api/v1/rc3-semantic-review-jobs/j1/status");
  });
});
