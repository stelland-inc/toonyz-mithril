import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

/**
 * Story setup's text uploads. Audit N6: a loaded project file's prepared text gets a new address per load, like a
 * prepared story's text gets one per job, so no kept copy of an earlier text is ever served for it. The applied story
 * and the draft keep their fixed addresses (unchanged).
 */
const mockSend = vi.fn();
const mockSession = vi.fn();
const mockCanWrite = vi.fn();
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("@/utils/s3", () => ({ s3Client: { send: (cmd: unknown) => mockSend(cmd) } }));
vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockSession() }));
vi.mock("@/lib/projectAccess", () => ({ canWriteProject: (user: unknown, projectId: unknown) => mockCanWrite(user, projectId) }));
const OWNER = { userId: "u1", role: "user" };

async function post(body: Record<string, unknown>) {
  vi.stubEnv("NEXT_PUBLIC_AWS_BUCKET_NAME", "test-bucket");
  vi.stubEnv("NEXT_PUBLIC_PICTURES_S3", "cdn.example.net");
  vi.resetModules();
  const { POST } = await import("./route");
  const response = await POST(
    new NextRequest("http://localhost/api/mithril/s3/text", { method: "POST", body: JSON.stringify(body) })
  );
  return { status: response.status, data: await response.json() };
}
const written = (call: number) => (mockSend.mock.calls[call][0] as { input: { Key: string; Body: string } }).input;

beforeEach(() => {
  mockSend.mockReset();
  mockSend.mockResolvedValue({});
  mockSession.mockReset();
  mockSession.mockResolvedValue(OWNER); // the project's owner, signed in
  mockCanWrite.mockReset();
  mockCanWrite.mockResolvedValue(true);
});

describe("POST /api/mithril/s3/text", () => {
  it("a loaded file's prepared text: a new folder per load, and the key is returned", async () => {
    const first = await post({ projectId: "p1", text: "prepared A", textType: "id-converter-prepared" });
    const second = await post({ projectId: "p1", text: "prepared B", textType: "id-converter-prepared" });

    expect(first.status).toBe(200);
    expect(first.data.key).toMatch(/^mithril\/p1\/id-converter\/file-[0-9a-f-]{36}\/converted\.txt$/);
    expect(first.data.url).toBe(`https://cdn.example.net/${first.data.key}`);
    expect(second.data.key).not.toBe(first.data.key);
    expect(written(0)).toMatchObject({ Key: first.data.key, Body: "prepared A" });
    expect(written(1)).toMatchObject({ Key: second.data.key, Body: "prepared B" });
  });

  it.each([
    ["id-converter", "mithril/p1/id-converter/source.txt"],
    ["id-converter-pending", "mithril/p1/id-converter/pending.txt"],
    [undefined, "mithril/p1/id-converter/source.txt"],
  ])("%s keeps its fixed address", async (textType, key) => {
    const { status, data } = await post({ projectId: "p1", text: "story", ...(textType ? { textType } : {}) });
    expect(status).toBe(200);
    expect(data).toEqual({ success: true, url: `https://cdn.example.net/${key}`, key });
    expect(written(0).Key).toBe(key);
  });

  it("a failed upload is an error, with no address", async () => {
    mockSend.mockRejectedValue(new Error("AccessDenied"));
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { status, data } = await post({ projectId: "p1", text: "prepared", textType: "id-converter-prepared" });
    expect(status).toBe(500);
    expect(data).toMatchObject({ success: false, url: "" });
  });

  // M1 U3 (security): the story's originals a conversion reads are written for the project's owner (or an admin) only.
  it("without a session nothing is written", async () => {
    mockSession.mockResolvedValue(null);
    const { status, data } = await post({ projectId: "p1", text: "story" });
    expect(status).toBe(401);
    expect(data).toMatchObject({ success: false, url: "" });
    expect(mockSend).not.toHaveBeenCalled();
  });

  it.each(["id-converter", "id-converter-pending", "id-converter-prepared", "id-converter-chapter", "dataset-d1"])(
    "another user's project is refused for %s, and nothing is written",
    async (textType) => {
      mockSession.mockResolvedValue({ userId: "u2", role: "user" });
      mockCanWrite.mockResolvedValue(false);
      const { status, data } = await post({ projectId: "p1", text: "story", textType, fileId: "f1", partIndex: 0 });
      expect(status).toBe(403);
      expect(data).toMatchObject({ success: false, url: "" });
      expect(mockCanWrite).toHaveBeenCalledWith({ userId: "u2", role: "user" }, "p1");
      expect(mockSend).not.toHaveBeenCalled();
    }
  );

  it("the access check is about the project the key is made for", async () => {
    await post({ projectId: "victim", text: "story" });
    expect(mockCanWrite).toHaveBeenCalledWith(OWNER, "victim");
    expect(written(0).Key).toBe("mithril/victim/id-converter/source.txt");
  });
});

