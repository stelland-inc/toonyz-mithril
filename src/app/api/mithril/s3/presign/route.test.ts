import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

/**
 * M1 U3 (security): the presigned upload. A browser may get a URL only for the keys its own callers use, and a
 * project's only as the project's owner or an admin; never for the files the server writes for itself (a conversion's
 * chunks and tag reports) or a story's original.
 */
const mockSession = vi.fn();
const mockCanWrite = vi.fn();
const mockSign = vi.fn();
const mockSend = vi.fn();
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("@/utils/s3", () => ({ s3Client: { send: (cmd: unknown) => mockSend(cmd) } }));
vi.mock("@aws-sdk/s3-request-presigner", () => ({ getSignedUrl: (...args: unknown[]) => mockSign(...args) }));
vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockSession() }));
vi.mock("@/lib/projectAccess", () => ({ canWriteProject: (user: unknown, projectId: unknown) => mockCanWrite(user, projectId) }));

const OWNER = { userId: "u1", role: "user" };
const CHUNK = "mithril/p1/id-converter/0b8e5c1e-1111-4222-8333-944455556666/chunk-0000.txt";
const REPORT = "mithril/p1/id-converter/0b8e5c1e-1111-4222-8333-944455556666/chunk-0000.tags.json";

async function call(method: "POST" | "DELETE", body: Record<string, unknown>) {
  vi.stubEnv("NEXT_PUBLIC_AWS_BUCKET_NAME", "test-bucket");
  vi.stubEnv("NEXT_PUBLIC_PICTURES_S3", "cdn.example.net");
  vi.resetModules();
  const route = await import("./route");
  const response = await route[method](
    new NextRequest("http://localhost/api/mithril/s3/presign", { method, body: JSON.stringify(body) })
  );
  return { status: response.status, data: await response.json() };
}
const signedKey = (call: number) => (mockSign.mock.calls[call][1] as { input: { Key: string } }).input.Key;

beforeEach(() => {
  for (const mock of [mockSession, mockCanWrite, mockSign, mockSend]) mock.mockReset();
  mockSession.mockResolvedValue(OWNER);
  mockCanWrite.mockResolvedValue(true);
  mockSign.mockResolvedValue("https://signed.example/put");
  mockSend.mockResolvedValue({});
});

describe("POST /api/mithril/s3/presign", () => {
  it("the owner gets a URL for a key its callers use", async () => {
    const { status, data } = await call("POST", { key: "mithril/p1/i2v/pages/3.webp", contentType: "image/webp" });
    expect(status).toBe(200);
    expect(data).toEqual({ presignedUrl: "https://signed.example/put", fileUrl: "https://cdn.example.net/mithril/p1/i2v/pages/3.webp" });
    expect(mockCanWrite).toHaveBeenCalledWith(OWNER, "p1");
    expect(signedKey(0)).toBe("mithril/p1/i2v/pages/3.webp");
  });

  it("another user's project is refused, and no URL is signed", async () => {
    mockSession.mockResolvedValue({ userId: "u2", role: "user" });
    mockCanWrite.mockResolvedValue(false);
    const { status } = await call("POST", { key: "mithril/p1/webtoon/slices/slice_1.png", contentType: "image/png" });
    expect(status).toBe(403);
    expect(mockCanWrite).toHaveBeenCalledWith({ userId: "u2", role: "user" }, "p1");
    expect(mockSign).not.toHaveBeenCalled();
  });

  it.each([
    ["a conversion chunk", CHUNK],
    ["a tag report", REPORT],
    ["the story's original", "mithril/p1/id-converter/source.txt"],
    ["a chapter original", "mithril/p1/id-converter/chapters/f1.txt"],
    ["a run's text", "rc3/p1/run-1/source.txt"],
    ["a path step", "mithril/p1/i2v/pages/../../id-converter/job/chunk-0000.txt"],
  ])("%s is never signed, not even for its owner or an admin", async (_, key) => {
    for (const session of [OWNER, { userId: "a1", role: "admin" }]) {
      mockSession.mockResolvedValue(session);
      const { status } = await call("POST", { key, contentType: "text/plain" });
      expect(status).toBe(400);
    }
    expect(mockSign).not.toHaveBeenCalled();
    expect(mockCanWrite).not.toHaveBeenCalled();
  });

  it("without a session nothing is signed", async () => {
    mockSession.mockResolvedValue(null);
    const { status } = await call("POST", { key: "mithril/p1/i2v/pages/3.webp", contentType: "image/webp" });
    expect(status).toBe(401);
    expect(mockSign).not.toHaveBeenCalled();
  });

  it("the 3D screenshot tool's temporary file needs a session only", async () => {
    const { status } = await call("POST", { key: "mithril/3d-screenshots/1732600000000-a.glb", contentType: "application/octet-stream" });
    expect(status).toBe(200);
    expect(mockCanWrite).not.toHaveBeenCalled();
    expect(signedKey(0)).toBe("mithril/3d-screenshots/1732600000000-a.glb");
  });

  it("a missing key or content type is a bad request", async () => {
    expect((await call("POST", { key: "mithril/p1/i2v/pages/3.webp" })).status).toBe(400);
    expect((await call("POST", { contentType: "image/webp" })).status).toBe(400);
    expect(mockSign).not.toHaveBeenCalled();
  });
});

describe("DELETE /api/mithril/s3/presign", () => {
  it("the owner may delete a preview page", async () => {
    const { status } = await call("DELETE", { key: "mithril/p1/webtoon/preview-cache/page_2.png" });
    expect(status).toBe(200);
    expect(mockCanWrite).toHaveBeenCalledWith(OWNER, "p1");
    expect((mockSend.mock.calls[0][0] as { input: { Key: string } }).input.Key).toBe("mithril/p1/webtoon/preview-cache/page_2.png");
  });

  it("another user's preview page is refused", async () => {
    mockCanWrite.mockResolvedValue(false);
    const { status } = await call("DELETE", { key: "mithril/p1/webtoon/preview-cache/page_2.png" });
    expect(status).toBe(403);
    expect(mockSend).not.toHaveBeenCalled();
  });

  it.each([CHUNK, REPORT, "mithril/p1/id-converter/source.txt", "mithril/p1/i2v/pages/3.webp"])(
    "nothing the server keeps may be deleted: %s",
    async (key) => {
      const { status } = await call("DELETE", { key });
      expect(status).toBe(400);
      expect(mockSend).not.toHaveBeenCalled();
    }
  );

  it("without a session nothing is deleted", async () => {
    mockSession.mockResolvedValue(null);
    expect((await call("DELETE", { key: "mithril/p1/webtoon/preview-cache/page_2.png" })).status).toBe(401);
    expect(mockSend).not.toHaveBeenCalled();
  });
});
