import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockGetCurrentSession() }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({ "X-Correlation-Id": "c1" }) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { POST } from "./route";

const BODY = {
  projectId: "p1", runId: "r1", directionId: "d1", storyboardId: "s1", planId: "pl1", shotId: "SH1", videoKey: "v1",
  approverName: "Owner Kim",
};
const post = () =>
  new NextRequest("http://localhost/api/rc3-approvals/clip-voice-check", { method: "POST", body: JSON.stringify(BODY) });

function backendReturns(data: unknown, status: number) {
  mockFetch.mockResolvedValue({ ok: status < 400, status, text: async () => JSON.stringify(data) });
}

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
  mockGetCurrentSession.mockReset();
  mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c", role: "user" });
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

describe("CC-13 (owner 2026-12-16): the voice check goes through the server", () => {
  it("forwards the clip and the render that was listened to, with the session's identity", async () => {
    const checked = { videoKey: "v1", by: { id: "u1", name: "Owner Kim" }, at: "2026-12-16T01:00:00+00:00" };
    backendReturns({ voiceChecked: checked }, 200);
    const res = await POST(post());
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ voiceChecked: checked });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toMatch(/\/api\/v1\/rc3-approvals\/clip-voice-check$/);
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(JSON.parse(init.body)).toEqual({
      project_id: "p1", run_id: "r1", direction_id: "d1", storyboard_id: "s1", plan_id: "pl1", shot_id: "SH1",
      video_key: "v1", approver_name: "Owner Kim",
    });
  });

  it("relays a refusal with its code and status", async () => {
    backendReturns({ detail: { code: "clip_changed", message: "The clip changed after you listened to it" } }, 409);
    const res = await POST(post());
    expect(res.status).toBe(409);
    expect(await res.json()).toEqual({
      error: "The clip changed after you listened to it", code: "clip_changed", errors: [], repairs: {},
    });
  });
});
