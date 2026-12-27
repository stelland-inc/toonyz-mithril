import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockGetCurrentSession() }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({}) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { POST as preview } from "./preview/route";
import { POST as start } from "./start/route";
import { POST as decide } from "./decision/route";
import { matchPaidRequest } from "@/lib/paid/paidActions";

const post = (body: unknown) => new NextRequest("http://localhost/x", { method: "POST", body: JSON.stringify(body) });
const IDS = { projectId: "p1", runId: "r1", directionId: "d1" };
const SENT = { project_id: "p1", run_id: "r1", direction_id: "d1" };
const URL = "/api/rc3-approvals/direction/scene-restaging";

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
  mockGetCurrentSession.mockReset();
  mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c", role: "user" });
  mockFetch.mockReset();
  mockFetch.mockResolvedValue({ ok: true, status: 200, text: async () => JSON.stringify({ questions: [] }) });
  vi.stubGlobal("fetch", mockFetch);
});

describe("Stage 4B scene restaging proxies", () => {
  it("are closed without a session", async () => {
    mockGetCurrentSession.mockResolvedValue(null);
    for (const route of [preview, start, decide]) expect((await route(post(IDS))).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it.each([
    ["preview", preview, { ...IDS, sceneId: "S1", part: "direction", extra: 1 }, { ...SENT, scene_id: "S1", part: "direction" }],
    ["start", start, { ...IDS, sceneId: "S1", basis: { a: 1 }, maxUsd: 0.57, estimateUsd: 0.3 }, { ...SENT, scene_id: "S1", basis: { a: 1 }, max_usd: 0.57 }],
    ["decision", decide, { ...IDS, restagingId: "a1", action: "undo", by: "x" }, { ...SENT, restaging_id: "a1", action: "undo" }],
  ])("%s forwards only what the server takes", async (name, route, body, sent) => {
    expect(await (await route(post(body))).json()).toEqual({ questions: [] });
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toContain(`/api/v1/rc3-approvals/direction/scene-restaging/${name}`);
    expect(JSON.parse(init.body)).toEqual(sent);
  });

  it("asks before the start only, with the price the server gave", () => {
    const body = JSON.stringify({ ...IDS, sceneId: "S1", maxUsd: 0.57, estimateUsd: 0.3 });
    expect(matchPaidRequest(`${URL}/start`, "POST", body)).toMatchObject({ kind: "scene_restage", estimateUsd: 0.3, estimateMaxUsd: 0.57, projectId: "p1" });
    const words = JSON.stringify({ ...IDS, sceneId: "S1", part: "direction", maxUsd: 0.62, estimateUsd: 0.2 });
    expect(matchPaidRequest(`${URL}/start`, "POST", words)).toMatchObject({ kind: "direction_rewrite", estimateUsd: 0.2, estimateMaxUsd: 0.62 });
    expect(matchPaidRequest(`${URL}/preview`, "POST", body)).toBeNull();
    expect(matchPaidRequest(`${URL}/decision`, "POST", body)).toBeNull();
  });
});
