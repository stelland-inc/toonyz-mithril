import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockGetCurrentSession() }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({}) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { POST as read } from "./route";
import { POST as decide } from "./decision/route";

const post = (body: unknown) => new NextRequest("http://localhost/x", { method: "POST", body: JSON.stringify(body) });
const backendReturns = (data: unknown, status = 200) =>
  mockFetch.mockResolvedValue({ ok: status < 400, status, text: async () => JSON.stringify(data) });
const IDS = { projectId: "p1", runId: "r1", directionId: "d1" };

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
  mockGetCurrentSession.mockReset();
  mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c", role: "user" });
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

describe("Stage 4A position review proxies", () => {
  it("are closed without a session", async () => {
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await read(post(IDS))).status).toBe(401);
    expect((await decide(post(IDS))).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("read the whole review", async () => {
    backendReturns({ questions: [], holding: 0 });
    expect(await (await read(post({ ...IDS, extra: 1 }))).json()).toEqual({ questions: [], holding: 0 });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toMatch(/\/api\/v1\/rc3-approvals\/direction\/position-review$/);
    expect(JSON.parse(init.body)).toEqual({ project_id: "p1", run_id: "r1", direction_id: "d1" });
  });

  it("send an answer as the page gave it, and pass a refusal on", async () => {
    backendReturns({ detail: { code: "question_changed", message: "m", errors: [] } }, 409);
    const place = { zone: "z1", doorway: null, label: "By the bed" };
    const answer = { ...IDS, directionDigest: "dg", questionId: "q", basis: "b", choice: "value", value: place, target: "staging" };
    const response = await decide(post({ ...answer, by: "somebody else" }));
    expect(response.status).toBe(409);
    expect((await response.json()).code).toBe("question_changed");
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toMatch(/\/position-review\/decision$/);
    expect(JSON.parse(init.body)).toEqual({
      project_id: "p1", run_id: "r1", direction_id: "d1", direction_digest: "dg", question_id: "q", basis: "b", choice: "value",
      value: place, words: "", target: "staging", supersedes: null,
    });
  });
});
