import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockGetCurrentSession() }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({ "X-Correlation-Id": "c1" }) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { POST } from "./route";
import { POST as readReasons } from "./reasons/route";

const IDS = { projectId: "p1", runId: "r1", directionId: "d1", storyboardId: "s1" };
const SENT = { project_id: "p1", run_id: "r1", direction_id: "d1", storyboard_id: "s1" };
const post = (path: string, body: unknown) =>
  new NextRequest(`http://localhost/api/rc3-approvals/${path}`, { method: "POST", body: JSON.stringify(body) });

function backendReturns(data: unknown, status: number) {
  mockFetch.mockResolvedValue({ ok: status < 400, status, text: async () => JSON.stringify(data) });
}

const sent = () => {
  const [url, init] = mockFetch.mock.calls[0];
  return { url: String(url), body: JSON.parse(init.body) };
};

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
  mockGetCurrentSession.mockReset();
  mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c", role: "user" });
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

describe("#1120: the frame approval proxies", () => {
  it("sends the approval in snake case and returns the server's answer whole", async () => {
    backendReturns({ frames: [{ shotId: "S1", acknowledgedReasons: [] }] }, 200);
    const res = await POST(
      post("frames", { ...IDS, approverName: "PD", frames: [{ shotId: "S1", imageKey: "k1", seen: ["CODE"] }] })
    );
    expect(sent().url).toMatch(/\/api\/v1\/rc3-approvals\/frames$/);
    expect(sent().body).toEqual({
      ...SENT,
      approver_name: "PD",
      frames: [{ shot_id: "S1", image_key: "k1", seen: ["CODE"] }],
    });
    expect(await res.json()).toEqual({ frames: [{ shotId: "S1", acknowledgedReasons: [] }] });
  });

  it("passes a reasons_changed refusal through with the reasons now", async () => {
    const frames = [{ shotId: "S1", reasons: [{ code: "VISUAL_QA_HARD_FINDING" }] }];
    backendReturns({ detail: { code: "reasons_changed", message: "new", errors: [], frames } }, 409);
    const res = await POST(post("frames", { ...IDS, frames: [] }));
    expect(res.status).toBe(409);
    expect(await res.json()).toEqual({ error: "new", code: "reasons_changed", errors: [], repairs: {}, frames });
  });

  it("reads the reasons", async () => {
    backendReturns({ frames: [] }, 200);
    const res = await readReasons(post("frames/reasons", IDS));
    expect(sent().url).toMatch(/\/api\/v1\/rc3-approvals\/frames\/reasons$/);
    expect(sent().body).toEqual(SENT);
    expect(await res.json()).toEqual({ frames: [] });
  });
});
