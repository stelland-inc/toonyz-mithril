import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({
  getCurrentSession: () => mockGetCurrentSession(),
}));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({}) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { POST as submit } from "./submit/route";
import { GET as status } from "./status/route";
import { POST as cancel } from "./cancel/route";
import { POST as edit } from "./edit/route";

const ADMIN = { userId: "u1", email: "a@b.c", role: "admin" };
const USER = { userId: "u2", email: "x@y.z", role: "user" };

function post(url: string, body: unknown) {
  return new NextRequest(`http://localhost${url}`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

function backendReturns(data: unknown, ok = true, statusCode = 200) {
  mockFetch.mockResolvedValue({
    ok,
    status: statusCode,
    text: async () => JSON.stringify(data),
  });
}

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
  mockGetCurrentSession.mockReset();
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

describe("RC3 script proxies: session gate", () => {
  const calls: Array<[string, () => Promise<Response>]> = [
    ["submit", () => submit(post("/s", { projectId: "p", text: "t", brief: {} }))],
    [
      "status",
      () => status(new NextRequest("http://localhost/s?jobId=j1", { method: "GET" })),
    ],
    ["cancel", () => cancel(post("/c", { jobId: "j1" }))],
    ["edit", () => edit(post("/e", { projectId: "p", runId: "r", baseDigest: "d", beatId: "B1", text: "t" }))],
  ];

  it.each(calls)("%s returns 404 when the RC3 kill-switch is off, before any session check", async (_name, call) => {
    vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "");
    mockGetCurrentSession.mockResolvedValue(ADMIN);
    expect((await call()).status).toBe(404);
    expect(mockGetCurrentSession).not.toHaveBeenCalled();
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it.each(calls)("%s returns 401 without a session", async (_name, call) => {
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await call()).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it.each(calls)("%s forwards a non-admin session to the backend (#991 D8)", async (_name, call) => {
    mockGetCurrentSession.mockResolvedValue(USER);
    backendReturns({ jobId: "j1", status: "pending" });
    expect((await call()).status).not.toBe(403);
    expect(mockFetch).toHaveBeenCalled();
  });
});

describe("RC3 script proxies: admin forwards", () => {
  beforeEach(() => mockGetCurrentSession.mockResolvedValue(ADMIN));

  it("submit maps the body to snake_case and sends the internal headers", async () => {
    backendReturns({ job_id: "j1", status: "pending", created_at: "now" });

    const response = await submit(
      post("/s", {
        projectId: "p1",
        text: "본문",
        partIndex: 2,
        brief: { purpose: "series_regular" },
        llmProvider: "anthropic",
        sourceRevision: "rev-now",
      })
    );

    expect(await response.json()).toEqual({ jobId: "j1", status: "pending", createdAt: "now" });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain("/api/v1/rc3-script-jobs/submit");
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(init.headers).toHaveProperty("X-Internal-Secret");
    expect(JSON.parse(init.body)).toEqual({
      project_id: "p1",
      text: "본문",
      part_index: 2,
      brief: { purpose: "series_regular" },
      llm_provider: "anthropic",
      source_revision: "rev-now", // audit RC3-03
      conversion_job_id: null, // H-1: the page named no conversion, so the run is never bound
    });
  });

  it("submit passes a backend error through with its status", async () => {
    backendReturns({ detail: "RC3 script supports the gemini and anthropic providers only" }, false, 400);

    const response = await submit(post("/s", { projectId: "p", text: "t", brief: {}, llmProvider: "openai" }));

    expect(response.status).toBe(400);
    expect((await response.json()).error).toContain("gemini and anthropic");
  });

  it("submit passes a 402 spend refusal through as an object with the balance and estimate (#1053 S16)", async () => {
    backendReturns(
      {
        detail: {
          code: "balance_too_low",
          message: "Balance $0.50 is below the $1.00 this step needs.",
          balanceUsd: 0.5,
          estimateUsd: 1,
          committedUsd: 0.25,
        },
      },
      false,
      402,
    );

    const response = await submit(post("/s", { projectId: "p", text: "t", brief: {} }));

    expect(response.status).toBe(402);
    expect(await response.json()).toEqual({
      error: "Balance $0.50 is below the $1.00 this step needs.",
      code: "balance_too_low",
      balanceUsd: 0.5,
      estimateUsd: 1,
      committedUsd: 0.25,
    });
  });

  it("status requires jobId and maps the response", async () => {
    const missing = await status(new NextRequest("http://localhost/s", { method: "GET" }));
    expect(missing.status).toBe(400);

    backendReturns({ job_id: "j1", status: "generating", progress: 0.5, run_id: "j1" });
    const response = await status(new NextRequest("http://localhost/s?jobId=j1", { method: "GET" }));
    const data = await response.json();
    expect(data).toMatchObject({ jobId: "j1", status: "generating", runId: "j1" });
    expect(mockFetch.mock.calls[0][0]).toContain("/api/v1/rc3-script-jobs/j1/status");
  });

  it("cancel requires jobId and forwards to the cancel endpoint", async () => {
    expect((await cancel(post("/c", {}))).status).toBe(400);

    backendReturns({ job_id: "j1", message: "Cancellation requested", previous_status: "generating" });
    const response = await cancel(post("/c", { jobId: "j1" }));
    expect(await response.json()).toEqual({
      jobId: "j1",
      message: "Cancellation requested",
      previousStatus: "generating",
    });
    expect(mockFetch.mock.calls[0][0]).toContain("/api/v1/rc3-script-jobs/j1/cancel");
  });

  it("edit takes the editor from the session even when the client sends one", async () => {
    mockGetCurrentSession.mockResolvedValue({ ...ADMIN, displayName: "PD Kim" });
    backendReturns({ script_digest: "d2", views: { story: "s" }, edits_appended: 2 });

    const response = await edit(
      post("/e", {
        projectId: "p1",
        runId: "r1",
        baseDigest: "d1",
        beatId: "B1",
        text: "new",
        speaker: "C1",
        reason: "typo",
        editor: { id: "evil", name: "Mallory" },
      })
    );

    expect(await response.json()).toEqual({ scriptDigest: "d2", views: { story: "s" }, editsAppended: 2 });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain("/api/v1/rc3-script-jobs/edit");
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(JSON.parse(init.body)).toEqual({
      project_id: "p1",
      run_id: "r1",
      base_digest: "d1",
      beat_id: "B1",
      text: "new",
      speaker: "C1",
      reason: "typo",
      editor: { id: "u1", name: "PD Kim" },
    });
  });

  it("edit requires projectId, runId and baseDigest", async () => {
    mockGetCurrentSession.mockResolvedValue(ADMIN);
    expect((await edit(post("/e", { projectId: "p", runId: "r" }))).status).toBe(400);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("edit passes the backend error code and check codes through with its status", async () => {
    mockGetCurrentSession.mockResolvedValue(ADMIN);
    backendReturns(
      { detail: { code: "check_failed", message: "Script failed its checks", errors: ["DIALOGUE_SPEAKER_COUNT"] } },
      false,
      422
    );

    const response = await edit(post("/e", { projectId: "p", runId: "r", baseDigest: "d", beatId: "B1", text: "t" }));

    expect(response.status).toBe(422);
    expect(await response.json()).toEqual({
      error: "Script failed its checks",
      code: "check_failed",
      errors: ["DIALOGUE_SPEAKER_COUNT"],
    });
  });
});
