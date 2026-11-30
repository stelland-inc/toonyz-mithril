import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import JSZip from "jszip";

/**
 * P0-4b (Phase 0): the audio export reads only videos the signed-in user may read, by the video routes' rule
 * (`mayReadVideo`), checked on every key it reads before anything is read, synthesized or written. The real access
 * module and `canWriteProject` run; only Firestore, the session, S3, the speech synthesis and the mux are replaced.
 */
const mockSession = vi.fn();
const mockSend = vi.fn();
const mockTts = vi.fn();
const mockMux = vi.fn();
const projects = new Map<string, Record<string, unknown>>();
const jobs: Array<Record<string, unknown>> = [];
const firestoreReads: string[] = [];
let firestoreFails = false;
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockSession() }));
vi.mock("@/utils/s3", () => ({ s3Client: { send: (cmd: unknown) => mockSend(cmd) } }));
vi.mock("@/utils/audio/tts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/utils/audio/tts")>()),
  synthesizeDialogue: (...args: unknown[]) => mockTts(...args),
}));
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

async function exportOf(body: unknown, raw = false) {
  vi.stubEnv("VIDEOS_BUCKET_NAME", "videos-bucket");
  vi.resetModules();
  const { POST } = await import("./route");
  return POST(
    new NextRequest("http://localhost/api/audio/export-with-audio", {
      method: "POST",
      body: raw ? (body as string) : JSON.stringify(body),
    })
  );
}
const clip = (videoS3FileName: unknown, extra: Record<string, unknown> = {}) => ({
  sceneIndex: 0,
  clipIndex: 0,
  videoS3FileName,
  voiceId: "voice-1",
  ...extra,
});
const spoken = (videoS3FileName: string, extra: Record<string, unknown> = {}) =>
  clip(videoS3FileName, { dialogueEn: "Hello there.", ...extra });
const readKeys = () => mockSend.mock.calls.map((c) => c[0].input.Key).sort();
const entries = async (res: Response) => Object.keys((await JSZip.loadAsync(await res.arrayBuffer())).files).sort();
const nothingDone = () => {
  expect(mockSend).not.toHaveBeenCalled();
  expect(mockTts).not.toHaveBeenCalled();
  expect(mockMux).not.toHaveBeenCalled();
};

beforeEach(() => {
  mockSession.mockReset();
  mockSession.mockResolvedValue(OWNER);
  mockSend.mockReset();
  mockSend.mockImplementation(async (cmd: { input: { Key: string } }) => ({
    Body: { transformToByteArray: async () => new TextEncoder().encode(cmd.input.Key) },
  }));
  mockTts.mockReset();
  mockTts.mockImplementation(async (_text: string, _voice: string, projectId: string, s: number, c: number) => ({
    s3FileName: `projects/${projectId}/audio/s${s}_c${c}.mp3`,
    audioUrl: "",
    durationSeconds: 0,
  }));
  mockMux.mockReset();
  mockMux.mockImplementation(async (_video: string, _audio: string, projectId: string, s: number, c: number) => ({
    muxedS3FileName: `projects/${projectId}/audio/muxed_s${s}_c${c}.mp4`,
    muxedUrl: "",
  }));
  projects.clear();
  projects.set("p1", { ownerId: "u1" });
  projects.set("p2", { ownerId: "u2" });
  jobs.length = 0;
  firestoreReads.length = 0;
  firestoreFails = false;
});

const MINE = "mithril/p1/videos/c1.mp4";
const MINE_2 = "projects/p1/rc3/run-1/cuts/c2.mp4";
const THEIRS = "mithril/p2/videos/c1.mp4";

