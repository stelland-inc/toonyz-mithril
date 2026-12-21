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

describe("RC3 storyboard proxies: session gate", () => {
  const calls: Array<[string, () => Promise<Response>]> = [
    ["submit", () => submit(post("/s", { projectId: "p", runId: "r", directionId: "d" }))],
    ["status", () => status(new NextRequest("http://localhost/s?jobId=j1", { method: "GET" }))],
    ["cancel", () => cancel(post("/c", { jobId: "j1" }))],
    ["edit", () => edit(post("/e", { projectId: "p", runId: "r", directionId: "d", storyboardId: "s", baseDigest: "x" }))],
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

describe("RC3 storyboard proxies: admin forwards", () => {
  beforeEach(() => mockGetCurrentSession.mockResolvedValue(ADMIN));

  it("submit maps the body to snake_case and sends the internal headers", async () => {
    backendReturns({ job_id: "j1", status: "pending", created_at: "now" });

    const response = await submit(post("/s", { projectId: "p1", runId: "run1", directionId: "dir1" }));

    expect(await response.json()).toEqual({ jobId: "j1", status: "pending", createdAt: "now" });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain("/api/v1/rc3-storyboard-jobs/submit");
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(init.headers).toHaveProperty("X-Internal-Secret");
    expect(JSON.parse(init.body)).toEqual({ project_id: "p1", run_id: "run1", direction_id: "dir1" });
  });

  it("submit passes the project's style on, and leaves an empty one out (G7)", async () => {
    for (const [projectStyle, sent] of [[" ink wash ", { project_style: "ink wash" }], [" ", {}], [7, {}]] as const) {
      mockFetch.mockClear();
      backendReturns({ job_id: "j1", status: "pending", created_at: "now" });
      await submit(post("/s", { projectId: "p1", runId: "run1", directionId: "dir1", projectStyle }));
      expect(JSON.parse(mockFetch.mock.calls[0][1].body)).toEqual({ project_id: "p1", run_id: "run1", direction_id: "dir1", ...sent });
    }
  });

  it("submit passes the backend's unapproved-direction refusal through with its status", async () => {
    backendReturns({ detail: "The direction is not approved (or changed since)" }, false, 409);

    const response = await submit(post("/s", { projectId: "p", runId: "r", directionId: "d" }));

    expect(response.status).toBe(409);
    expect((await response.json()).error).toContain("not approved");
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
      storyboard_id: "j1",
    });
    const response = await status(new NextRequest("http://localhost/s?jobId=j1", { method: "GET" }));
    expect(await response.json()).toMatchObject({
      jobId: "j1",
      status: "generating",
      runId: "run1",
      directionId: "dir1",
      storyboardId: "j1",
    });
    expect(mockFetch.mock.calls[0][0]).toContain("/api/v1/rc3-storyboard-jobs/j1/status");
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
    expect(mockFetch.mock.calls[0][0]).toContain("/api/v1/rc3-storyboard-jobs/j1/cancel");
  });

  it("edit takes the editor from the session even when the client sends one", async () => {
    mockGetCurrentSession.mockResolvedValue({ ...ADMIN, displayName: "PD Kim" });
    backendReturns({ storyboard_digest: "s2", edits_appended: 1 });

    const response = await edit(
      post("/e", {
        projectId: "p1",
        runId: "r1",
        directionId: "dir1",
        storyboardId: "sb1",
        baseDigest: "s1",
        shotId: "SH1",
        fields: { start_state: "new" },
        reason: "typo",
        editor: { id: "evil", name: "Mallory" },
      })
    );

    expect(await response.json()).toEqual({ storyboardDigest: "s2", editsAppended: 1 });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain("/api/v1/rc3-storyboard-jobs/edit");
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(JSON.parse(init.body)).toEqual({
      project_id: "p1",
      run_id: "r1",
      direction_id: "dir1",
      storyboard_id: "sb1",
      base_digest: "s1",
      shot_id: "SH1",
      fields: { start_state: "new" },
      reason: "typo",
      editor: { id: "u1", name: "PD Kim" },
    });
  });

  it("edit forwards reset=keep (#1027)", async () => {
    backendReturns({ storyboard_digest: "s1", edits_appended: 1 });
    await edit(
      post("/e", {
        projectId: "p1",
        runId: "r1",
        directionId: "dir1",
        storyboardId: "sb1",
        baseDigest: "s1",
        shotId: "SH1",
        reset: "keep",
      })
    );
    expect(JSON.parse(mockFetch.mock.calls[0][1].body)).toMatchObject({ shot_id: "SH1", reset: "keep" });
  });

  it("edit requires projectId, runId, directionId, storyboardId and baseDigest", async () => {
    expect((await edit(post("/e", { projectId: "p", runId: "r", directionId: "d", baseDigest: "x" }))).status).toBe(400);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("edit passes the backend error code and check codes through with its status", async () => {
    backendReturns(
      { detail: { code: "check_failed", message: "Storyboard failed its checks", errors: ["SCHEMA_INVALID"] } },
      false,
      422
    );

    const response = await edit(
      post("/e", { projectId: "p", runId: "r", directionId: "d", storyboardId: "s", baseDigest: "x", shotId: "SH1" })
    );

    expect(response.status).toBe(422);
    expect(await response.json()).toEqual({
      error: "Storyboard failed its checks",
      code: "check_failed",
      errors: ["SCHEMA_INVALID"],
    });
  });
});

describe("RC3 storyboard edit proxy: kill-switch", () => {
  it("returns 404 when the RC3 kill-switch is off, before any session check", async () => {
    vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "");
    mockGetCurrentSession.mockResolvedValue(ADMIN);
    const response = await edit(
      post("/e", { projectId: "p", runId: "r", directionId: "d", storyboardId: "s", baseDigest: "x" })
    );
    expect(response.status).toBe(404);
    expect(mockFetch).not.toHaveBeenCalled();
  });
});

describe("RC3 storyboard edit proxy: sourceKo (#1010 D6)", () => {
  it("forwards sourceKo as source_ko, and leaves it out when the client sends none", async () => {
    mockGetCurrentSession.mockResolvedValue({ ...ADMIN, displayName: "PD Kim" });
    backendReturns({ storyboard_digest: "s2", edits_appended: 1 });
    const body = {
      projectId: "p1", runId: "r1", directionId: "dir1", storyboardId: "sb1", baseDigest: "s1",
      shotId: "SH1", fields: { start_state: "new" },
    };

    await edit(post("/e", { ...body, sourceKo: { start_state: "새것" } }));
    expect(JSON.parse(mockFetch.mock.calls[0][1].body).source_ko).toEqual({ start_state: "새것" });

    await edit(post("/e", body));
    expect("source_ko" in JSON.parse(mockFetch.mock.calls[1][1].body)).toBe(false);
  });
});

describe("RC3 storyboard submit proxy: auto-start (#1023)", () => {
  const send = (auto?: unknown) => submit(post("/s", { projectId: "p", runId: "r", directionId: "d", auto }));
  const sentBody = () => JSON.parse(mockFetch.mock.calls[0][1].body);
  const ok = () => backendReturns({ job_id: "j1", status: "pending", created_at: "t" });

  beforeEach(() => mockGetCurrentSession.mockResolvedValue(USER));

  it("forwards auto as { trigger } and nothing else", async () => {
    ok();
    await send({ trigger: "direction_approval", approvedBy: "spoof" });
    expect(sentBody().auto).toEqual({ trigger: "direction_approval" });
  });

  it("sends the choice to write with held shots only when it was made", async () => {
    ok();
    await submit(post("/s", { projectId: "p", runId: "r", directionId: "d", continueWithHeld: true }));
    expect(sentBody().continue_with_held).toBe(true);
    mockFetch.mockClear();
    await send();
    expect("continue_with_held" in sentBody()).toBe(false);
  });

  it("sends no auto for a manual submit or an unknown trigger", async () => {
    ok();
    await send(undefined);
    expect("auto" in sentBody()).toBe(false);
    mockFetch.mockReset();
    ok();
    await send({ trigger: "nope" });
    expect("auto" in sentBody()).toBe(false);
  });

  it.each(["already_started", "already_exists"])(
    "passes %s through with the existing job id",
    async (code) => {
      backendReturns({ detail: { code, message: "nope", jobId: "j9" } }, false, 409);
      const response = await send({ trigger: "direction_approval" });
      expect(response.status).toBe(409);
      expect(await response.json()).toEqual({ error: "nope", code, jobId: "j9" });
    }
  );

  it("keeps a plain string refusal as the error text", async () => {
    backendReturns({ detail: "Not approved" }, false, 409);
    const response = await send({ trigger: "direction_approval" });
    expect(await response.json()).toEqual({ error: "Not approved" });
  });
});
