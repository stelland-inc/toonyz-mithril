import { readFileSync } from "node:fs";
import { join } from "node:path";
import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * R-1 (security): deleting a project's generated videos (root-level `sora_…mp4`) needs a session (401), the project's
 * owner or an admin (403), and only files proven to be the output of one of that project's own jobs are deleted; the
 * others are kept and counted (403 when none is proven). All of it before any S3 call.
 */
const mockSession = vi.fn();
const mockCanWrite = vi.fn();
const mockOwned = vi.fn();
const send = vi.fn();

vi.mock("@/utils/s3", () => ({ s3Client: { send: (...a: unknown[]) => send(...a) } }));
vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockSession() }));
vi.mock("@/lib/projectAccess", () => ({ canWriteProject: (user: unknown, projectId: unknown) => mockCanWrite(user, projectId) }));
vi.mock("@/lib/videoFileAccess", () => ({
  videoFilesOfProject: (projectId: string, names: string[]) => mockOwned(projectId, names),
}));
vi.mock("@aws-sdk/client-s3", () => ({
  DeleteObjectsCommand: class {
    constructor(public input: Record<string, unknown>) {}
  },
}));

const OWNER = { userId: "u1", role: "user" };
const A = "sora_1_jobA.mp4";
const B = "sora_2_jobB.mp4";

async function route() {
  vi.resetModules();
  vi.stubEnv("VIDEOS_BUCKET_NAME", "videos-bucket");
  return (await import("./route")).POST;
}

function request(body: Record<string, unknown>) {
  const json = vi.fn(async () => body);
  return { req: { json } as never, json };
}

beforeEach(() => {
  for (const mock of [mockSession, mockCanWrite, mockOwned, send]) mock.mockReset();
  mockSession.mockResolvedValue(OWNER);
  mockCanWrite.mockResolvedValue(true);
  mockOwned.mockImplementation(async (_p: string, names: string[]) => new Set(names));
  send.mockResolvedValue({ Deleted: [{ Key: A }, { Key: B }], Errors: [] });
});

