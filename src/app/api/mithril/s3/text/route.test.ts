import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

/**
 * Story setup's text uploads. Audit N6: a loaded project file's prepared text gets a new address per load, like a
 * prepared story's text gets one per job, so no kept copy of an earlier text is ever served for it. The applied story
 * and the draft keep their fixed addresses (unchanged).
 */
const mockSend = vi.fn();
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("@/utils/s3", () => ({ s3Client: { send: (cmd: unknown) => mockSend(cmd) } }));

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
});
