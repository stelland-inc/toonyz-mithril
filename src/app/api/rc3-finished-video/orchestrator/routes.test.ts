import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockGetCurrentSession() }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({}) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { POST as submit } from "./submit/route";
import { PUT as cuts } from "./cuts/route";

const IDS = { projectId: "p1", runId: "run1", directionId: "dir1" };
const req = (method: string, body: unknown) =>
  new NextRequest("http://localhost/x", { method, body: JSON.stringify(body) });
const backendReturns = (data: unknown, status = 200) =>
  mockFetch.mockResolvedValue({ ok: status < 400, status, text: async () => JSON.stringify(data) });
const sent = () => JSON.parse(mockFetch.mock.calls[0][1].body);

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
  mockGetCurrentSession.mockReset().mockResolvedValue({ userId: "u1", email: "a@b.c", role: "user" });
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

describe("RC3 finished video proxies", () => {
  it("answer 401 without a session", async () => {
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await submit(req("POST", IDS))).status).toBe(401);
    expect((await cuts(req("PUT", IDS))).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("submit sends the backend's field names", async () => {
    backendReturns({ job_id: "j1", status: "pending", created_at: "now" });
    const response = await submit(req("POST", { ...IDS, s3VideoUrl: "https://cdn/v.mp4" }));
    expect(await response.json()).toEqual({ jobId: "j1", status: "pending", createdAt: "now" });
    expect(sent()).toEqual({ project_id: "p1", run_id: "run1", direction_id: "dir1", s3_video_url: "https://cdn/v.mp4" });
  });

  it("cuts sends a PUT and leaves absent picks out", async () => {
    backendReturns({ finishedVideo: {} });
    const response = await cuts(req("PUT", { ...IDS, jobId: "j1", cuts: [1.5], guessedCuts: [] }));
    expect(response.status).toBe(200);
    expect(mockFetch.mock.calls[0][1].method).toBe("PUT");
    expect(sent()).toEqual({ project_id: "p1", run_id: "run1", direction_id: "dir1", job_id: "j1", cuts: [1.5], guessed_cuts: [] });
  });

  it("passes on the backend's refusal", async () => {
    backendReturns({ detail: { code: "video_replaced", message: "The video was replaced." } }, 409);
    const response = await cuts(req("PUT", { ...IDS, jobId: "old", cuts: [] }));
    expect(response.status).toBe(409);
    expect(await response.json()).toMatchObject({ code: "video_replaced", error: "The video was replaced." });
  });
});