describe("POST /api/video/delete", () => {
  it("deletes the project's own generated videos for its owner", async () => {
    const POST = await route();
    const res = await POST(request({ projectId: "p1", fileNames: [A, B] }).req);
    expect(res.status).toBe(200);
    expect(mockCanWrite).toHaveBeenCalledWith(OWNER, "p1");
    expect(mockOwned).toHaveBeenCalledWith("p1", [A, B]);
    const { input } = send.mock.calls[0][0] as { input: { Bucket: string; Delete: { Objects: { Key: string }[] } } };
    expect(input.Bucket).toBe("videos-bucket");
    expect(input.Delete.Objects).toEqual([{ Key: A }, { Key: B }]);
  });

  it("refuses without a session (401), before reading the body or any S3 call", async () => {
    mockSession.mockResolvedValue(null);
    const POST = await route();
    const { req, json } = request({ projectId: "p1", fileNames: [A] });
    const res = await POST(req);
    expect(res.status).toBe(401);
    expect(json).not.toHaveBeenCalled();
    expect(mockCanWrite).not.toHaveBeenCalled();
    expect(mockOwned).not.toHaveBeenCalled();
    expect(send).not.toHaveBeenCalled();
  });

  it("refuses a project the caller may not write (403), and deletes nothing", async () => {
    mockCanWrite.mockResolvedValue(false);
    const POST = await route();
    const res = await POST(request({ projectId: "p2", fileNames: [A] }).req);
    expect(res.status).toBe(403);
    expect(mockOwned).not.toHaveBeenCalled();
    expect(send).not.toHaveBeenCalled();
  });

  it("refuses a request without a project (403), as an old page would send it", async () => {
    mockCanWrite.mockImplementation(async (_u: unknown, projectId: unknown) => typeof projectId === "string");
    const POST = await route();
    const res = await POST(request({ fileNames: [A] }).req);
    expect(res.status).toBe(403);
    expect(send).not.toHaveBeenCalled();
  });

  it("deletes only the files the project's own jobs made, and counts the rest", async () => {
    mockOwned.mockResolvedValue(new Set([A]));
    send.mockResolvedValue({ Deleted: [{ Key: A }], Errors: [] });
    const POST = await route();
    const res = await POST(request({ projectId: "p1", fileNames: [A, B] }).req);
    expect(res.status).toBe(200);
    expect(await res.json()).toMatchObject({ success: true, deleted: [A], rejected: 1 });
    const { input } = send.mock.calls[0][0] as { input: { Delete: { Objects: { Key: string }[] } } };
    expect(input.Delete.Objects).toEqual([{ Key: A }]);
  });

  it("refuses (403) and deletes nothing when no file is the project's, e.g. another project's file", async () => {
    mockOwned.mockResolvedValue(new Set());
    const POST = await route();
    const res = await POST(request({ projectId: "p1", fileNames: [B] }).req);
    expect(res.status).toBe(403);
    expect(await res.json()).toMatchObject({ rejected: 1 });
    expect(send).not.toHaveBeenCalled();
  });

  it("asks about and deletes each name once", async () => {
    const POST = await route();
    const res = await POST(request({ projectId: "p1", fileNames: [A, A, B, A] }).req);
    expect(res.status).toBe(200);
    expect(mockOwned).toHaveBeenCalledWith("p1", [A, B]);
    const { input } = send.mock.calls[0][0] as { input: { Delete: { Objects: { Key: string }[] } } };
    expect(input.Delete.Objects).toEqual([{ Key: A }, { Key: B }]);
  });

  it("refuses more than 200 names (400) before any lookup or S3 call", async () => {
    const POST = await route();
    const names = Array.from({ length: 201 }, (_, i) => `sora_${i}_job.mp4`);
    const res = await POST(request({ projectId: "p1", fileNames: names }).req);
    expect(res.status).toBe(400);
    expect(mockCanWrite).not.toHaveBeenCalled();
    expect(mockOwned).not.toHaveBeenCalled();
    expect(send).not.toHaveBeenCalled();
    const ok = await POST(request({ projectId: "p1", fileNames: names.slice(0, 200) }).req);
    expect(ok.status).toBe(200);
  });

  it("keeps the existing name filter: only sora_…mp4, never other keys", async () => {
    const POST = await route();
    const res = await POST(request({ projectId: "p1", fileNames: ["mithril/p2/videos/c1.mp4", "veo_1.mp4", A] }).req);
    expect(res.status).toBe(200);
    expect(mockOwned).toHaveBeenCalledWith("p1", [A]);
    const { input } = send.mock.calls[0][0] as { input: { Delete: { Objects: { Key: string }[] } } };
    expect(input.Delete.Objects).toEqual([{ Key: A }]);
  });

  it("answers 400 for no files, or no valid file, before any S3 call", async () => {
    const POST = await route();
    expect((await POST(request({ projectId: "p1", fileNames: [] }).req)).status).toBe(400);
    expect((await POST(request({ projectId: "p1", fileNames: ["x.mp4"] }).req)).status).toBe(400);
    expect(send).not.toHaveBeenCalled();
  });
});

describe("the pages that clear video results send their project (R-1)", () => {
  const ROOT = join(__dirname, "..", "..", "..", "..", "..");
  it.each([
    "src/components/Mithril/VideoGenerator/index.tsx",
    "src/components/Mithril/VideoGenerator/VideoGeneratorOrchestrator.tsx",
    "src/components/Mithril/ImageToVideo/VideoGenerator/index.tsx",
  ])("%s", (path) => {
    const source = readFileSync(join(ROOT, path), "utf8");
    const call = source.slice(source.indexOf('fetch("/api/video/delete"'));
    expect(call.slice(0, 300)).toContain("JSON.stringify({ projectId: currentProjectId, fileNames: s3FileNames })");
    const guard = source.slice(Math.max(0, source.indexOf('fetch("/api/video/delete"') - 200), source.indexOf('fetch("/api/video/delete"'));
    expect(guard).toContain("s3FileNames.length > 0 && currentProjectId");
  });
});
