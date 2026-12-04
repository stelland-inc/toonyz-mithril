import { beforeEach, describe, expect, it, vi } from "vitest";

const send = vi.fn();
const mockSession = vi.fn();
const mockCanWrite = vi.fn();

vi.mock("@/utils/s3", () => ({ s3Client: { send: (...a: unknown[]) => send(...a) } }));
vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockSession() }));
vi.mock("@/lib/projectAccess", () => ({ canWriteProject: (user: unknown, projectId: unknown) => mockCanWrite(user, projectId) }));
const OWNER = { userId: "u1", role: "user" };
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("@aws-sdk/client-s3", () => ({
  PutObjectCommand: class {
    constructor(public input: Record<string, unknown>) {}
  },
  DeleteObjectsCommand: class {
    constructor(public input: Record<string, unknown>) {}
  },
  ListObjectsV2Command: class {
    constructor(public input: Record<string, unknown>) {}
  },
}));

async function upload(body: Record<string, unknown>) {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_AWS_BUCKET_NAME", "bucket");
  vi.stubEnv("NEXT_PUBLIC_PICTURES_S3", "cdn.test");
  const { POST } = await import("./route");
  const res = await POST({ json: async () => body } as never);
  return { res, status: res.status, json: await res.json() };
}

function putInput(): Record<string, unknown> {
  return (send.mock.calls[0][0] as { input: Record<string, unknown> }).input;
}

beforeEach(() => {
  mockSession.mockReset();
  mockSession.mockResolvedValue(OWNER); // the project's owner, signed in
  mockCanWrite.mockReset();
  mockCanWrite.mockResolvedValue(true);
});

describe("POST /api/mithril/s3/image", () => {
  beforeEach(() => {
    send.mockReset();
    send.mockResolvedValue({});
  });

  it.each([
    ["prop", { imageType: "prop", propId: "p1", propSubtype: "designsheet" }],
    ["background", { imageType: "background", bgId: "b1", angle: "medium" }],
    ["imagegen", { imageType: "imagegen", frameId: "f1" }],
  ])("sets no-cache on %s uploads", async (_name, extra) => {
    const { json } = await upload({ projectId: "pr", base64: "AAAA", ...extra });
    expect(json.success).toBe(true);
    expect(putInput().CacheControl).toBe("no-cache");
  });

  it("leaves CacheControl unset for other image types", async () => {
    await upload({ projectId: "pr", base64: "AAAA", imageType: "storyboard", sceneIndex: 1, clipIndex: 2 });
    expect(putInput().CacheControl).toBeUndefined();
  });

  it("keys a reference by id when referenceId is given", async () => {
    const { json } = await upload({
      projectId: "pr",
      base64: "AAAA",
      imageType: "prop",
      propId: "p1",
      propSubtype: "reference",
      referenceId: "abc_1-2",
    });
    expect(json.s3Key).toBe("mithril/pr/props/p1/reference-abc_1-2.webp");
  });

  it("keeps reference.webp without a referenceId", async () => {
    const { json } = await upload({
      projectId: "pr",
      base64: "AAAA",
      imageType: "prop",
      propId: "p1",
      propSubtype: "reference",
    });
    expect(json.s3Key).toBe("mithril/pr/props/p1/reference.webp");
  });

  it("keeps the fixed angle key for a background without a drawId", async () => {
    const { json } = await upload({ projectId: "pr", base64: "AAAA", imageType: "background", bgId: "b1", angle: "medium" });
    expect(json.s3Key).toBe("mithril/pr/backgrounds/b1/medium.webp");
  });

  it("keys a background by draw when drawId is given", async () => {
    const { json } = await upload({
      projectId: "pr",
      base64: "AAAA",
      imageType: "background",
      bgId: "b1",
      angle: "medium",
      drawId: "Ab3_x-9QzK",
    });
    expect(json.s3Key).toBe("mithril/pr/backgrounds/b1/medium_Ab3_x-9QzK.webp");
    expect(putInput().Key).toBe("mithril/pr/backgrounds/b1/medium_Ab3_x-9QzK.webp");
  });

  it.each([["../x"], [""], ["a/b"]])("rejects the drawId %j", async (drawId) => {
    const { status } = await upload({
      projectId: "pr",
      base64: "AAAA",
      imageType: "background",
      bgId: "b1",
      angle: "medium",
      drawId,
    });
    expect(status).toBe(400);
    expect(send).not.toHaveBeenCalled();
  });

  it("rejects a referenceId that could escape the prop folder", async () => {
    const { status } = await upload({
      projectId: "pr",
      base64: "AAAA",
      imageType: "prop",
      propId: "p1",
      propSubtype: "reference",
      referenceId: "../x",
    });
    expect(status).toBe(400);
    expect(send).not.toHaveBeenCalled();
  });
});

