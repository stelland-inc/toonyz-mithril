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
import { POST as viewpoint } from "./viewpoint/route";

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

describe("RC3 direction proxies: session gate", () => {
  const calls: Array<[string, () => Promise<Response>]> = [
    ["submit", () => submit(post("/s", { projectId: "p", runId: "r" }))],
    [
      "status",
      () => status(new NextRequest("http://localhost/s?jobId=j1", { method: "GET" })),
    ],
    ["cancel", () => cancel(post("/c", { jobId: "j1" }))],
    ["edit", () => edit(post("/e", { projectId: "p", runId: "r", directionId: "d", baseDigest: "x" }))],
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

describe("RC3 direction edit proxy: kill-switch", () => {
  it("returns 404 when the RC3 kill-switch is off, before any session check", async () => {
    vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "");
    mockGetCurrentSession.mockResolvedValue(ADMIN);
    const response = await edit(
      post("/e", { projectId: "p", runId: "r", directionId: "d", baseDigest: "x" })
    );
    expect(response.status).toBe(404);
    expect(mockFetch).not.toHaveBeenCalled();
  });
});

describe("RC3 direction proxies: admin forwards", () => {
  beforeEach(() => mockGetCurrentSession.mockResolvedValue(ADMIN));

  it("submit maps the body to snake_case and sends the internal headers", async () => {
    backendReturns({ job_id: "j1", status: "pending", created_at: "now" });

    const response = await submit(post("/s", { projectId: "p1", runId: "run1" }));

    expect(await response.json()).toEqual({ jobId: "j1", status: "pending", createdAt: "now" });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain("/api/v1/rc3-direction-jobs/submit");
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(init.headers).toHaveProperty("X-Internal-Secret");
    expect(JSON.parse(init.body)).toEqual({ project_id: "p1", run_id: "run1" });
  });

  it("submit passes the backend's unapproved-script refusal through with its status", async () => {
    backendReturns({ detail: "The run's script is not approved (or changed since)" }, false, 409);

    const response = await submit(post("/s", { projectId: "p", runId: "r" }));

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
      direction_id: "j1",
    });
    const response = await status(new NextRequest("http://localhost/s?jobId=j1", { method: "GET" }));
    const data = await response.json();
    expect(data).toMatchObject({ jobId: "j1", status: "generating", runId: "run1", directionId: "j1" });
    expect(mockFetch.mock.calls[0][0]).toContain("/api/v1/rc3-direction-jobs/j1/status");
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
    expect(mockFetch.mock.calls[0][0]).toContain("/api/v1/rc3-direction-jobs/j1/cancel");
  });

  it("edit takes the editor from the session even when the client sends one", async () => {
    mockGetCurrentSession.mockResolvedValue({ ...ADMIN, displayName: "PD Kim" });
    backendReturns({ direction_digest: "d2", edits_appended: 2 });

    const response = await edit(
      post("/e", {
        projectId: "p1",
        runId: "r1",
        directionId: "dir1",
        baseDigest: "d1",
        shotId: "SH1",
        fields: { purpose: "new" },
        reason: "typo",
        editor: { id: "evil", name: "Mallory" },
      })
    );

    expect(await response.json()).toEqual({ directionDigest: "d2", editsAppended: 2 });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain("/api/v1/rc3-direction-jobs/edit");
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(JSON.parse(init.body)).toEqual({
      project_id: "p1",
      run_id: "r1",
      direction_id: "dir1",
      base_digest: "d1",
      shot_id: "SH1",
      fields: { purpose: "new" },
      reason: "typo",
      editor: { id: "u1", name: "PD Kim" },
    });
  });

  it("edit forwards reset=keep (#1027)", async () => {
    backendReturns({ direction_digest: "d1", edits_appended: 1 });
    await edit(
      post("/e", { projectId: "p1", runId: "r1", directionId: "dir1", baseDigest: "d1", shotId: "SH1", reset: "keep" })
    );
    expect(JSON.parse(mockFetch.mock.calls[0][1].body)).toMatchObject({ shot_id: "SH1", reset: "keep" });
  });

  it("edit requires projectId, runId, directionId and baseDigest", async () => {
    expect((await edit(post("/e", { projectId: "p", runId: "r", baseDigest: "d" }))).status).toBe(400);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("edit passes the backend error code and check codes through with its status", async () => {
    backendReturns(
      { detail: { code: "check_failed", message: "Direction failed its checks", errors: ["UNKNOWN_ASSET"] } },
      false,
      422
    );

    const response = await edit(
      post("/e", { projectId: "p", runId: "r", directionId: "d", baseDigest: "x", shotId: "SH1" })
    );

    expect(response.status).toBe(422);
    expect(await response.json()).toEqual({
      error: "Direction failed its checks",
      code: "check_failed",
      errors: ["UNKNOWN_ASSET"],
    });
  });
});

describe("RC3 direction submit proxy: auto-start (#1023)", () => {
  const send = (auto?: unknown) => submit(post("/s", { projectId: "p", runId: "r", auto }));
  const sentBody = () => JSON.parse(mockFetch.mock.calls[0][1].body);
  const ok = () => backendReturns({ job_id: "j1", status: "pending", created_at: "t" });

  beforeEach(() => mockGetCurrentSession.mockResolvedValue(USER));

  it("forwards auto as { trigger } and nothing else", async () => {
    ok();
    await send({ trigger: "script_approval", approvedBy: "spoof" });
    expect(sentBody().auto).toEqual({ trigger: "script_approval" });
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
      const response = await send({ trigger: "script_approval" });
      expect(response.status).toBe(409);
      expect(await response.json()).toEqual({ error: "nope", code, jobId: "j9" });
    }
  );

  it("keeps a plain string refusal as the error text", async () => {
    backendReturns({ detail: "Not approved" }, false, 409);
    const response = await send({ trigger: "script_approval" });
    expect(await response.json()).toEqual({ error: "Not approved" });
  });

  it("passes the missing sheets of a sheets_missing refusal through", async () => {
    const missing = { characters: ["C_A"], locations: ["L_HALL"] };
    backendReturns(
      { detail: { code: "sheets_missing", message: "wait", jobId: null, missing } },
      false,
      409
    );
    const response = await send({ trigger: "script_approval" });
    expect(response.status).toBe(409);
    expect(await response.json()).toEqual({ error: "wait", code: "sheets_missing", jobId: null, missing });
  });
});

describe("RC3 direction submit proxy: E-04b character approval check", () => {
  const sentBody = () => JSON.parse(mockFetch.mock.calls[0][1].body);
  beforeEach(() => mockGetCurrentSession.mockResolvedValue(USER));

  it("forwards a start-anyway reason and its IDs, and nothing else", async () => {
    backendReturns({ job_id: "j1", status: "pending", created_at: "t" });
    await submit(post("/s", { projectId: "p", runId: "r", step3Override: { reason: "why", ids: ["C_A", 3], by: "x" } }));
    expect(sentBody()).toEqual({ project_id: "p", run_id: "r", step3_override: { reason: "why", ids: ["C_A"] } });
  });

  it.each([undefined, null, "text", { reason: 3, ids: [] }, { reason: "why", ids: "C_A" }])(
    "sends no override for %s, so the body is exactly today's",
    async (step3Override) => {
      backendReturns({ job_id: "j1", status: "pending", created_at: "t" });
      await submit(post("/s", { projectId: "p", runId: "r", step3Override }));
      expect(sentBody()).toEqual({ project_id: "p", run_id: "r" });
    }
  );

  it("passes the list of a step3_not_ready refusal through with its status", async () => {
    const step3 = { status: "STOP", required: [{ ids: ["C_A"], role: "main" }], optional: [], failed: false };
    backendReturns({ detail: { code: "step3_not_ready", message: "Direction did not start", step3 } }, false, 409);
    const response = await submit(post("/s", { projectId: "p", runId: "r" }));
    expect(response.status).toBe(409);
    expect(await response.json()).toEqual({ error: "Direction did not start", code: "step3_not_ready", step3 });
  });

  it("passes a started job's warning through, and adds nothing when there is none", async () => {
    const gate = { status: "WARN", required: [], optional: [{ ids: ["G_A"], role: null }], failed: false };
    backendReturns({ job_id: "j1", status: "pending", created_at: "t", step3_gate: gate });
    expect(await (await submit(post("/s", { projectId: "p", runId: "r" }))).json()).toEqual({
      jobId: "j1", status: "pending", createdAt: "t", step3Gate: gate,
    });
    mockFetch.mockReset();
    backendReturns({ job_id: "j1", status: "pending", created_at: "t" });
    expect(await (await submit(post("/s", { projectId: "p", runId: "r" }))).json()).toEqual({
      jobId: "j1", status: "pending", createdAt: "t",
    });
  });

  it.each(["WARN", 7, true])("drops a gate note that is not an object (%s) (E04B-R-L9, W06)", async (note) => {
    backendReturns({ job_id: "j1", status: "pending", created_at: "t", step3_gate: note });
    expect(await (await submit(post("/s", { projectId: "p", runId: "r" }))).json()).toEqual({
      jobId: "j1", status: "pending", createdAt: "t",
    });
  });
});


describe("RC3 viewpoint proxy (Slice 3)", () => {
  const body = { projectId: "p", runId: "r", directionId: "d", baseDigest: "x", shotId: "S1", stand: "C_MINA" };

  it("needs a session and every field, and sends the stand as the backend names it", async () => {
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await viewpoint(post("/v", body))).status).toBe(401);
    mockGetCurrentSession.mockResolvedValue(USER);
    expect((await viewpoint(post("/v", { ...body, shotId: "" }))).status).toBe(400);
    expect(mockFetch).not.toHaveBeenCalled();
    backendReturns({ viewpoints: { S1: { stand: "C_MINA" } }, viewpointsDigest: "vd" });
    const response = await viewpoint(post("/v", body));
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ viewpoints: { S1: { stand: "C_MINA" } }, viewpointsDigest: "vd" });
    const [url, init] = mockFetch.mock.calls[0];
    expect(String(url)).toMatch(/\/api\/v1\/rc3-direction-jobs\/viewpoint$/);
    expect(JSON.parse(init.body)).toEqual({ project_id: "p", run_id: "r", direction_id: "d", base_digest: "x",
      shot_id: "S1", stand: "C_MINA" });
    expect(init.headers["X-User-Id"]).toBe("u2");
  });

  it("clears with an empty stand and keeps the backend's refusal code", async () => {
    mockGetCurrentSession.mockResolvedValue(USER);
    backendReturns({ detail: { code: "viewpoint_unknown", message: "no" } }, false, 422);
    const response = await viewpoint(post("/v", { ...body, stand: "" }));
    expect(response.status).toBe(422);
    expect((await response.json()).code).toBe("viewpoint_unknown");
    expect(JSON.parse(mockFetch.mock.calls[0][1].body).stand).toBeNull();
  });
});
