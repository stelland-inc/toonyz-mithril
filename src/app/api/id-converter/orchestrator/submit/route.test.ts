import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

/**
 * M1 U3 (security): the conversion submit forwards who is asking. The backend lets only the project's owner or an
 * admin start a conversion, so the session's user and role go with every request; the browser's body names neither.
 */
const mockSession = vi.fn();
const mockFetch = vi.fn();
vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockSession() }));
vi.mock("@/lib/observability/correlation", () => ({ correlationHeaders: () => ({ "X-Correlation-Id": "c1" }) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

async function submit(body: Record<string, unknown>) {
  vi.resetModules();
  const { POST } = await import("./route");
  const response = await POST(
    new NextRequest("http://localhost/api/id-converter/orchestrator/submit", { method: "POST", body: JSON.stringify(body) })
  );
  return { status: response.status, data: await response.json() };
}
const sent = () => mockFetch.mock.calls[0] as [string, { headers: Record<string, string>; body: string }];

beforeEach(() => {
  mockSession.mockReset();
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
  mockFetch.mockResolvedValue(
    new Response(JSON.stringify({ job_id: "j1", status: "pending", created_at: "2026-11-26T00:00:00Z" }), { status: 200 })
  );
});

describe("POST /api/id-converter/orchestrator/submit", () => {
  it.each([["admin"], ["user"]])("the session's user and role (%s) go to the backend", async (role) => {
    mockSession.mockResolvedValue({ userId: "u1", email: "a@b.c", role });
    const { status } = await submit({
      jobType: "batch", projectId: "p1", glossary: [], sourceKey: "mithril/p1/id-converter/source.txt",
      userId: "someone-else", role: "admin", // never read from the body
    });
    expect(status).toBe(200);
    const [url, init] = sent();
    expect(url).toBe("http://mock-backend/api/v1/id-converter-jobs/submit-batch");
    expect(init.headers).toMatchObject({ "X-User-Id": "u1", "X-User-Role": role, "X-Internal-Secret": "test-secret" });
    expect(JSON.parse(init.body)).toMatchObject({ project_id: "p1", source_key: "mithril/p1/id-converter/source.txt" });
  });

  it("a session without a role sends an empty one, never the body's", async () => {
    mockSession.mockResolvedValue({ userId: "u1", email: "" });
    await submit({ jobType: "glossary", projectId: "p1", sourceKey: "mithril/p1/id-converter/source.txt", role: "admin" });
    expect(sent()[1].headers["X-User-Role"]).toBe("");
  });

  it("the backend's refusal reaches the page", async () => {
    mockSession.mockResolvedValue({ userId: "u2", email: "", role: "user" });
    mockFetch.mockResolvedValue(new Response(JSON.stringify({ detail: { code: "forbidden" } }), { status: 403 }));
    const { status } = await submit({ jobType: "batch", projectId: "p1", glossary: [], sourceKey: "mithril/p1/id-converter/source.txt" });
    expect(status).toBe(403);
  });

  it("without a session nothing is sent", async () => {
    mockSession.mockResolvedValue(null);
    expect((await submit({ jobType: "batch", projectId: "p1", glossary: [] })).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();
  });
});
