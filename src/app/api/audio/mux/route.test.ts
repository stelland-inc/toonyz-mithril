import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

/**
 * P0-4b (Phase 0): the mux reads only files the signed-in user may read, and writes its copy only under a project they
 * may read, by the video routes' rule (`mayReadVideo`), all checked before the mux runs. The real access module and
 * `canWriteProject` run; only Firestore, the session and the mux itself are replaced.
 */
const mockSession = vi.fn();
const mockMux = vi.fn();
const projects = new Map<string, Record<string, unknown>>();
const jobs: Array<Record<string, unknown>> = [];
const firestoreReads: string[] = [];
let firestoreFails = false;
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockSession() }));
vi.mock("@/utils/audio/mux", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/utils/audio/mux")>()),
  muxVideoAudio: (...args: unknown[]) => mockMux(...args),
}));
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

async function muxOf(body: unknown, raw = false) {
  vi.resetModules();
  const { POST } = await import("./route");
  return POST(
    new NextRequest("http://localhost/api/audio/mux", { method: "POST", body: raw ? (body as string) : JSON.stringify(body) })
  );
}

const MY_VIDEO = "mithril/p1/videos/c1.mp4";
const MY_AUDIO = "projects/p1/audio/s0_c0.mp3";
const THEIR_VIDEO = "mithril/p2/videos/c1.mp4";
const THEIR_AUDIO = "projects/p2/audio/s0_c0.mp3";
const request = (extra: Record<string, unknown> = {}) => ({
  videoS3FileName: MY_VIDEO,
  audioS3FileName: MY_AUDIO,
  projectId: "p1",
  sceneIndex: 0,
  clipIndex: 0,
  ...extra,
});

beforeEach(() => {
  mockSession.mockReset();
  mockSession.mockResolvedValue(OWNER);
  mockMux.mockReset();
  mockMux.mockImplementation(async (_video: string, _audio: string, projectId: string, s: number, c: number) => ({
    muxedS3FileName: `projects/${projectId}/audio/muxed_s${s}_c${c}.mp4`,
    muxedUrl: `https://cdn.example.net/projects/${projectId}/audio/muxed_s${s}_c${c}.mp4`,
  }));
  projects.clear();
  projects.set("p1", { ownerId: "u1" });
  projects.set("p2", { ownerId: "u2" });
  jobs.length = 0;
  firestoreReads.length = 0;
  firestoreFails = false;
});

describe("POST /api/audio/mux (P0-4b, P7-M1)", () => {
  it("without a session: 401; nothing looked up or muxed", async () => {
    mockSession.mockResolvedValue(null);
    for (const body of [request(), "not json"]) {
      const res = await muxOf(body, typeof body === "string");
      expect(res.status).toBe(401);
      expect(res.headers.get("Cache-Control")).toBe("no-store");
    }
    expect(firestoreReads).toEqual([]);
    expect(mockMux).not.toHaveBeenCalled();
  });

  it("the owner's files: the video, the audio and the output key are checked, then muxed", async () => {
    const res = await muxOf(request({ sceneIndex: 2, clipIndex: 3 }));
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({
      muxedVideoS3FileName: "projects/p1/audio/muxed_s2_c3.mp4",
      muxedVideoUrl: "https://cdn.example.net/projects/p1/audio/muxed_s2_c3.mp4",
    });
    expect(mockMux).toHaveBeenCalledWith(MY_VIDEO, MY_AUDIO, "p1", 2, 3);
    expect(firestoreReads).toEqual(["projects/p1", "projects/p1", "projects/p1"]);
  });

  it.each([
    ["another user's video", { videoS3FileName: THEIR_VIDEO }],
    ["another user's audio", { audioS3FileName: THEIR_AUDIO }],
    ["the owner's files written into another user's project", { projectId: "p2" }],
    ["a root-level video of another user's job", { videoS3FileName: "sora_2_job2.mp4" }],
    ["a root-level video with no job", { videoS3FileName: "sora_3_nojob.mp4" }],
    ["a key of no project", { audioS3FileName: "mithril/temp/video-frames-x/a.mp3" }],
    ["the anime-background tool's file", { videoS3FileName: "tools/anime-bg/u2/run/a.mp4" }],
    ["a key with a climbing segment", { videoS3FileName: "mithril/p1/../p2/videos/c1.mp4" }],
    ["an index that climbs out of the output folder", { sceneIndex: "x/../../../projects/p2/audio/s1" }],
  ])("%s: 403; nothing muxed", async (_case, extra) => {
    jobs.push({ s3_file_name: "sora_2_job2.mp4", project_id: "p2" });
    const res = await muxOf(request(extra));
    expect(res.status).toBe(403);
    expect(await res.json()).toEqual({ error: "Forbidden" });
    expect(res.headers.get("Cache-Control")).toBe("no-store");
    expect(mockMux).not.toHaveBeenCalled();
  });

  it("another signed-in user cannot mux the owner's files", async () => {
    mockSession.mockResolvedValue(OTHER);
    const res = await muxOf(request());
    expect(res.status).toBe(403);
    expect(mockMux).not.toHaveBeenCalled();
  });

  it("an admin muxes any project's files", async () => {
    mockSession.mockResolvedValue(ADMIN);
    const res = await muxOf(request({ videoS3FileName: THEIR_VIDEO, audioS3FileName: THEIR_AUDIO, projectId: "p2" }));
    expect(res.status).toBe(200);
    expect(mockMux).toHaveBeenCalledWith(THEIR_VIDEO, THEIR_AUDIO, "p2", 0, 0);
  });

  it.each([
    ["no video", { videoS3FileName: "" }],
    ["no audio", { audioS3FileName: undefined }],
    ["no projectId", { projectId: "" }],
    ["a video key that is not text", { videoS3FileName: [THEIR_VIDEO] }],
    ["an audio key that is not text", { audioS3FileName: { key: THEIR_AUDIO } }],
    ["a projectId that is not text", { projectId: 7 }],
    ["a key over 1,024 characters", { videoS3FileName: `mithril/p1/${"a".repeat(1020)}.mp4` }],
  ])("%s: 400 before any lookup", async (_case, extra) => {
    const res = await muxOf(request(extra));
    expect(res.status).toBe(400);
    expect(firestoreReads).toEqual([]);
    expect(mockMux).not.toHaveBeenCalled();
  });

  it("the body null: 400", async () => {
    const res = await muxOf(null);
    expect(res.status).toBe(400);
    expect(mockMux).not.toHaveBeenCalled();
  });

  it("when an ownership read fails: a fixed 500, nothing muxed", async () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    firestoreFails = true;
    const res = await muxOf(request());
    expect(res.status).toBe(500);
    expect(await res.json()).toEqual({ error: "Mux failed" });
    expect(mockMux).not.toHaveBeenCalled();
    error.mockRestore();
  });

  it("a failed mux answers a fixed 500, without its message", async () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    mockMux.mockRejectedValue(new Error("S3 object mithril/p1/videos/c1.mp4 has no body"));
    const res = await muxOf(request());
    expect(res.status).toBe(500);
    expect(await res.json()).toEqual({ error: "Mux failed" });
    error.mockRestore();
  });

  it("refusals are logged with the user, never a key", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    await muxOf(request({ videoS3FileName: THEIR_VIDEO }));
    expect(warn).toHaveBeenCalledTimes(1);
    expect(String(warn.mock.calls[0][0])).toBe("[audio-mux] refused (no access to one of 3 files) user=u1");
    warn.mockRestore();
  });
});
