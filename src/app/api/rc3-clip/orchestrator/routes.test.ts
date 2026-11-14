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

const ADMIN = { userId: "u1", email: "a@b.c", role: "admin" };
const USER = { userId: "u2", email: "x@y.z", role: "user" };

const BODY = {
  projectId: "p1",
  runId: "run1",
  directionId: "dir1",
  storyboardId: "sb1",
  planId: "plan1",
  shotId: "SH1",
  chain: true,
};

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

describe("RC3 clip proxies: session gate", () => {
  const calls: Array<[string, () => Promise<Response>]> = [
    ["submit", () => submit(post("/s", BODY))],
    ["status", () => status(new NextRequest("http://localhost/s?jobId=j1", { method: "GET" }))],
    ["cancel", () => cancel(post("/c", { jobId: "j1" }))],
  ];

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

describe("RC3 clip proxies: admin forwards", () => {
  beforeEach(() => mockGetCurrentSession.mockResolvedValue(ADMIN));

  it("submit maps the body to snake_case and sends the internal headers", async () => {
    backendReturns({ job_id: "j1", status: "pending", created_at: "now" });

    const response = await submit(post("/s", BODY));

    expect(await response.json()).toEqual({ jobId: "j1", status: "pending", createdAt: "now" });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain("/api/v1/rc3-clip-jobs/submit");
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(init.headers).toHaveProperty("X-Internal-Secret");
    expect(JSON.parse(init.body)).toEqual({
      project_id: "p1",
      run_id: "run1",
      direction_id: "dir1",
      storyboard_id: "sb1",
      plan_id: "plan1",
      shot_id: "SH1",
      chain: true,
    });
  });

  it("submit forwards a re-voice and its reason (audio V5)", async () => {
    backendReturns({ job_id: "j1", status: "pending", created_at: "now" });
    await submit(post("/s", { ...BODY, chain: false, revoice: true, revoiceReason: "new voice" }));
    expect(JSON.parse(mockFetch.mock.calls[0][1].body)).toMatchObject({ chain: false, revoice: true, revoice_reason: "new voice" });
  });

  it("submit sends chain false for a redo", async () => {
    backendReturns({ job_id: "j1", status: "pending", created_at: "now" });

    await submit(post("/s", { ...BODY, chain: undefined }));

    expect(JSON.parse(mockFetch.mock.calls[0][1].body).chain).toBe(false);
  });

  it("submit passes the backend's refusal while a clip is generating through with its status", async () => {
    backendReturns({ detail: "This shot is already being generated" }, false, 409);

    const response = await submit(post("/s", BODY));

    expect(response.status).toBe(409);
    expect((await response.json()).error).toContain("already being generated");
  });

  it("submit passes a typed refusal's code and message, and forwards a silent-draft choice (audit P0.1)", async () => {
    backendReturns(
      { detail: { code: "AUDIO_PROVIDER_UNAVAILABLE", provider: "elevenlabs", message: "ElevenLabs rejected the API key." } },
      false,
      409
    );
    const response = await submit(post("/s", { ...BODY, audioMode: "silent_draft" }));

    expect(response.status).toBe(409);
    expect(await response.json()).toEqual({ error: "ElevenLabs rejected the API key.", code: "AUDIO_PROVIDER_UNAVAILABLE" });
    expect(JSON.parse(mockFetch.mock.calls[0][1].body).audio_mode).toBe("silent_draft");
  });

  it("status requires jobId and maps the response", async () => {
    const missing = await status(new NextRequest("http://localhost/s", { method: "GET" }));
    expect(missing.status).toBe(400);

    backendReturns({
      job_id: "j1",
      status: "generating",
      progress: 0.5,
      run_id: "run1",
      direction_id: "dir1",
      storyboard_id: "sb1",
      plan_id: "plan1",
      shot_id: "SH1",
    });
    const response = await status(new NextRequest("http://localhost/s?jobId=j1", { method: "GET" }));
    expect(await response.json()).toMatchObject({
      jobId: "j1",
      status: "generating",
      storyboardId: "sb1",
      planId: "plan1",
      shotId: "SH1",
    });
    expect(mockFetch.mock.calls[0][0]).toContain("/api/v1/rc3-clip-jobs/j1/status");
  });

  it("cancel requires jobId and forwards to the cancel endpoint", async () => {
    expect((await cancel(post("/c", {}))).status).toBe(400);

    backendReturns({ job_id: "j1", message: "Cancellation requested", previous_status: "generating" });
    const response = await cancel(post("/c", { jobId: "j1" }));
    expect(await response.json()).toMatchObject({ jobId: "j1", previousStatus: "generating" });
    expect(mockFetch.mock.calls[0][0]).toContain("/api/v1/rc3-clip-jobs/j1/cancel");
  });
});
