import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import JSZip from "jszip";

/**
 * SR-2 containment (P0-4): a ZIP holds only videos the signed-in user may read, each checked on its own key by the read
 * proxy's rule; any other file is never read, only counted (owner's choice). The real access module and
 * `canWriteProject` run; only Firestore, the session and S3 are replaced.
 */
const mockSession = vi.fn();
const mockSend = vi.fn();
const projects = new Map<string, Record<string, unknown>>();
const jobs: Array<Record<string, unknown>> = [];
const firestoreReads: string[] = [];
let firestoreFails = false;
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockSession() }));
vi.mock("@/utils/s3", () => ({ s3Client: { send: (cmd: unknown) => mockSend(cmd) } }));
vi.mock("@/lib/firestore", () => ({ db: {} }));
vi.mock("firebase/firestore", () => ({
  doc: (_db: unknown, collection: string, id: string) => ({ path: `${collection}/${id}`, id }),
  getDoc: async (ref: { path: string; id: string }) => {
    firestoreReads.push(ref.path);
    if (firestoreFails) throw new Error("firestore down: projects/p2");
    const data = projects.get(ref.id);
    return { exists: () => data !== undefined, data: () => data };
  },
  collection: (_db: unknown, name: string) => ({ name }),
  where: (field: string, op: string, value: unknown) => ({ field, op, value }),
  query: (ref: { name: string }, filter: { field: string; value: unknown }) => ({ ref, filter }),
  getDocs: async (q: { ref: { name: string }; filter: { field: string; value: unknown } }) => {
    firestoreReads.push(`${q.ref.name}?${q.filter.field}=${String(q.filter.value)}`);
    return { docs: jobs.filter((j) => j[q.filter.field] === q.filter.value).map((data) => ({ data: () => data })) };
  },
}));

const OWNER = { userId: "u1", email: "", role: "user" };
const OTHER = { userId: "u2", email: "", role: "user" };
const ADMIN = { userId: "a1", email: "", role: "admin" };

async function zipOf(body: unknown, raw = false) {
  vi.stubEnv("VIDEOS_BUCKET_NAME", "videos-bucket");
  vi.resetModules();
  const { POST } = await import("./route");
  return POST(
    new NextRequest("http://localhost/api/video/zip", { method: "POST", body: raw ? (body as string) : JSON.stringify(body) })
  );
}
const clip = (s3FileName: string, extra: Record<string, unknown> = {}) => ({ s3FileName, sceneIndex: 0, clipIndex: 0, ...extra });
const readKeys = () => mockSend.mock.calls.map((c) => c[0].input.Key).sort();
const entries = async (res: Response) => Object.keys((await JSZip.loadAsync(await res.arrayBuffer())).files).sort();

beforeEach(() => {
  mockSession.mockReset();
  mockSession.mockResolvedValue(OWNER);
  mockSend.mockReset();
  mockSend.mockImplementation(async (cmd: { input: { Key: string } }) => ({
    Body: { transformToByteArray: async () => new TextEncoder().encode(cmd.input.Key) },
  }));
  projects.clear();
  projects.set("p1", { ownerId: "u1" });
  projects.set("p2", { ownerId: "u2" });
  jobs.length = 0;
  firestoreReads.length = 0;
  firestoreFails = false;
});

const MINE = "projects/p1/rc3/run-1/cuts/a.mp4";
const THEIRS = "projects/p2/rc3/run-1/cuts/b.mp4";