describe("POST /api/audio/export-with-audio (P0-4b, P7-M1)", () => {
  it("without a session: 401; nothing looked up, read, synthesized or muxed", async () => {
    mockSession.mockResolvedValue(null);
    for (const body of [{ projectId: "p1", clips: [clip(MINE)] }, "not json"]) {
      const res = await exportOf(body, typeof body === "string");
      expect(res.status).toBe(401);
      expect(res.headers.get("Cache-Control")).toBe("no-store");
    }
    expect(firestoreReads).toEqual([]);
    nothingDone();
  });

  it("the owner's videos are exported, each read on exactly the key checked", async () => {
    const res = await exportOf({ projectId: "p1", clips: [clip(MINE), clip(MINE_2, { sceneIndex: 1 })] });
    expect(res.status).toBe(200);
    expect(readKeys()).toEqual([MINE, MINE_2].sort());
    expect(await entries(res)).toEqual(["scene_1_clip_1.mp4", "scene_2_clip_1.mp4"]);
    expect(res.headers.get("X-Content-Type-Options")).toBe("nosniff");
    expect(res.headers.get("Cache-Control")).toBe("private, no-store");
    expect(firestoreReads).toEqual(["projects/p1", "projects/p1"]);
  });

  it.each([
    ["another user's project video", THEIRS],
    ["a root-level video of another user's job", "sora_2_job2.mp4"],
    ["a root-level video with no job", "sora_3_nojob.mp4"],
    ["a key of no project", "mithril/temp/video-frames-x/a.mp4"],
    ["the anime-background tool's file", "tools/anime-bg/u2/run/a.mp4"],
    ["a key with a climbing segment", "mithril/p1/../p2/videos/c1.mp4"],
  ])("%s: 403; nothing read, synthesized or muxed", async (_case, key) => {
    jobs.push({ s3_file_name: "sora_2_job2.mp4", project_id: "p2" });
    const res = await exportOf({ projectId: "p1", clips: [clip(key)] });
    expect(res.status).toBe(403);
    expect(await res.json()).toEqual({ error: "Forbidden" });
    expect(res.headers.get("Cache-Control")).toBe("no-store");
    nothingDone();
  });

  it("one refused file refuses the whole export, before any clip is synthesized or read", async () => {
    const res = await exportOf({ projectId: "p1", clips: [spoken(MINE), clip(THEIRS, { clipIndex: 1 })] });
    expect(res.status).toBe(403);
    nothingDone();
  });

  it("a clip with dialogue: its video, speech file and muxed copy are all checked, then synthesized, muxed and read back", async () => {
    const res = await exportOf({ projectId: "p1", clips: [spoken(MINE, { sceneIndex: 2, clipIndex: 3 })] });
    expect(res.status).toBe(200);
    expect(mockTts).toHaveBeenCalledWith("Hello there.", "voice-1", "p1", 2, 3, undefined);
    expect(mockMux).toHaveBeenCalledWith(MINE, "projects/p1/audio/s2_c3.mp3", "p1", 2, 3);
    expect(readKeys()).toEqual(["projects/p1/audio/muxed_s2_c3.mp4"]);
    expect(firestoreReads).toEqual(["projects/p1", "projects/p1", "projects/p1"]);
    expect(await entries(res)).toEqual(["scene_3_clip_4.mp4"]);
  });

  it("a clip with dialogue for another user's project: 403 before any speech is synthesized or written there", async () => {
    const res = await exportOf({ projectId: "p2", clips: [spoken(MINE)] });
    expect(res.status).toBe(403);
    nothingDone();
  });

  it("an index that would climb out of the project's audio folder is refused before any lookup", async () => {
    const res = await exportOf({ projectId: "p1", clips: [spoken(MINE, { sceneIndex: "x/../../../projects/p2/audio/s1" })] });
    expect(res.status).toBe(400);
    expect(firestoreReads).toEqual([]);
    nothingDone();
  });

  it.each([
    ["a folder in the scene index", { sceneIndex: "a/b" }],
    ["a climbing scene index", { sceneIndex: "../../evil/x" }],
    ["a rooted clip index", { clipIndex: "/abs" }],
    ["a numeral as text", { clipIndex: "1" }],
    ["a negative index", { sceneIndex: -1 }],
    ["a fractional index", { clipIndex: 1.5 }],
    ["a missing index", { sceneIndex: undefined }],
  ])("%s never names a ZIP entry: 400 before any lookup (P4b-L1)", async (_case, extra) => {
    const res = await exportOf({ projectId: "p1", clips: [clip(MINE, extra)] });
    expect(res.status).toBe(400);
    expect(await res.json()).toEqual({ error: "Invalid sceneIndex or clipIndex" });
    expect(firestoreReads).toEqual([]);
    nothingDone();
  });

  it("whole-number indices name the entries as before, 0 included", async () => {
    const res = await exportOf({ projectId: "p1", clips: [clip(MINE, { sceneIndex: 0, clipIndex: 0 }), clip(MINE_2, { sceneIndex: 9, clipIndex: 12 })] });
    expect(res.status).toBe(200);
    expect(await entries(res)).toEqual(["scene_10_clip_13.mp4", "scene_1_clip_1.mp4"]);
  });

  it("when the mux fails, the original video (already checked) is read instead", async () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    mockMux.mockRejectedValue(new Error("ffmpeg failed"));
    const res = await exportOf({ projectId: "p1", clips: [spoken(MINE)] });
    expect(res.status).toBe(200);
    expect(readKeys()).toEqual([MINE]);
    error.mockRestore();
  });

  it("an admin exports any project's videos, with dialogue", async () => {
    mockSession.mockResolvedValue(ADMIN);
    const res = await exportOf({ projectId: "p2", clips: [spoken(THEIRS), clip("tools/anime-bg/u2/run/a.mp4", { clipIndex: 1 })] });
    expect(res.status).toBe(200);
    expect(mockTts).toHaveBeenCalledTimes(1);
    expect(readKeys()).toEqual(["projects/p2/audio/muxed_s0_c0.mp4", "tools/anime-bg/u2/run/a.mp4"]);
  });

  it("another signed-in user cannot export the owner's videos", async () => {
    mockSession.mockResolvedValue(OTHER);
    const res = await exportOf({ projectId: "p1", clips: [clip(MINE)] });
    expect(res.status).toBe(403);
    nothingDone();
  });

  it("more than 200 clips: 400 before any lookup", async () => {
    const res = await exportOf({ projectId: "p1", clips: Array.from({ length: 201 }, () => clip(MINE)) });
    expect(res.status).toBe(400);
    expect(firestoreReads).toEqual([]);
    nothingDone();
    expect((await exportOf({ projectId: "p1", clips: Array.from({ length: 200 }, () => clip(MINE)) })).status).toBe(200);
  });

  it.each([
    ["a missing projectId", { clips: [clip(MINE)] }],
    ["a projectId that is not text", { projectId: 7, clips: [clip(MINE)] }],
    ["no clips", { projectId: "p1", clips: [] }],
    ["a video key that is not text", { projectId: "p1", clips: [clip(["mithril/p2/videos/c1.mp4"])] }],
    ["a video key over 1,024 characters", { projectId: "p1", clips: [clip(`mithril/p1/${"a".repeat(1020)}.mp4`)] }],
    ["the body null", null],
  ])("%s: 400 before any lookup", async (_case, body) => {
    const res = await exportOf(body);
    expect(res.status).toBe(400);
    expect(firestoreReads).toEqual([]);
    nothingDone();
  });

  it("clips without a video are skipped, as before", async () => {
    const res = await exportOf({ projectId: "p1", clips: [clip(""), null, clip(MINE)] });
    expect(res.status).toBe(200);
    expect(readKeys()).toEqual([MINE]);
  });

  it("the file name holds the page's projectId only after it is sanitized", async () => {
    const res = await exportOf({ projectId: 'p1"; filename="evil.html', clips: [clip(MINE)] });
    expect(res.status).toBe(200);
    expect(res.headers.get("Content-Disposition")).toBe(
      "attachment; filename=\"p1; filename=evil.html_audio_export.zip\"; filename*=UTF-8''p1%3B%20filename%3Devil.html_audio_export.zip"
    );
    const folder = await exportOf({ projectId: "../../etc/passwd", clips: [clip(MINE)] });
    expect(folder.headers.get("Content-Disposition")).toBe(
      "attachment; filename=\"passwd_audio_export.zip\"; filename*=UTF-8''passwd_audio_export.zip"
    );
  });

  it("when an ownership read fails: a fixed 500, nothing read", async () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    firestoreFails = true;
    const res = await exportOf({ projectId: "p1", clips: [clip(MINE)] });
    expect(res.status).toBe(500);
    expect(await res.json()).toEqual({ error: "Export failed" });
    nothingDone();
    error.mockRestore();
  });

  it("refusals are logged with the user and a count, never a key", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    await exportOf({ projectId: "p1", clips: [clip(THEIRS)] });
    expect(warn).toHaveBeenCalledTimes(1);
    expect(String(warn.mock.calls[0][0])).toBe("[audio-export] refused (no access to one of 1 files) user=u1");
    warn.mockRestore();
  });
});
