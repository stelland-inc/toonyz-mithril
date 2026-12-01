import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

/**
 * SR-2 containment (P0-4): a video is downloaded only by a signed-in user who may read it, by the read proxy's rule.
 * The real access module and `canWriteProject` run; only Firestore, the session and S3 are replaced.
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

async function download(params: Record<string, string> | URLSearchParams) {
  vi.stubEnv("VIDEOS_BUCKET_NAME", "videos-bucket");
  vi.resetModules();
  const { GET } = await import("./route");
  return GET(new NextRequest(`http://localhost/api/video/download?${new URLSearchParams(params)}`));
}

beforeEach(() => {
  mockSession.mockReset();
  mockSession.mockResolvedValue(OWNER);
  mockSend.mockReset();
  mockSend.mockResolvedValue({
    Body: { transformToWebStream: () => new Response("mp4").body },
    ContentLength: 3,
  });
  projects.clear();
  projects.set("p1", { ownerId: "u1" });
  projects.set("p2", { ownerId: "u2" });
  jobs.length = 0;
  firestoreReads.length = 0;
  firestoreFails = false;
});

const CUT = "projects/p1/rc3/run-1/cuts/job-1.mp4";

describe("GET /api/video/download (SR-2)", () => {
  it("without a session: 401 before the parameters are read; nothing looked up or read", async () => {
    mockSession.mockResolvedValue(null);
    for (const params of [{ s3FileName: CUT }, {}, { s3FileName: "x.txt" }] as Record<string, string>[]) {
      const res = await download(params);
      expect(res.status).toBe(401);
      expect(res.headers.get("Cache-Control")).toBe("no-store");
    }
    expect(firestoreReads).toEqual([]);
    expect(mockSend).not.toHaveBeenCalled();
  });

  it("the project's owner downloads its video, read on exactly the key checked", async () => {
    const res = await download({ s3FileName: CUT, downloadFileName: "cut.mp4" });
    expect(res.status).toBe(200);
    expect(await res.text()).toBe("mp4");
    expect(firestoreReads).toEqual(["projects/p1"]);
    expect(mockSend.mock.calls[0][0].input).toEqual({ Bucket: "videos-bucket", Key: CUT });
    expect(res.headers.get("Content-Type")).toBe("video/mp4");
    expect(res.headers.get("Content-Disposition")).toBe(`attachment; filename="cut.mp4"; filename*=UTF-8''cut.mp4`);
    expect(res.headers.get("X-Content-Type-Options")).toBe("nosniff");
    expect(res.headers.get("Cache-Control")).toBe("private, no-store");
    expect(res.headers.get("Content-Length")).toBe("3");
  });

  it("another user's project: 403 and nothing read", async () => {
    mockSession.mockResolvedValue(OTHER);
    for (const key of [CUT, "projects/p1/trailer/merged_x.mp4", "mithril/p1/videos/c1.mp4", "projects/p1/rc3/run/cuts/j.mov"]) {
      const res = await download({ s3FileName: key });
      expect(res.status).toBe(403);
      expect(res.headers.get("Cache-Control")).toBe("no-store");
      expect(JSON.stringify(await res.json())).toBe('{"error":"Forbidden"}');
    }
    expect(mockSend).not.toHaveBeenCalled();
  });

  it("an admin downloads any project's video", async () => {
    mockSession.mockResolvedValue(ADMIN);
    expect((await download({ s3FileName: CUT })).status).toBe(200);
  });

  it("a root-level video: the owner of the project whose job made it; no job: admins only", async () => {
    jobs.push({ project_id: "p1", s3_file_name: "sora_1_a.mp4" });
    expect((await download({ s3FileName: "sora_1_a.mp4" })).status).toBe(200);
    mockSession.mockResolvedValue(OTHER);
    expect((await download({ s3FileName: "sora_1_a.mp4" })).status).toBe(403);
    expect((await download({ s3FileName: "sora_2_old-page.mp4" })).status).toBe(403);
    mockSession.mockResolvedValue(ADMIN);
    expect((await download({ s3FileName: "sora_2_old-page.mp4" })).status).toBe(200);
  });

  it("a key of no project is for admins only", async () => {
    for (const key of ["mithril/temp/video-source/x.mp4", "unknown/x.mp4", "rc3-bible/series/s1/x.mp4"]) {
      mockSession.mockResolvedValue(OWNER);
      expect((await download({ s3FileName: key })).status).toBe(403);
      mockSession.mockResolvedValue(ADMIN);
      expect((await download({ s3FileName: key })).status).toBe(200);
    }
  });

  it.each([
    [{}],
    [{ s3FileName: "" }],
    [{ s3FileName: "projects/p1/x.txt" }],
    [{ s3FileName: `projects/p1/${"a".repeat(1100)}.mp4` }],
  ])("an invalid name is a 400 before any lookup: %j", async (params) => {
    const res = await download(params as Record<string, string>);
    expect(res.status).toBe(400);
    expect(res.headers.get("Cache-Control")).toBe("no-store");
    expect(firestoreReads).toEqual([]);
    expect(mockSend).not.toHaveBeenCalled();
  });

  it.each(["projects/p1/../p2/x.mp4", "projects//p1/x.mp4", "/projects/p1/x.mp4", "projects/p1/a\u0000.mp4"])(
    "a key that is no clean key is refused for everyone, admins included: %j",
    async (key) => {
      mockSession.mockResolvedValue(ADMIN);
      expect((await download({ s3FileName: key })).status).toBe(403);
      expect(mockSend).not.toHaveBeenCalled();
    }
  );

  it("the page's file name cannot shape the header; a Korean name is kept", async () => {
    let res = await download({ s3FileName: CUT, downloadFileName: 'x"; filename*=UTF-8\'\'evil.html\r\nX: 1' });
    expect(res.headers.get("Content-Disposition")).toMatch(/^attachment; filename="[^"\\]*"; filename\*=UTF-8''[A-Za-z0-9!#$&+.^_`|~%-]*$/);
    res = await download({ s3FileName: CUT, downloadFileName: "장면 1.mp4" });
    expect(res.status).toBe(200);
    expect(res.headers.get("Content-Disposition")).toContain("filename*=UTF-8''%EC%9E%A5%EB%A9%B4%201.mp4");
    res = await download({ s3FileName: CUT });
    expect(res.headers.get("Content-Disposition")).toBe(`attachment; filename="job-1.mp4"; filename*=UTF-8''job-1.mp4`);
  });

  it("a quote in the key's own name cannot shape the header when the page gives no name (review L1)", async () => {
    const res = await download({ s3FileName: `projects/p1/a"; filename*=UTF-8''evil.html; x=".mp4` });
    expect(res.status).toBe(200);
    expect(res.headers.get("Content-Disposition")).toMatch(/^attachment; filename="[^"\\]*"; filename\*=UTF-8''[A-Za-z0-9!#$&+.^_`|~%-]*$/);
  });

  it("the answered type is fixed, whatever the stored object says (review L4, H15)", async () => {
    mockSend.mockResolvedValue({ Body: { transformToWebStream: () => new Response("x").body }, ContentType: "text/html" });
    const res = await download({ s3FileName: CUT });
    expect(res.headers.get("Content-Type")).toBe("video/mp4");
  });

  it("a repeated s3FileName: the first one is checked, and nothing else is read (review L4, H17)", async () => {
    const params = new URLSearchParams();
    params.append("s3FileName", "projects/p2/rc3/run/cuts/theirs.mp4");
    params.append("s3FileName", CUT);
    const res = await download(params);
    expect(res.status).toBe(403);
    expect(firestoreReads).toEqual(["projects/p2"]);
    expect(mockSend).not.toHaveBeenCalled();
    // The other order: the user's own key first is checked and is exactly the key read, never the second one.
    const ownFirst = new URLSearchParams();
    ownFirst.append("s3FileName", CUT);
    ownFirst.append("s3FileName", "projects/p2/rc3/run/cuts/theirs.mp4");
    const own = await download(ownFirst);
    expect(own.status).toBe(200);
    expect(mockSend).toHaveBeenCalledTimes(1);
    expect(mockSend.mock.calls[0][0].input).toEqual({ Bucket: "videos-bucket", Key: CUT });
  });

  it("the anime-background tool's kind is admins only here (owner's decision, review L2)", async () => {
    mockSession.mockResolvedValue(OTHER);
    expect((await download({ s3FileName: "tools/anime-bg/s/t/x.mp4" })).status).toBe(403);
    expect(mockSend).not.toHaveBeenCalled();
    mockSession.mockResolvedValue(ADMIN);
    expect((await download({ s3FileName: "tools/anime-bg/s/t/x.mp4" })).status).toBe(200);
  });

  it("a .mov is answered as QuickTime", async () => {
    const res = await download({ s3FileName: "projects/p1/rc3/run-1/cuts/job-1.mov" });
    expect(res.headers.get("Content-Type")).toBe("video/quicktime");
  });

  it("when the ownership read fails: a fixed 500, nothing read", async () => {
    firestoreFails = true;
    const res = await download({ s3FileName: CUT });
    expect(res.status).toBe(500);
    expect(res.headers.get("Cache-Control")).toBe("no-store");
    expect(await res.json()).toEqual({ error: "Failed to download video" });
    expect(mockSend).not.toHaveBeenCalled();
  });

  it("a missing object: 404, never cached", async () => {
    mockSend.mockResolvedValue({});
    const res = await download({ s3FileName: CUT });
    expect(res.status).toBe(404);
    expect(res.headers.get("Cache-Control")).toBe("no-store");
  });

  it("a refusal is logged with the user, never the key", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    mockSession.mockResolvedValue(OTHER);
    await download({ s3FileName: CUT });
    expect(warn.mock.calls).toEqual([["[video-download] refused (no access to this key) user=u2"]]);
    warn.mockRestore();
  });
});