describe("POST /api/video/zip (SR-2)", () => {
  it("without a session: 401 before the body is read; nothing looked up or read", async () => {
    mockSession.mockResolvedValue(null);
    for (const body of [{ clips: [clip(MINE)] }, "not json"]) {
      const res = await zipOf(body, typeof body === "string");
      expect(res.status).toBe(401);
      expect(res.headers.get("Cache-Control")).toBe("no-store");
    }
    expect(firestoreReads).toEqual([]);
    expect(mockSend).not.toHaveBeenCalled();
  });

  it("the owner's videos are zipped, each read on exactly the key checked", async () => {
    const res = await zipOf({ clips: [clip(MINE, { downloadFileName: "one.mp4" }), clip("projects/p1/trailer/merged_x.mp4", { sceneIndex: 1, clipIndex: 2 })] });
    expect(res.status).toBe(200);
    expect(readKeys()).toEqual(["projects/p1/rc3/run-1/cuts/a.mp4", "projects/p1/trailer/merged_x.mp4"]);
    expect(mockSend.mock.calls.every((c) => c[0].input.Bucket === "videos-bucket")).toBe(true);
    expect(await entries(res)).toEqual(["one.mp4", "scene_2_clip_3.mp4"]);
    expect(res.headers.get("X-Skipped-Files")).toBe("0");
    expect(res.headers.get("Content-Type")).toBe("application/zip");
    expect(res.headers.get("Content-Disposition")).toBe(`attachment; filename="videos.zip"; filename*=UTF-8''videos.zip`);
    expect(res.headers.get("X-Content-Type-Options")).toBe("nosniff");
    expect(res.headers.get("Cache-Control")).toBe("private, no-store");
  });

  it("another user's files are never read, only counted; the user's own still go in", async () => {
    jobs.push({ project_id: "p1", s3_file_name: "sora_1_mine.mp4" }, { project_id: "p2", s3_file_name: "sora_2_theirs.mp4" });
    const res = await zipOf({
      clips: [clip(MINE), clip(THEIRS), clip("sora_1_mine.mp4"), clip("sora_2_theirs.mp4"), clip("sora_3_no-job.mp4"), clip("unknown/x.mp4")],
    });
    expect(res.status).toBe(200);
    expect(readKeys()).toEqual(["projects/p1/rc3/run-1/cuts/a.mp4", "sora_1_mine.mp4"]);
    expect(res.headers.get("X-Skipped-Files")).toBe("4");
  });

  it("when no file is the user's: 403 and nothing read", async () => {
    mockSession.mockResolvedValue(OTHER);
    const res = await zipOf({ clips: [clip(MINE), clip("sora_9_no-job.mp4")] });
    expect(res.status).toBe(403);
    expect(res.headers.get("Cache-Control")).toBe("no-store");
    expect(await res.json()).toEqual({ error: "Forbidden" });
    expect(mockSend).not.toHaveBeenCalled();
  });

  it("an admin zips any project's files, and files with no job", async () => {
    mockSession.mockResolvedValue(ADMIN);
    const res = await zipOf({ clips: [clip(MINE), clip(THEIRS), clip("sora_3_no-job.mp4")] });
    expect(res.status).toBe(200);
    expect(readKeys()).toHaveLength(3);
    expect(res.headers.get("X-Skipped-Files")).toBe("0");
  });

  it("each distinct key is decided once", async () => {
    await zipOf({ clips: [clip(MINE), clip(MINE, { downloadFileName: "again.mp4" }), clip(MINE)] });
    expect(firestoreReads).toEqual(["projects/p1"]);
  });

  it.each([
    [{}],
    [{ clips: [] }],
    [{ clips: "x" }],
    [{ clips: [clip("projects/p1/x.mov")] }], // the ZIP takes .mp4 only, as before
    [{ clips: [{ s3FileName: 7 }, null] }],
    [{ clips: [clip(`projects/p1/${"a".repeat(1100)}.mp4`)] }],
  ])("an invalid request is a 400 before any lookup: %j", async (body) => {
    const res = await zipOf(body);
    expect(res.status).toBe(400);
    expect(res.headers.get("Cache-Control")).toBe("no-store");
    expect(firestoreReads).toEqual([]);
    expect(mockSend).not.toHaveBeenCalled();
  });

  it("the body null is a 400 before any lookup, not an error (gate GS-7)", async () => {
    const res = await zipOf(null);
    expect(res.status).toBe(400);
    expect(await res.json()).toEqual({ error: "clips array is required" });
    expect(firestoreReads).toEqual([]);
    expect(mockSend).not.toHaveBeenCalled();
  });

  it("a clip whose read fails is left out, and only the error's message is logged (gate GS-8)", async () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    mockSend.mockImplementation(async (cmd: { input: { Key: string } }) => {
      if (cmd.input.Key === MINE) throw Object.assign(new Error("The specified key does not exist."), { name: "NoSuchKey" });
      return { Body: { transformToByteArray: async () => new TextEncoder().encode(cmd.input.Key) } };
    });
    const res = await zipOf({ clips: [clip(MINE), clip("projects/p1/c/2.mp4", { clipIndex: 1 })] });
    expect(res.status).toBe(200);
    expect(await entries(res)).toEqual(["scene_1_clip_2.mp4"]);
    expect(error.mock.calls).toEqual([["Failed to fetch a clip for the ZIP:", "The specified key does not exist."]]);
    error.mockRestore();
  });

  it("more than 200 clips: 400 before any lookup", async () => {
    const res = await zipOf({ clips: Array.from({ length: 201 }, (_, i) => clip(`projects/p1/c/${i}.mp4`)) });
    expect(res.status).toBe(400);
    expect(firestoreReads).toEqual([]);
    expect((await zipOf({ clips: Array.from({ length: 200 }, (_, i) => clip(`projects/p1/c/${i}.mp4`)) })).status).toBe(200);
  });

  it("the page's names cannot make folders, climb out, or shape the header", async () => {
    const res = await zipOf({
      clips: [clip(MINE, { downloadFileName: "../../evil.mp4" }), clip("projects/p1/c/2.mp4", { downloadFileName: "a/b/c.mp4" })],
      zipFileName: 'z"; filename*=UTF-8\'\'x.html\r\nX: 1',
    });
    expect(await entries(res)).toEqual(["c.mp4", "evil.mp4"]);
    expect(res.headers.get("Content-Disposition")).toMatch(/^attachment; filename="[^"\\]*"; filename\*=UTF-8''[A-Za-z0-9!#$&+.^_`|~%-]*$/);
    const korean = await zipOf({ clips: [clip(MINE)], zipFileName: "영상 모음.zip" });
    expect(korean.status).toBe(200);
    expect(korean.headers.get("Content-Disposition")).toContain("filename*=UTF-8''%EC%98%81%EC%83%81%20%EB%AA%A8%EC%9D%8C.zip");
  });

  it("a non-numeric scene or clip index never makes a folder in the default entry name (review L4, H1)", async () => {
    const res = await zipOf({ clips: [{ s3FileName: MINE, sceneIndex: "../../x", clipIndex: "y" }] });
    expect(await entries(res)).toEqual(["scene_NaN_clip_NaN.mp4"]);
  });

  it("the anime-background tool's kind is admins only here (owner's decision, review L2)", async () => {
    mockSession.mockResolvedValue(OTHER);
    const refused = await zipOf({ clips: [clip("tools/anime-bg/s/t/x.mp4")] });
    expect(refused.status).toBe(403);
    expect(mockSend).not.toHaveBeenCalled();
    mockSession.mockResolvedValue(ADMIN);
    expect((await zipOf({ clips: [clip("tools/anime-bg/s/t/x.mp4")] })).status).toBe(200);
  });

  it("when an ownership read fails: a fixed 500, nothing read", async () => {
    firestoreFails = true;
    const res = await zipOf({ clips: [clip(MINE)] });
    expect(res.status).toBe(500);
    expect(res.headers.get("Cache-Control")).toBe("no-store");
    expect(await res.json()).toEqual({ error: "Failed to create ZIP file" });
    expect(mockSend).not.toHaveBeenCalled();
  });

  it("refusals are logged with the user and a count, never a key", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    await zipOf({ clips: [clip(MINE), clip(THEIRS)] });
    mockSession.mockResolvedValue(OTHER);
    await zipOf({ clips: [clip(MINE)] });
    expect(warn.mock.calls).toEqual([
      ["[video-zip] skipped 1 of 2 files (no access) user=u1"],
      ["[video-zip] refused (no access to any of 1 files) user=u2"],
    ]);
    warn.mockRestore();
  });
});
