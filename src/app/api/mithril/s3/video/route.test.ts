import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * R-1 (security): uploading or deleting a project's video needs a session (401), a clip ID that stays inside the
 * project's videos folder (400), and the project's owner or an admin (403), all before the download or any S3 call.
 */
const mockSession = vi.fn();
const mockCanWrite = vi.fn();
const send = vi.fn();
const fetchMock = vi.fn();
const mockAllowed = vi.fn();

vi.mock("@/utils/s3", () => ({ s3Client: { send: (...a: unknown[]) => send(...a) } }));
vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockSession() }));
vi.mock("@/lib/projectAccess", () => ({ canWriteProject: (user: unknown, projectId: unknown) => mockCanWrite(user, projectId) }));
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
// The URL check resolves the host (DNS); the tests never touch the network.
vi.mock("@/utils/urlSafety", () => ({ assertAllowedUrl: (url: string, options: unknown) => mockAllowed(url, options) }));
vi.mock("@aws-sdk/client-s3", () => ({
  PutObjectCommand: class {
    constructor(public input: Record<string, unknown>) {}
  },
  DeleteObjectsCommand: class {
    constructor(public input: Record<string, unknown>) {}
  },
}));

const OWNER = { userId: "u1", role: "user" };

async function route() {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_VIDEOS_CLOUDFRONT", "videos.cdn.test");
  vi.stubEnv("VIDEOS_BUCKET_NAME", "videos-bucket");
  return import("./route");
}

function request(body: Record<string, unknown>) {
  const json = vi.fn(async () => body);
  return { req: { json } as never, json };
}

const input = () => (send.mock.calls[0][0] as { input: Record<string, unknown> }).input;

beforeEach(() => {
  for (const mock of [mockSession, mockCanWrite, send, fetchMock, mockAllowed]) mock.mockReset();
  mockAllowed.mockImplementation(async (url: string) => new URL(url));
  mockSession.mockResolvedValue(OWNER);
  mockCanWrite.mockResolvedValue(true);
  send.mockResolvedValue({});
  fetchMock.mockResolvedValue({ ok: true, statusText: "OK", headers: { get: () => null }, arrayBuffer: async () => new ArrayBuffer(4) });
  vi.stubGlobal("fetch", fetchMock);
});

const UPLOAD = { projectId: "p1", clipId: "c1", videoUrl: "https://videos.cdn.test/raw/x.mp4" };

