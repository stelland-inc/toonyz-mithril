import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockGetCurrentSession() }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({ "X-Correlation-Id": "c1" }) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { POST } from "./route";
import { POST as approveDirection } from "../route";

const post = (body: unknown, path = "direction/state-review") =>
  new NextRequest(`http://localhost/api/rc3-approvals/${path}`, { method: "POST", body: JSON.stringify(body) });

function backendReturns(data: unknown, status = 200) {
  mockFetch.mockResolvedValue({ ok: status < 400, status, text: async () => JSON.stringify(data) });
}

const ANSWER = {
  projectId: "p1",
  runId: "r1",
  directionId: "d1",
  directionDigest: "dg",
  sceneId: "S02",
  itemId: "i1",
  answer: "keep_inherited",
  reason: "the phone stays on the nightstand",
  supersedes: null,
};

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
  mockGetCurrentSession.mockReset();
  mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c", role: "user" });
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

describe("RC4 E4a state-review answer proxy", () => {
  it("is closed without RC3 and without a session", async () => {
    vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "false");
    expect((await POST(post(ANSWER))).status).toBe(404);
    vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await POST(post(ANSWER))).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("sends the answer snake_cased to the owner-only route, with the session's identity", async () => {
    backendReturns({ answer: { answerId: "a1" }, item: {}, sceneStatus: "accepted", checkErrors: [] });
    await POST(post({ ...ANSWER, supersedes: "a0", extra: "dropped" }));
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toMatch(/\/api\/v1\/rc3-approvals\/direction\/state-review$/);
    expect(init.method).toBe("POST");
    expect(init.headers["X-User-Id"]).toBe("u1");
    expect(JSON.parse(init.body)).toEqual({
      project_id: "p1",
      run_id: "r1",
      direction_id: "d1",
      direction_digest: "dg",
      scene_id: "S02",
      item_id: "i1",
      answer: "keep_inherited",
      reason: "the phone stays on the nightstand",
      supersedes: "a0",
    });
  });

  it("returns the backend's whole response", async () => {
    const body = {
      answer: { answerId: "a1" },
      item: { id: "i1" },
      sceneStatus: "accepted",
      checkErrors: [],
      stateValidationSummary: { status: "accepted", reviewScenes: [] },
      changedScenes: ["S02", "S03"],
      newItems: [],
      staleAnswers: [],
    };
    backendReturns(body);
    const res = await POST(post(ANSWER));
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual(body);
  });

  it("passes a refusal through with its status and code", async () => {
    backendReturns({ detail: { code: "state_mismatch", message: "the item changed", errors: [] } }, 409);
    const res = await POST(post(ANSWER));
    expect(res.status).toBe(409);
    expect(await res.json()).toMatchObject({ code: "state_mismatch", error: "the item changed" });
  });

  it("leaves the direction approval's answer as it was: only the approval", async () => {
    backendReturns({ approval: { by: "u1" }, other: "never relayed" });
    const res = await approveDirection(post({ projectId: "p1", runId: "r1", directionId: "d1", directionDigest: "dg" }, "direction"));
    expect(await res.json()).toEqual({ approval: { by: "u1" } });
  });
});
