import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

/** The Script submit proxy. Audit N3: a refusal's reason (`X-Rc3-Refusal`) reaches the page as `code`. */
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("../rc3Session", () => ({ requireRc3Session: async () => ({ session: { userId: "u1", email: "" } }) }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({}) }));

const backend = vi.fn();

async function submit() {
  vi.stubGlobal("fetch", backend);
  const { POST } = await import("./route");
  const response = await POST(
    new NextRequest("http://localhost/api/rc3-script/orchestrator/submit", {
      method: "POST",
      body: JSON.stringify({ projectId: "p1", text: "본문", brief: {}, sourceRevision: "rev-2" }),
    })
  );
  return { status: response.status, data: await response.json() };
}

beforeEach(() => {
  backend.mockReset();
  vi.unstubAllGlobals();
});

describe("POST /api/rc3-script/orchestrator/submit", () => {
  it("passes a refusal's reason on as `code`, with the backend's message", async () => {
    backend.mockResolvedValue(
      new Response(JSON.stringify({ detail: "The new story is still being prepared." }), {
        status: 409,
        headers: { "X-Rc3-Refusal": "source_preparing" },
      })
    );
    expect(await submit()).toEqual({
      status: 409,
      data: { error: "The new story is still being prepared.", code: "source_preparing" },
    });
  });

  it("a refusal without a reason is passed on as before", async () => {
    backend.mockResolvedValue(new Response(JSON.stringify({ detail: "No source text provided" }), { status: 400 }));
    expect(await submit()).toEqual({ status: 400, data: { error: "No source text provided" } });
  });

  it("a submitted job is answered as before", async () => {
    backend.mockResolvedValue(
      new Response(JSON.stringify({ job_id: "j1", status: "pending", created_at: "now" }), { status: 200 })
    );
    expect(await submit()).toEqual({ status: 200, data: { jobId: "j1", status: "pending", createdAt: "now" } });
    expect(JSON.parse(backend.mock.calls[0][1].body)).toMatchObject({ project_id: "p1", source_revision: "rev-2" });
  });
});
