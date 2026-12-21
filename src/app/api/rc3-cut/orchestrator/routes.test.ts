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
import { POST as accept } from "./accept/route";
import { POST as firstViewer } from "./first-viewer/route";
import { PUT as saveTimeline } from "./timeline/route";

const ADMIN = { userId: "u1", email: "a@b.c", role: "admin" };
const USER = { userId: "u2", email: "x@y.z", role: "user" };

const BODY = {
  projectId: "p1",
  runId: "run1",
  directionId: "dir1",
  storyboardId: "sb1",
  planId: "plan1",
  clips: [
    {
      shotId: "SH1",
      videoKey: "k/SH1.mp4",
      trimIn: 1,
      trimOut: 4,
      playbackRate: 2,
      volume: 0.5,
      fadeIn: 0.5,
      fadeOut: 0.25,
      captionCues: [{ startSec: 1, endSec: 2, text: "안녕" }],
    },
    { shotId: "SH2", videoKey: "k/SH2.mp4", caption: "한 줄" },
  ],
  captionsEnabled: true,
  exportOptions: { format: "mov", aspect: "9:16", resolution: 1080 },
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

describe("RC3 cut proxies: session gate", () => {
  const calls: Array<[string, () => Promise<Response>]> = [
    ["submit", () => submit(post("/s", BODY))],
    ["status", () => status(new NextRequest("http://localhost/s?jobId=j1", { method: "GET" }))],
    ["cancel", () => cancel(post("/c", { jobId: "j1" }))],
    ["first-viewer", () => firstViewer(post("/f", { jobId: "j1" }))],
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

describe("RC3 cut proxies: admin forwards", () => {
  beforeEach(() => mockGetCurrentSession.mockResolvedValue(ADMIN));

  it("submit maps the body to snake_case, keeps timeline order and sends the internal headers", async () => {
    backendReturns({ job_id: "j1", status: "pending", created_at: "now" });

    const response = await submit(post("/s", BODY));

    expect(await response.json()).toEqual({ jobId: "j1", status: "pending", createdAt: "now" });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain("/api/v1/rc3-cut-jobs/submit");
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(init.headers).toHaveProperty("X-Internal-Secret");
    const sent = JSON.parse(init.body);
    expect(sent).toMatchObject({
      project_id: "p1",
      run_id: "run1",
      direction_id: "dir1",
      storyboard_id: "sb1",
      plan_id: "plan1",
      captions_enabled: true,
      export_options: { format: "mov", aspect: "9:16", resolution: 1080 },
    });
    expect(sent.clips.map((c: { shot_id: string }) => c.shot_id)).toEqual(["SH1", "SH2"]);
    expect(sent.clips[0]).toMatchObject({
      video_key: "k/SH1.mp4",
      trim_in: 1,
      trim_out: 4,
      playback_rate: 2,
      volume: 0.5,
      fade_in: 0.5,
      fade_out: 0.25,
      caption_cues: [{ start_sec: 1, end_sec: 2, text: "안녕" }],
    });
    expect(sent.clips[1]).toMatchObject({ video_key: "k/SH2.mp4", caption: "한 줄", caption_cues: [] });
  });

  it("first-viewer names the cut only, and passes the server's reason for a refusal on", async () => {
    backendReturns({ job_id: "j1", look_id: "l1", status: "running" });
    expect(await (await firstViewer(post("/f", { jobId: "j1" }))).json()).toEqual({ jobId: "j1", status: "running" });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain("/api/v1/rc3-cut-jobs/j1/first-viewer");
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect((await firstViewer(post("/f", {}))).status).toBe(400);
    backendReturns({ detail: { code: "no_timeline", message: "Export it again" } }, false, 409);
    const refused = await firstViewer(post("/f", { jobId: "j1" }));
    expect(refused.status).toBe(409);
    expect(await refused.json()).toEqual({ error: "Export it again", code: "no_timeline" });
  });

  it("submit sends only keys: no URL field reaches the backend", async () => {
    backendReturns({ job_id: "j1", status: "pending", created_at: "now" });
    await submit(post("/s", { ...BODY, clips: [{ ...BODY.clips[0], videoUrl: "https://evil/x.mp4" }] }));
    expect(mockFetch.mock.calls[0][1].body).not.toContain("evil");
  });

  it("submit passes the music track id and muted shots, and omits music when none (#1044)", async () => {
    backendReturns({ job_id: "j1", status: "pending", created_at: "now" });
    await submit(post("/s", { ...BODY, music: { trackId: "t1", mutedShotIds: ["SH2"] } }));
    expect(JSON.parse(mockFetch.mock.calls[0][1].body).music).toEqual({
      track_id: "t1",
      muted_shot_ids: ["SH2"],
    });
    await submit(post("/s", BODY));
    expect(JSON.parse(mockFetch.mock.calls[1][1].body)).not.toHaveProperty("music");
  });

  it("submit keeps captions on unless they are turned off", async () => {
    backendReturns({ job_id: "j1", status: "pending", created_at: "now" });
    await submit(post("/s", { ...BODY, captionsEnabled: undefined }));
    expect(JSON.parse(mockFetch.mock.calls[0][1].body).captions_enabled).toBe(true);
    await submit(post("/s", { ...BODY, captionsEnabled: false }));
    expect(JSON.parse(mockFetch.mock.calls[1][1].body).captions_enabled).toBe(false);
  });

  it("submit needs a clip list", async () => {
    expect((await submit(post("/s", { projectId: "p1" }))).status).toBe(400);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("submit passes the backend's refusal through with its status", async () => {
    backendReturns({ detail: "RC3 video plan plan1 not found" }, false, 404);

    const response = await submit(post("/s", BODY));

    expect(response.status).toBe(404);
    expect((await response.json()).error).toContain("not found");
  });

  it("submit turns a 422 validation list into the backend's reason", async () => {
    backendReturns(
      {
        detail: [
          { loc: ["body", "clips"], msg: "List should have at most 60 items after validation, not 61" },
          { loc: ["body", "clips", 0, "video_key"], msg: "Field required" },
        ],
      },
      false,
      422
    );

    const response = await submit(post("/s", BODY));

    expect(response.status).toBe(422);
    expect((await response.json()).error).toBe(
      "clips: List should have at most 60 items after validation, not 61; clips.0.video_key: Field required"
    );
  });

  it("submit falls back to a generic line when the 422 has no message", async () => {
    backendReturns({ detail: [{}] }, false, 422);

    const response = await submit(post("/s", BODY));

    expect((await response.json()).error).toBe("Failed to submit RC3 cut job");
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
    });
    const response = await status(new NextRequest("http://localhost/s?jobId=j1", { method: "GET" }));
    expect(await response.json()).toMatchObject({
      jobId: "j1",
      status: "generating",
      progress: 0.5,
      storyboardId: "sb1",
      planId: "plan1",
    });
    expect(mockFetch.mock.calls[0][0]).toContain("/api/v1/rc3-cut-jobs/j1/status");
  });

  it("cancel requires jobId and forwards to the cancel endpoint", async () => {
    expect((await cancel(post("/c", {}))).status).toBe(400);

    backendReturns({ job_id: "j1", message: "Cancellation requested", previous_status: "generating" });
    const response = await cancel(post("/c", { jobId: "j1" }));
    expect(await response.json()).toMatchObject({ jobId: "j1", previousStatus: "generating" });
    expect(mockFetch.mock.calls[0][0]).toContain("/api/v1/rc3-cut-jobs/j1/cancel");
  });

  it("accept requires a jobId and a reason and forwards the reason (audit P0.4)", async () => {
    expect((await accept(post("/a", { jobId: "j1" }))).status).toBe(400);

    backendReturns({ job_id: "j1", accepted: true });
    const response = await accept(post("/a", { jobId: "j1", reason: "  Captions-only cut for review  " }));
    expect(await response.json()).toEqual({ jobId: "j1", accepted: true });
    expect(mockFetch.mock.calls[0][0]).toContain("/api/v1/rc3-cut-jobs/j1/accept");
    expect(JSON.parse(mockFetch.mock.calls[0][1].body)).toEqual({ reason: "Captions-only cut for review" });

    backendReturns({ detail: "A silent draft cannot be the final video" }, false, 409);
    const refused = await accept(post("/a", { jobId: "j1", reason: "please accept it" }));
    expect(refused.status).toBe(409);
    expect((await refused.json()).error).toContain("silent draft");
  });
});

describe("RC3 Step 7 timeline save (handoff P1: the backend writes it, the rules refuse a page write)", () => {
  const EDIT = { version: 1, entries: [], shots: [{ shotId: "SH1", videoKey: "k/SH1.mp4" }] };
  const IDS = { projectId: "p1", runId: "run1", directionId: "dir1", storyboardId: "sb1", planId: "plan1" };
  const put = (body: unknown) =>
    new NextRequest("http://localhost/t", { method: "PUT", body: JSON.stringify(body) });

  it("needs a session", async () => {
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await saveTimeline(put({ ...BODY, timelineEdit: EDIT }))).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("forwards the ids and the edit as they are, and passes a refusal on in plain words", async () => {
    mockGetCurrentSession.mockResolvedValue(USER);
    expect((await saveTimeline(put({ projectId: "p1", timelineEdit: EDIT }))).status).toBe(400);
    expect(mockFetch).not.toHaveBeenCalled();

    backendReturns({ saved: true });
    const response = await saveTimeline(put({ ...IDS, timelineEdit: EDIT }));
    expect(await response.json()).toEqual({ saved: true });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain("/api/v1/rc3-cut-jobs/timeline");
    expect(init.method).toBe("PUT");
    expect(init.headers["X-User-Id"]).toBe("u2");
    expect(JSON.parse(init.body)).toEqual({
      project_id: "p1",
      run_id: "run1",
      direction_id: "dir1",
      storyboard_id: "sb1",
      plan_id: "plan1",
      timeline_edit: EDIT,
    });

    backendReturns({ detail: { code: "plan_not_found", message: "This video plan no longer exists. Reload the page." } }, false, 404);
    const refused = await saveTimeline(put({ ...BODY, timelineEdit: EDIT }));
    expect(refused.status).toBe(404);
    expect(await refused.json()).toEqual({
      error: "This video plan no longer exists. Reload the page.",
      code: "plan_not_found",
    });
  });

  it("forwards the caption choice alone, and refuses a body with nothing to save", async () => {
    mockGetCurrentSession.mockResolvedValue(USER);
    expect((await saveTimeline(put({ ...IDS }))).status).toBe(400);
    expect((await saveTimeline(put({ ...IDS, captionsEnabled: "no" }))).status).toBe(400);
    expect((await saveTimeline(put({ ...IDS, timelineEdit: "x", captionsEnabled: false }))).status).toBe(400);
    expect(mockFetch).not.toHaveBeenCalled();

    backendReturns({ saved: true });
    expect((await saveTimeline(put({ ...IDS, captionsEnabled: false }))).status).toBe(200);
    expect(JSON.parse(mockFetch.mock.calls[0][1].body)).toEqual({
      project_id: "p1",
      run_id: "run1",
      direction_id: "dir1",
      storyboard_id: "sb1",
      plan_id: "plan1",
      captions_enabled: false,
    });
  });
});
