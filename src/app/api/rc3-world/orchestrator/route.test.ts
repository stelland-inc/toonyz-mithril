import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockGetCurrentSession = vi.fn();
const mockFetch = vi.fn();

vi.mock("@/lib/mithrilAuth", () => ({
  getCurrentSession: () => mockGetCurrentSession(),
}));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({}) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

import { POST } from "./route";

function post(body: unknown) {
  return new NextRequest("http://localhost/api/rc3-world/orchestrator", { method: "POST", body: JSON.stringify(body) });
}

function backendReturns(data: unknown, ok = true, statusCode = 200) {
  mockFetch.mockResolvedValue({ ok, status: statusCode, text: async () => JSON.stringify(data) });
}

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_RC3_ENABLED", "true");
  mockGetCurrentSession.mockReset();
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

describe("RC3 story world proxy (W1)", () => {
  it("needs a session and a known action", async () => {
    mockGetCurrentSession.mockResolvedValue(null);
    expect((await POST(post({ action: "episodes", projectId: "p" }))).status).toBe(401);
    mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c", displayName: "PD Kim" });
    expect((await POST(post({ action: "rename", projectId: "p" }))).status).toBe(400);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("forwards each action with the session's name and a null timeline as is", async () => {
    mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c", displayName: "PD Kim" });
    backendReturns({ sceneId: "S01", timeline: null });
    const res = await POST(post({ action: "timeline", projectId: "p", runId: "r", sceneId: "S01", timeline: null }));
    expect(res.status).toBe(200);
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toMatch(/\/api\/v1\/rc3-world\/timeline$/);
    expect(JSON.parse(init.body)).toEqual({
      project_id: "p", run_id: "r", scene_id: "S01", timeline: null, editor_name: "PD Kim",
    });
    expect(init.headers["X-User-Id"]).toBe("u1");

    backendReturns({ seriesId: "s", episodes: [], problems: [] });
    await POST(post({ action: "order", projectId: "p", order: ["a", "b"] }));
    expect(mockFetch.mock.calls[1][0]).toMatch(/\/api\/v1\/rc3-world\/episodes\/order$/);
    expect(JSON.parse(mockFetch.mock.calls[1][1].body).order).toEqual(["a", "b"]);
  });

  it("passes a refusal's code through", async () => {
    mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c" });
    backendReturns({ detail: { code: "no_series", message: "The project is not in a series" } }, false, 409);
    const res = await POST(post({ action: "episodes", projectId: "p" }));
    expect(res.status).toBe(409);
    expect(await res.json()).toEqual({ error: "The project is not in a series", code: "no_series" });
  });

  it("sends an identity decision as the backend's action (W2)", async () => {
    mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c" });
    backendReturns({ seriesId: "s" });
    await POST(post({ action: "entityDecision", projectId: "p", decision: "link", kind: "C", name: "a", canonical: "b" }));
    const [url, init] = mockFetch.mock.calls[0];
    expect(url).toMatch(/\/api\/v1\/rc3-world\/entities\/decision$/);
    expect(JSON.parse(init.body)).toMatchObject({ project_id: "p", action: "link", kind: "C", name: "a", canonical: "b" });
  });

  it("forwards a ledger decision with its fields (W3)", async () => {
    mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c" });
    backendReturns({ entryId: "e1" });
    await POST(post({ action: "ledger", projectId: "p", decision: "add", entityId: "L_FOREST", attribute: "place_condition",
      value: "burned", sceneId: "S08", sourceRefs: ["P0093"], permanence: "permanent" }));
    await POST(post({ action: "ledger", projectId: "p", decision: "end", entryId: "e1", untilSceneId: "S09" }));
    expect(mockFetch.mock.calls[0][0]).toMatch(/\/api\/v1\/rc3-world\/ledger$/);
    expect(JSON.parse(mockFetch.mock.calls[0][1].body)).toMatchObject({
      action: "add", entity_id: "L_FOREST", attribute: "place_condition", value: "burned", scene_id: "S08",
      source_refs: ["P0093"], permanence: "permanent",
    });
    expect(JSON.parse(mockFetch.mock.calls[1][1].body)).toMatchObject({ action: "end", entry_id: "e1", until_scene_id: "S09" });
  });

  it("forwards a state sheet action with its ids (W4)", async () => {
    mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c" });
    backendReturns({ sheetId: "s1" });
    await POST(post({ action: "stateSheets", projectId: "p", runId: "r", directionId: "d", decision: "draw",
      assetId: "CHAR:P1", stateKey: "k1" }));
    expect(mockFetch.mock.calls[0][0]).toMatch(/\/api\/v1\/rc3-world\/state-sheets$/);
    expect(JSON.parse(mockFetch.mock.calls[0][1].body)).toMatchObject({
      project_id: "p", run_id: "r", direction_id: "d", action: "draw", asset_id: "CHAR:P1", state_key: "k1",
    });
  });

  it("forwards an ability action with its profile (W7)", async () => {
    mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c" });
    backendReturns({ abilityId: "abl_fire" });
    await POST(post({ action: "abilities", projectId: "p", decision: "save", abilityId: "abl_fire",
      profile: { ownerName: "N", name: "fire" } }));
    expect(mockFetch.mock.calls[0][0]).toMatch(/\/api\/v1\/rc3-world\/abilities$/);
    expect(JSON.parse(mockFetch.mock.calls[0][1].body)).toMatchObject({
      action: "save", ability_id: "abl_fire", profile: { ownerName: "N", name: "fire" },
    });
  });

  it("forwards relationship and identity state actions (W8)", async () => {
    mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c" });
    backendReturns({});
    await POST(post({ action: "relationships", projectId: "p", decision: "approve", relationshipId: "rel_1" }));
    await POST(post({ action: "identityStates", projectId: "p", decision: "retire", stateId: "ids_1" }));
    expect(mockFetch.mock.calls[0][0]).toMatch(/\/api\/v1\/rc3-world\/relationships$/);
    expect(JSON.parse(mockFetch.mock.calls[0][1].body)).toMatchObject({ action: "approve", relationship_id: "rel_1" });
    expect(mockFetch.mock.calls[1][0]).toMatch(/\/api\/v1\/rc3-world\/identity-states$/);
    expect(JSON.parse(mockFetch.mock.calls[1][1].body)).toMatchObject({ action: "retire", state_id: "ids_1" });
  });

  it("forwards a background view action with its view (rc3-one-background-for-every-zone)", async () => {
    mockGetCurrentSession.mockResolvedValue({ userId: "u1", email: "a@b.c" });
    backendReturns({ name: "hallway" });
    await POST(post({ action: "backgroundViews", projectId: "p", decision: "draw", backgroundId: "bg1",
      viewName: "hallway", description: "The hallway outside the apartment door" }));
    expect(mockFetch.mock.calls[0][0]).toMatch(/\/api\/v1\/rc3-world\/background-views$/);
    expect(JSON.parse(mockFetch.mock.calls[0][1].body)).toMatchObject({
      project_id: "p", action: "draw", background_id: "bg1", view_name: "hallway",
      description: "The hallway outside the apartment door",
    });
  });
});
