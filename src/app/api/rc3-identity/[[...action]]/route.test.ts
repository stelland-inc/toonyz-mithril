import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

/** The identity proxy (Step 3 M0, S3-005, fix pass 5): a record save carries the form's version; a refusal's code reaches the page. */
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("../../rc3-script/orchestrator/rc3Session", () => ({
  requireRc3Session: async () => ({ session: { userId: "u1", email: "" } }),
}));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({}) }));

const backend = vi.fn();

async function saveRecord(body: Record<string, unknown>) {
  vi.stubGlobal("fetch", backend);
  const { PUT } = await import("./route");
  const response = await PUT(
    new NextRequest("http://localhost/api/rc3-identity/record", { method: "PUT", body: JSON.stringify(body) }),
    { params: Promise.resolve({ action: ["record"] }) }
  );
  return { status: response.status, data: await response.json() };
}

const form = { projectId: "p1", entityId: "C_A", inheritsFrom: "C_B", ageNote: "30", constraints: [] };

beforeEach(() => {
  backend.mockReset();
  vi.unstubAllGlobals();
});

describe("PUT /api/rc3-identity/record", () => {
  it("passes the version the form started from as base_version, and none when the page sends none", async () => {
    backend.mockImplementation(async () => new Response(JSON.stringify({ record: { version: 4 } }), { status: 200 }));
    expect(await saveRecord({ ...form, baseVersion: 3 })).toEqual({ status: 200, data: { record: { version: 4 } } });
    expect(JSON.parse(backend.mock.calls[0][1].body)).toEqual({
      project_id: "p1",
      entity_id: "C_A",
      inherits_from: "C_B",
      age_note: "30",
      constraints: [],
      editor_name: "",
      base_version: 3,
    });
    await saveRecord(form);
    expect(JSON.parse(backend.mock.calls[1][1].body).base_version).toBeNull();
    await saveRecord({ ...form, baseVersion: 0 });
    expect(JSON.parse(backend.mock.calls[2][1].body).base_version).toBe(0);
  });

  it("relays a refusal's code and message (a form older than the stored record; a loop)", async () => {
    backend.mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: { code: "record_changed", message: "RECORD_CHANGED" } }), { status: 409 })
    );
    expect(await saveRecord({ ...form, baseVersion: 1 })).toEqual({
      status: 409,
      data: { error: "RECORD_CHANGED", code: "record_changed" },
    });
    backend.mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: { code: "invalid_record", message: "INHERITS_FROM_LOOP" } }), { status: 422 })
    );
    expect(await saveRecord({ ...form, baseVersion: 1 })).toEqual({
      status: 422,
      data: { error: "INHERITS_FROM_LOOP", code: "invalid_record" },
    });
  });

  it("gives the page the busy refusal with its code (503)", async () => {
    backend.mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: { code: "record_busy", message: "RECORD_BUSY" } }), { status: 503 })
    );
    expect(await saveRecord({ ...form, baseVersion: 1 })).toEqual({
      status: 503,
      data: { error: "RECORD_BUSY", code: "record_busy" },
    });
  });
});

describe("GET /api/rc3-identity (CC-12)", () => {
  it.each([
    ["with a run", "?projectId=p1&runId=run00001", "project_id=p1&run_id=run00001"],
    ["without one", "?projectId=p1", "project_id=p1"],
  ])("forwards the page's run %s", async (_name, query, sent) => {
    vi.stubGlobal("fetch", backend);
    backend.mockResolvedValue(new Response(JSON.stringify({ rows: [], records: {}, findings: [] }), { status: 200 }));
    const { GET } = await import("./route");
    const response = await GET(new NextRequest(`http://localhost/api/rc3-identity${query}`));
    expect(response.status).toBe(200);
    expect(String(backend.mock.calls[0][0])).toMatch(new RegExp(`/api/v1/rc3-identity\\?${sent}$`));
  });
});
