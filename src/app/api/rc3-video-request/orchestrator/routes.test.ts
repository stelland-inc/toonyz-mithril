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
import { PUT as saveBudget } from "./budget/route";

const ADMIN = { userId: "u1", email: "a@b.c", role: "admin" };
const USER = { userId: "u2", email: "x@y.z", role: "user" };

const BODY = { projectId: "p1", runId: "run1", directionId: "dir1", storyboardId: "sb1", budgetUsd: 20 };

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

describe("RC3 video request proxies: session gate", () => {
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

describe("RC3 video request proxies: admin forwards", () => {
  beforeEach(() => mockGetCurrentSession.mockResolvedValue(ADMIN));

  it("submit maps the body to snake_case and sends the internal headers", async () => {
    backendReturns({ job_id: "j1", status: "pending", created_at: "now" });

    const response = await submit(post("/s", BODY));

    expect(await response.json()).toEqual({ jobId: "j1", status: "pending", createdAt: "now" });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain("/api/v1/rc3-video-request-jobs/submit");
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(init.headers).toHaveProperty("X-Internal-Secret");
    expect(JSON.parse(init.body)).toEqual({
      project_id: "p1",
      run_id: "run1",
      direction_id: "dir1",
      storyboard_id: "sb1",
      budget_usd: 20,
    });
  });

  it("submit passes the backend's refusal for an unapproved storyboard through with its status", async () => {
    backendReturns({ detail: "Every frame must be approved before a video plan" }, false, 409);

    const response = await submit(post("/s", BODY));

    expect(response.status).toBe(409);
    expect((await response.json()).error).toContain("must be approved");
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
      plan_id: "j1",
    });
    const response = await status(new NextRequest("http://localhost/s?jobId=j1", { method: "GET" }));
    expect(await response.json()).toMatchObject({
      jobId: "j1",
      status: "generating",
      storyboardId: "sb1",
      planId: "j1",
    });
    expect(mockFetch.mock.calls[0][0]).toContain("/api/v1/rc3-video-request-jobs/j1/status");
  });

  it("cancel requires jobId and forwards to the cancel endpoint", async () => {
    expect((await cancel(post("/c", {}))).status).toBe(400);

    backendReturns({ job_id: "j1", message: "Cancellation requested", previous_status: "generating" });
    const response = await cancel(post("/c", { jobId: "j1" }));
    expect(await response.json()).toMatchObject({ jobId: "j1", previousStatus: "generating" });
    expect(mockFetch.mock.calls[0][0]).toContain("/api/v1/rc3-video-request-jobs/j1/cancel");
  });
});

const EDIT_BODY = {
  projectId: "p1",
  runId: "r1",
  directionId: "dir1",
  storyboardId: "sb1",
  planId: "plan1",
  baseRevision: 0,
  shotId: "SH1",
  prompt: "New prompt.",
};

describe("RC3 video prompt edit proxy (#998)", () => {
  it("returns 401 without a session and forwards a non-admin session", async () => {
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await edit(post("/e", EDIT_BODY))).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();

    mockGetCurrentSession.mockResolvedValue(USER);
    backendReturns({ prompt_revision: 1, edits_appended: 1 });
    expect((await edit(post("/e", EDIT_BODY))).status).toBe(200);
    expect(mockFetch).toHaveBeenCalled();
  });

  it("returns 404 when the RC3 kill-switch is off, before any session check", async () => {
    vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "");
    mockGetCurrentSession.mockResolvedValue(ADMIN);
    expect((await edit(post("/e", EDIT_BODY))).status).toBe(404);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("takes the editor from the session even when the client sends one", async () => {
    mockGetCurrentSession.mockResolvedValue({ ...ADMIN, displayName: "PD Kim" });
    backendReturns({ prompt_revision: 1, edits_appended: 1 });

    const response = await edit(
      post("/e", { ...EDIT_BODY, reason: "tone", editor: { id: "evil", name: "Mallory" } })
    );

    expect(await response.json()).toEqual({ promptRevision: 1, editsAppended: 1 });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain("/api/v1/rc3-video-request-jobs/edit");
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(JSON.parse(init.body)).toEqual({
      project_id: "p1",
      run_id: "r1",
      direction_id: "dir1",
      storyboard_id: "sb1",
      plan_id: "plan1",
      base_revision: 0,
      shot_id: "SH1",
      prompt: "New prompt.",
      reason: "tone",
      editor: { id: "u1", name: "PD Kim" },
    });
  });

  it("requires the ids and a numeric baseRevision (0 is allowed)", async () => {
    mockGetCurrentSession.mockResolvedValue(ADMIN);
    expect((await edit(post("/e", { ...EDIT_BODY, planId: undefined }))).status).toBe(400);
    expect((await edit(post("/e", { ...EDIT_BODY, baseRevision: undefined }))).status).toBe(400);
    expect(mockFetch).not.toHaveBeenCalled();
    backendReturns({ prompt_revision: 1, edits_appended: 1 });
    expect((await edit(post("/e", EDIT_BODY))).status).toBe(200);
  });

  it("passes the backend error code and check codes through with its status", async () => {
    mockGetCurrentSession.mockResolvedValue(ADMIN);
    backendReturns(
      { detail: { code: "check_failed", message: "Fails the video plan checks", errors: ["SCHEMA_INVALID"] } },
      false,
      422
    );

    const response = await edit(post("/e", EDIT_BODY));

    expect(response.status).toBe(422);
    expect(await response.json()).toEqual({
      error: "Fails the video plan checks",
      code: "check_failed",
      errors: ["SCHEMA_INVALID"],
    });
  });
});