describe("POST /api/mithril/s3/video", () => {
  it("lets the project's owner upload into the project's videos folder", async () => {
    const { POST } = await route();
    const res = await POST(request(UPLOAD).req);
    expect(res.status).toBe(200);
    expect(mockCanWrite).toHaveBeenCalledWith(OWNER, "p1");
    expect(input()).toMatchObject({ Bucket: "videos-bucket", Key: "mithril/p1/videos/c1.mp4" });
    // The source is checked (awaited) and only the checked URL is downloaded.
    expect(mockAllowed).toHaveBeenCalledWith(UPLOAD.videoUrl, expect.objectContaining({ allowedHostnames: new Set(["videos.cdn.test"]) }));
    expect(fetchMock).toHaveBeenCalledWith("https://videos.cdn.test/raw/x.mp4", { redirect: "error" });
  });

  it("refuses a source URL the check rejects (400), downloading and uploading nothing", async () => {
    mockAllowed.mockRejectedValue(new Error("URL host is not allowed"));
    const { POST } = await route();
    const res = await POST(request({ ...UPLOAD, videoUrl: "https://evil.test/x.mp4" }).req);
    expect(res.status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(send).not.toHaveBeenCalled();
  });

  it("refuses a video declared larger than 512 MB (413) before reading it", async () => {
    const arrayBuffer = vi.fn(async () => new ArrayBuffer(4));
    fetchMock.mockResolvedValue({ ok: true, statusText: "OK", headers: { get: () => String(512 * 1024 * 1024 + 1) }, arrayBuffer });
    const { POST } = await route();
    const res = await POST(request(UPLOAD).req);
    expect(res.status).toBe(413);
    expect(arrayBuffer).not.toHaveBeenCalled();
    expect(send).not.toHaveBeenCalled();
  });

  it("refuses a video larger than 512 MB (413) even without a declared size", async () => {
    fetchMock.mockResolvedValue({ ok: true, statusText: "OK", headers: { get: () => null }, arrayBuffer: async () => ({ byteLength: 512 * 1024 * 1024 + 1 }) });
    const { POST } = await route();
    const res = await POST(request(UPLOAD).req);
    expect(res.status).toBe(413);
    expect(send).not.toHaveBeenCalled();
  });

  it("refuses without a session (401), before reading the body, downloading or any S3 call", async () => {
    mockSession.mockResolvedValue(null);
    const { POST } = await route();
    const { req, json } = request(UPLOAD);
    const res = await POST(req);
    expect(res.status).toBe(401);
    expect(json).not.toHaveBeenCalled();
    expect(mockCanWrite).not.toHaveBeenCalled();
    expect(mockAllowed).not.toHaveBeenCalled();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(send).not.toHaveBeenCalled();
  });

  it("refuses someone else's project (403), before downloading or any S3 call", async () => {
    mockCanWrite.mockResolvedValue(false);
    const { POST } = await route();
    const res = await POST(request(UPLOAD).req);
    expect(res.status).toBe(403);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(send).not.toHaveBeenCalled();
  });

  it.each(["../p2/videos/c1", "c/1", "c.1", "", " c1", "x".repeat(129)])(
    "refuses a clip ID outside the folder (%j) before the owner check or any S3 call",
    async (clipId) => {
      const { POST } = await route();
      const res = await POST(request({ ...UPLOAD, clipId }).req);
      expect(res.status).toBe(400);
      expect(mockCanWrite).not.toHaveBeenCalled();
      expect(fetchMock).not.toHaveBeenCalled();
      expect(send).not.toHaveBeenCalled();
    },
  );

  it("refuses a clip ID that is not text", async () => {
    const { POST } = await route();
    const res = await POST(request({ ...UPLOAD, clipId: ["c1"] }).req);
    expect(res.status).toBe(400);
    expect(send).not.toHaveBeenCalled();
  });
});

describe("DELETE /api/mithril/s3/video", () => {
  it("lets the project's owner delete a video in the project's folder", async () => {
    const { DELETE } = await route();
    const res = await DELETE(request({ projectId: "p1", clipId: "c1" }).req);
    expect(res.status).toBe(200);
    expect(mockCanWrite).toHaveBeenCalledWith(OWNER, "p1");
    expect(input()).toMatchObject({ Bucket: "videos-bucket", Delete: { Objects: [{ Key: "mithril/p1/videos/c1.mp4" }] } });
  });

  it("refuses without a session (401), before reading the body or any S3 call", async () => {
    mockSession.mockResolvedValue(null);
    const { DELETE } = await route();
    const { req, json } = request({ projectId: "p1", clipId: "c1" });
    const res = await DELETE(req);
    expect(res.status).toBe(401);
    expect(json).not.toHaveBeenCalled();
    expect(mockCanWrite).not.toHaveBeenCalled();
    expect(send).not.toHaveBeenCalled();
  });

  it("refuses someone else's project (403) and deletes nothing", async () => {
    mockCanWrite.mockResolvedValue(false);
    const { DELETE } = await route();
    const res = await DELETE(request({ projectId: "p2", clipId: "c1" }).req);
    expect(res.status).toBe(403);
    expect(send).not.toHaveBeenCalled();
  });

  it("refuses a clip ID that would reach outside the project's folder", async () => {
    const { DELETE } = await route();
    const res = await DELETE(request({ projectId: "p1", clipId: "../../p2/videos/c1" }).req);
    expect(res.status).toBe(400);
    expect(mockCanWrite).not.toHaveBeenCalled();
    expect(send).not.toHaveBeenCalled();
  });
});
