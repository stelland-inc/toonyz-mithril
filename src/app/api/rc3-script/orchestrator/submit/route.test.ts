import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

/** The Script submit proxy. Audit N3: a refusal's reason (`X-Rc3-Refusal`) reaches the page as `code`. */
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("../rc3Session", () => ({ requireRc3Session: async () => ({ session: { userId: "u1", email: "" } }) }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({}) }));

const backend = vi.fn();

async function submit(extra: Record<string, unknown> = {}) {
  vi.stubGlobal("fetch", backend);
  const { POST } = await import("./route");
  const response = await POST(
    new NextRequest("http://localhost/api/rc3-script/orchestrator/submit", {
      method: "POST",
      body: JSON.stringify({ projectId: "p1", text: "본문", brief: {}, sourceRevision: "rev-2", ...extra }),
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

  it("forwards the page's conversion as conversion_job_id, and null when there is none (H-1)", async () => {
    const accepted = () => new Response(JSON.stringify({ job_id: "j1", status: "pending" }), { status: 200 });
    backend.mockImplementation(async () => accepted());
    await submit({ conversionJobId: "conv-7" });
    await submit();
    await submit({ conversionJobId: null });
    const sent = backend.mock.calls.map((call) => JSON.parse(call[1].body));
    expect(sent[0]).toMatchObject({ project_id: "p1", text: "본문", source_revision: "rev-2", conversion_job_id: "conv-7" });
    expect(sent[1].conversion_job_id).toBeNull();
    expect(sent[2].conversion_job_id).toBeNull();
    expect(Object.keys(sent[0]).filter((key) => key.includes("digest") || key.includes("provenance"))).toEqual([]);
  });
});