describe("RC3 video prompt edit proxy: keep (#1026 S5)", () => {
  it("forwards reset=keep with the shot id and no prompt", async () => {
    mockGetCurrentSession.mockResolvedValue({ ...ADMIN, displayName: "PD Kim" });
    backendReturns({ prompt_revision: 1, edits_appended: 1 });

    const { prompt: _prompt, ...keepBody } = EDIT_BODY as typeof EDIT_BODY & { prompt?: string };
    const response = await edit(post("/e", { ...keepBody, reset: "keep" }));

    expect(response.status).toBe(200);
    const sent = JSON.parse(mockFetch.mock.calls[0][1].body);
    expect(sent).toMatchObject({ reset: "keep", shot_id: "SH1" });
    expect("prompt" in sent).toBe(false);
  });
});

describe("RC3 video prompt edit proxy: sourceKo (#1010 D6)", () => {
  it("forwards sourceKo as source_ko, and leaves it out when the client sends none", async () => {
    mockGetCurrentSession.mockResolvedValue({ ...ADMIN, displayName: "PD Kim" });
    backendReturns({ prompt_revision: 1, edits_appended: 1 });

    await edit(post("/e", { ...EDIT_BODY, sourceKo: "새 프롬프트." }));
    expect(JSON.parse(mockFetch.mock.calls[0][1].body).source_ko).toBe("새 프롬프트.");

    await edit(post("/e", EDIT_BODY));
    expect("source_ko" in JSON.parse(mockFetch.mock.calls[1][1].body)).toBe(false);
  });
});

describe("RC3 video request submit proxy: auto-start (#1023)", () => {
  const send = (auto?: unknown) => submit(post("/s", { ...BODY, auto }));
  const sentBody = () => JSON.parse(mockFetch.mock.calls[0][1].body);
  const ok = () => backendReturns({ job_id: "j1", status: "pending", created_at: "t" });

  beforeEach(() => mockGetCurrentSession.mockResolvedValue(USER));

  it("forwards auto as { trigger } and nothing else", async () => {
    ok();
    await send({ trigger: "storyboard_approval", approvedBy: "spoof" });
    expect(sentBody().auto).toEqual({ trigger: "storyboard_approval" });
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
      const response = await send({ trigger: "storyboard_approval" });
      expect(response.status).toBe(409);
      expect(await response.json()).toEqual({ error: "nope", code, jobId: "j9" });
    }
  );

  it("keeps a plain string refusal as the error text", async () => {
    backendReturns({ detail: "Not approved" }, false, 409);
    const response = await send({ trigger: "storyboard_approval" });
    expect(await response.json()).toEqual({ error: "Not approved" });
  });
});

describe("RC3 video request proxies: the plan's cost limit (step 6 check)", () => {
  const LIMIT = { projectId: "p1", runId: "run1", directionId: "dir1", storyboardId: "sb1", planId: "plan1", budgetUsd: 19 };
  const put = (body: unknown) =>
    saveBudget(new NextRequest("http://localhost/b", { method: "PUT", body: JSON.stringify(body) }));

  it("needs a session", async () => {
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await put(LIMIT)).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("forwards the limit to the backend and answers saved", async () => {
    mockGetCurrentSession.mockResolvedValue(USER);
    backendReturns({ saved: true, budget_usd: 19 });
    expect(await (await put(LIMIT)).json()).toEqual({ saved: true });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain("/api/v1/rc3-video-request-jobs/budget");
    expect(init.method).toBe("PUT");
    expect(JSON.parse(init.body)).toEqual({
      project_id: "p1", run_id: "run1", direction_id: "dir1", storyboard_id: "sb1", plan_id: "plan1", budget_usd: 19,
    });
  });

  it.each([0, -1, "19", null])("refuses %s as a limit before the backend", async (budgetUsd) => {
    mockGetCurrentSession.mockResolvedValue(USER);
    expect((await put({ ...LIMIT, budgetUsd })).status).toBe(400);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("passes the backend's own sentence on when the plan is gone", async () => {
    mockGetCurrentSession.mockResolvedValue(USER);
    backendReturns({ detail: { code: "plan_not_found", message: "This video plan no longer exists. Reload the page." } }, false, 404);
    const response = await put(LIMIT);
    expect(response.status).toBe(404);
    expect((await response.json()).error).toBe("This video plan no longer exists. Reload the page.");
  });
});
