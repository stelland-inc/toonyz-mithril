import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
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

  describe("never a file URI (SR-6)", () => {
    // The glossary prompt reads a job's file URI instead of its text, and the backend's source check cannot check a
    // URI. So this route never forwards one, and logs the drop without the URI's value.
    const FILE_URI = "https://generativelanguage.googleapis.com/v1beta/files/not-this-projects-file";
    let warn: ReturnType<typeof vi.spyOn>;
    beforeEach(() => {
      warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    });
    afterEach(() => warn.mockRestore());

    /** The drop's log: exactly one call with one string, no line break; the JSON at its end names who asked. */
    const loggedLine = () => {
      expect(warn).toHaveBeenCalledTimes(1);
      const args = warn.mock.calls[0];
      expect(args).toHaveLength(1);
      const line = args[0] as string;
      expect(typeof line).toBe("string");
      expect(line).not.toMatch(/[\r\n]/);
      expect(line).toContain("fileUri dropped");
      return { line, who: JSON.parse(line.slice(line.indexOf("{"))) };
    };

    it.each([
      [FILE_URI],
      ["gs://bucket/other.txt"],
      [""],
      [{ uri: FILE_URI }],
    ])("a glossary job's fileUri (%j) is dropped, logged without its value, and the job still goes", async (fileUri) => {
      mockSession.mockResolvedValue({ userId: "u1", email: "", role: "user" });
      const { status, data } = await submit({
        jobType: "glossary", projectId: "p1", sourceKey: "mithril/p1/id-converter/source.txt", fileUri,
      });
      expect(status).toBe(200);
      expect(data.jobId).toBe("j1");
      const payload = JSON.parse(sent()[1].body);
      expect(payload).not.toHaveProperty("file_uri");
      expect(payload).toMatchObject({ project_id: "p1", source_key: "mithril/p1/id-converter/source.txt" });
      expect(sent()[1].body).not.toContain("not-this-projects-file");
      expect(loggedLine().who).toEqual({ userId: "u1", projectId: "p1" });
      expect(JSON.stringify(warn.mock.calls)).not.toContain("not-this-projects-file");
      expect(JSON.stringify(warn.mock.calls)).not.toContain("gs://");
    });

    it("a batch job carrying a fileUri forwards none either, and the drop is logged", async () => {
      mockSession.mockResolvedValue({ userId: "u1", email: "", role: "user" });
      await submit({ jobType: "batch", projectId: "p1", glossary: [], sourceKey: "mithril/p1/id-converter/source.txt", fileUri: FILE_URI });
      expect(JSON.parse(sent()[1].body)).not.toHaveProperty("file_uri");
      loggedLine();
    });

    it.each([[undefined], [null]])("without a fileUri (%j) nothing is logged", async (fileUri) => {
      mockSession.mockResolvedValue({ userId: "u1", email: "", role: "user" });
      await submit({ jobType: "glossary", projectId: "p1", sourceKey: "mithril/p1/id-converter/source.txt", fileUri });
      expect(JSON.parse(sent()[1].body)).not.toHaveProperty("file_uri");
      expect(warn).not.toHaveBeenCalled();
    });

    it("a projectId that is no string is logged by its type, never its content", async () => {
      mockSession.mockResolvedValue({ userId: "u1", email: "", role: "user" });
      await submit({ jobType: "glossary", projectId: { evil: "x".repeat(500) }, sourceKey: "k", fileUri: FILE_URI });
      expect(loggedLine().who).toEqual({ userId: "u1", projectId: "object" });
    });

    it("a long projectId is logged cut to 128 characters", async () => {
      mockSession.mockResolvedValue({ userId: "u1", email: "", role: "user" });
      await submit({ jobType: "glossary", projectId: "p".repeat(500), sourceKey: "k", fileUri: FILE_URI });
      expect(loggedLine().who).toEqual({ userId: "u1", projectId: "p".repeat(128) });
    });

    it("realistic IDs and a projectId with line breaks still give one line", async () => {
      mockSession.mockResolvedValue({ userId: "a".repeat(28), email: "", role: "user" });
      await submit({ jobType: "glossary", projectId: "p".repeat(20), sourceKey: "k", fileUri: FILE_URI });
      expect(loggedLine().who).toEqual({ userId: "a".repeat(28), projectId: "p".repeat(20) });
      warn.mockClear();
      mockFetch.mockClear();
      await submit({ jobType: "glossary", projectId: "p1\nFORGED LOG LINE\r", sourceKey: "k", fileUri: FILE_URI });
      expect(loggedLine().who).toEqual({ userId: "a".repeat(28), projectId: "p1\nFORGED LOG LINE\r" });
    });

    it("without a session the fileUri is never read or logged", async () => {
      mockSession.mockResolvedValue(null);
      expect((await submit({ jobType: "glossary", projectId: "p1", fileUri: FILE_URI })).status).toBe(401);
      expect(mockFetch).not.toHaveBeenCalled();
      expect(warn).not.toHaveBeenCalled();
    });
  });

  it("without a session nothing is sent", async () => {
    mockSession.mockResolvedValue(null);
    expect((await submit({ jobType: "batch", projectId: "p1", glossary: [] })).status).toBe(401);
    expect(mockFetch).not.toHaveBeenCalled();
  });
});
