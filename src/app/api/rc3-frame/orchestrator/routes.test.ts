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
import { POST as restore } from "./restore/route";
import { POST as readiness } from "./readiness/route";
import { POST as start } from "./start/route";
import { POST as acceptFacts } from "./accept-facts/route";

const ADMIN = { userId: "u1", email: "a@b.c", role: "admin" };
const USER = { userId: "u2", email: "x@y.z", role: "user" };

const RESTORE_BODY = { ...{ projectId: "p1", runId: "run1", directionId: "dir1", storyboardId: "sb1", shotId: "SH1" }, imageKey: "old", baseImageKey: "cur" };

const BOARD = { projectId: "p1", runId: "run1", directionId: "dir1", storyboardId: "sb1" };
const BODY = { projectId: "p1", runId: "run1", directionId: "dir1", storyboardId: "sb1", shotId: "SH1" };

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

describe("RC3 frame proxies: session gate", () => {
  const calls: Array<[string, () => Promise<Response>]> = [
    ["submit", () => submit(post("/s", BODY))],
    ["status", () => status(new NextRequest("http://localhost/s?jobId=j1", { method: "GET" }))],
    ["cancel", () => cancel(post("/c", { jobId: "j1" }))],
    ["restore", () => restore(post("/r", RESTORE_BODY))],
    ["readiness", () => readiness(post("/r", BOARD))],
    ["start", () => start(post("/s", { ...BOARD, storyboardDigest: "sd", shotIds: ["SH1"] }))],
    ["accept-facts", () => acceptFacts(post("/a", { ...BODY, imageKey: "k1", reason: "fine" }))],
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

describe("RC3 frame proxies: admin forwards", () => {
  beforeEach(() => mockGetCurrentSession.mockResolvedValue(ADMIN));

  it("submit maps the body to snake_case and sends the internal headers", async () => {
    backendReturns({ job_id: "j1", status: "pending", created_at: "now" });

    const response = await submit(post("/s", BODY));

    expect(await response.json()).toEqual({ jobId: "j1", status: "pending", createdAt: "now" });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain("/api/v1/rc3-frame-jobs/submit");
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(init.headers).toHaveProperty("X-Internal-Secret");
    expect(JSON.parse(init.body)).toEqual({
      project_id: "p1",
      run_id: "run1",
      direction_id: "dir1",
      storyboard_id: "sb1",
      shot_id: "SH1",
      redraw_following: false,
    });
  });

  it("submit asks for the later shots of the scene too when told to (rc3-redraws-run-out-of-order)", async () => {
    backendReturns({ job_id: "j1", status: "pending", created_at: "now" });
    await submit(post("/s", { ...BODY, redrawFollowing: true }));
    expect(JSON.parse(mockFetch.mock.calls[0][1].body)).toMatchObject({ shot_id: "SH1", redraw_following: true });
  });

  it("submit passes the backend's refusal while a frame is drawing through with its status", async () => {
    backendReturns({ detail: "This shot is already being drawn" }, false, 409);

    const response = await submit(post("/s", BODY));

    expect(response.status).toBe(409);
    expect((await response.json()).error).toContain("already being drawn");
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
      shot_id: "SH1",
    });
    const response = await status(new NextRequest("http://localhost/s?jobId=j1", { method: "GET" }));
    expect(await response.json()).toMatchObject({
      jobId: "j1",
      status: "generating",
      storyboardId: "sb1",
      shotId: "SH1",
    });
    expect(mockFetch.mock.calls[0][0]).toContain("/api/v1/rc3-frame-jobs/j1/status");
  });

  it("cancel requires jobId and forwards to the cancel endpoint", async () => {
    expect((await cancel(post("/c", {}))).status).toBe(400);

    backendReturns({ job_id: "j1", message: "Cancellation requested", previous_status: "generating" });
    const response = await cancel(post("/c", { jobId: "j1" }));
    expect(await response.json()).toMatchObject({ jobId: "j1", previousStatus: "generating" });
    expect(mockFetch.mock.calls[0][0]).toContain("/api/v1/rc3-frame-jobs/j1/cancel");
  });
});

describe("RC3 keyframe start proxies", () => {
  const SENT = { project_id: "p1", run_id: "run1", direction_id: "dir1", storyboard_id: "sb1" };
  beforeEach(() => mockGetCurrentSession.mockResolvedValue(USER));

  it("readiness asks for the storyboard and passes the answer through", async () => {
    const found = { storyboardDigest: "sd", shots: [], counts: { ready: 0 }, estimateUsd: 0 };
    backendReturns(found);
    const response = await readiness(post("/r", BOARD));
    expect(await response.json()).toEqual(found);
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain("/api/v1/rc3-frame-jobs/readiness");
    expect(init.headers["X-User-Id"]).toBe("u2");
    expect(JSON.parse(init.body)).toEqual(SENT);
  });

  it("start sends the confirmed shots and the text they were confirmed on", async () => {
    backendReturns({ queued: ["SH1"], waiting: [], skipped: [], failed: [] });
    const response = await start(post("/s", { ...BOARD, storyboardDigest: "sd", shotIds: ["SH1"] }));
    expect(await response.json()).toEqual({ queued: ["SH1"], waiting: [], skipped: [], failed: [] });
    expect(mockFetch.mock.calls[0][0]).toContain("/api/v1/rc3-frame-jobs/start");
    expect(JSON.parse(mockFetch.mock.calls[0][1].body)).toEqual({ ...SENT, storyboard_digest: "sd", shot_ids: ["SH1"] });
  });

  it("start passes a changed readiness through with its status and the new readiness", async () => {
    const now = { storyboardDigest: "sd2", shots: [], counts: { ready: 0 } };
    backendReturns({ detail: { code: "readiness_changed", message: "changed", readiness: now } }, false, 409);
    const response = await start(post("/s", { ...BOARD, storyboardDigest: "sd", shotIds: ["SH1"] }));
    expect(response.status).toBe(409);
    expect(await response.json()).toEqual({ error: "changed", code: "readiness_changed", readiness: now });
  });
});

describe("RC3 frame restore proxy (#1019)", () => {
  beforeEach(() => mockGetCurrentSession.mockResolvedValue(ADMIN));

  it("maps the body to snake_case and returns the restored key", async () => {
    backendReturns({ image_key: "old" });

    const response = await restore(post("/r", RESTORE_BODY));

    expect(await response.json()).toEqual({ imageKey: "old" });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain("/api/v1/rc3-frame-jobs/restore");
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(JSON.parse(init.body)).toEqual({
      project_id: "p1",
      run_id: "run1",
      direction_id: "dir1",
      storyboard_id: "sb1",
      shot_id: "SH1",
      image_key: "old",
      base_image_key: "cur",
    });
  });

  it.each(["projectId", "runId", "directionId", "storyboardId", "shotId", "imageKey", "baseImageKey"])(
    "400 without %s",
    async (field) => {
      const response = await restore(post("/r", { ...RESTORE_BODY, [field]: "" }));
      expect(response.status).toBe(400);
      expect(mockFetch).not.toHaveBeenCalled();
    }
  );

  it("keeps the backend's code and status on a refusal", async () => {
    backendReturns({ detail: { code: "frame_busy", message: "This shot is being drawn" } }, false, 409);

    const response = await restore(post("/r", RESTORE_BODY));

    expect(response.status).toBe(409);
    expect(await response.json()).toEqual({ error: "This shot is being drawn", code: "frame_busy" });
  });

  it("passes a plain-string detail through without a code", async () => {
    backendReturns({ detail: "nope" }, false, 404);
    const response = await restore(post("/r", RESTORE_BODY));
    expect(response.status).toBe(404);
    expect(await response.json()).toEqual({ error: "nope" });
  });

  it("502 when the backend returns non-JSON", async () => {
    mockFetch.mockResolvedValue({ ok: true, status: 200, text: async () => "<html>" });
    expect((await restore(post("/r", RESTORE_BODY))).status).toBe(502);
  });
});


describe("RC3 frame proxies: accept a picture against its fact check (Slice 5)", () => {
  it("needs every id, the picture and a reason", async () => {
    mockGetCurrentSession.mockResolvedValue(USER);
    for (const body of [{ ...BODY, reason: "x" }, { ...BODY, imageKey: "k1", reason: "  " }]) {
      const res = await acceptFacts(post("/a", body));
      expect(res.status).toBe(400);
    }
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("forwards the body in the backend's words with the user, and returns the acceptance", async () => {
    mockGetCurrentSession.mockResolvedValue(USER);
    backendReturns({ ownerAccepted: { imageKey: "k1", reason: "fine" } });
    const res = await acceptFacts(post("/a", { ...BODY, imageKey: "k1", reason: " fine " }));
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ ownerAccepted: { imageKey: "k1", reason: "fine" } });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toMatch(/\/api\/v1\/rc3-frame-jobs\/accept-facts$/);
    expect(JSON.parse(init.body)).toEqual({
      project_id: "p1", run_id: "run1", direction_id: "dir1", storyboard_id: "sb1", shot_id: "SH1", image_key: "k1",
      reason: "fine",
    });
    expect(init.headers["X-User-Id"]).toBe("u2");
  });

  it("passes a refusal on with its code", async () => {
    mockGetCurrentSession.mockResolvedValue(USER);
    backendReturns({ detail: { code: "picture_changed", message: "This is no longer the shot's current picture" } }, false, 409);
    const res = await acceptFacts(post("/a", { ...BODY, imageKey: "k1", reason: "fine" }));
    expect(res.status).toBe(409);
    expect(await res.json()).toEqual({ error: "This is no longer the shot's current picture", code: "picture_changed" });
  });
});