async function remove(body: Record<string, unknown>) {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_AWS_BUCKET_NAME", "bucket");
  const { DELETE } = await import("./route");
  const res = await DELETE({ json: async () => body } as never);
  return { status: res.status, json: await res.json() };
}

// M1 U3 (security): every upload and delete is signed in and for the user's own project (or an admin's), and a raw key
// is one of the project's image files, never a conversion's chunks, tag reports or the story's originals.
const U3_INPUTS = [
  "mithril/pr/id-converter/0b8e5c1e-1111-4222-8333-944455556666/chunk-0000.txt",
  "mithril/pr/id-converter/0b8e5c1e-1111-4222-8333-944455556666/chunk-0000.tags.json",
  "mithril/pr/id-converter/0b8e5c1e-1111-4222-8333-944455556666/converted.txt",
  "mithril/pr/id-converter/source.txt",
  "mithril/pr/id-converter/chapters/f1.txt",
  "mithril/pr/id-converter/job/forged.png",
];

describe("M1 U3 security: who may upload or delete, and which raw keys", () => {
  beforeEach(() => {
    send.mockReset();
    send.mockResolvedValue({ Contents: [] });
  });

  it("without a session nothing is written or deleted", async () => {
    mockSession.mockResolvedValue(null);
    expect((await upload({ projectId: "pr", base64: "AAAA", imageType: "raw", rawKey: "mithril/pr/thumbnail/1.png" })).status).toBe(401);
    expect((await remove({ projectId: "pr", imageType: "raw", rawKey: "mithril/pr/thumbnail/1.png" })).status).toBe(401);
    expect((await upload({ projectId: "pr", base64: "AAAA", imageType: "imagegen", frameId: "f1" })).status).toBe(401);
    expect(send).not.toHaveBeenCalled();
    expect(mockCanWrite).not.toHaveBeenCalled();
  });

  it.each([
    ["a raw upload", () => upload({ projectId: "victim", base64: "AAAA", imageType: "raw", rawKey: "mithril/victim/thumbnail/1.png" })],
    ["an imagegen upload", () => upload({ projectId: "victim", base64: "AAAA", imageType: "imagegen", frameId: "f1" })],
    ["a raw delete", () => remove({ projectId: "victim", imageType: "raw", rawKey: "mithril/victim/thumbnail/1.png" })],
    ["a character delete", () => remove({ projectId: "victim", imageType: "character", characterId: "c1" })],
  ])("another user's project is refused for %s, and nothing is written or deleted", async (_, call) => {
    mockSession.mockResolvedValue({ userId: "u2", role: "user" });
    mockCanWrite.mockResolvedValue(false);
    expect((await call()).status).toBe(403);
    expect(mockCanWrite).toHaveBeenCalledWith({ userId: "u2", role: "user" }, "victim");
    expect(send).not.toHaveBeenCalled();
  });

  it.each(U3_INPUTS)("U3's input %s is never a raw upload or delete, not even for the owner", async (rawKey) => {
    // The route's own answer for a raw key outside the project's image files (403, as before this change).
    expect((await upload({ projectId: "pr", base64: "AAAA", imageType: "raw", rawKey, mimeType: "text/plain" })).status).toBe(403);
    expect((await remove({ projectId: "pr", imageType: "raw", rawKey })).status).toBe(403);
    expect(send).not.toHaveBeenCalled();
  });

  it.each([
    "mithril/other/thumbnail/1.png",
    "mithril/pr/../other/thumbnail/1.png",
    "mithril/pr//thumbnail/1.png",
    "mithril/pr/thumbnail/1.txt",
    "mithril/pr/thumbnail/1.json",
    "mithril/pr/thumbnail/1.png\n",
    "mithril/pr",
  ])("a raw key that is not one of the project's image files is refused: %s", async (rawKey) => {
    expect((await upload({ projectId: "pr", base64: "AAAA", imageType: "raw", rawKey })).status).toBe(403);
    expect(send).not.toHaveBeenCalled();
  });

  it.each([
    "mithril/pr/thumbnail/1732600000000.png",
    "mithril/pr/webtoon/bubbles/b1_1732600000000.png",
    "mithril/pr/i2v/panel-editor/abc.webp",
    "mithril/pr/imagegen/f1_remix.JPG",
  ])("the owner's raw image is written and deleted: %s", async (rawKey) => {
    const written = await upload({ projectId: "pr", base64: "AAAA", imageType: "raw", rawKey, mimeType: "image/png" });
    expect(written.status).toBe(200);
    expect(putInput().Key).toBe(rawKey);
    expect((await remove({ projectId: "pr", imageType: "raw", rawKey })).status).toBe(200);
  });
});
