import { beforeEach, describe, expect, it, vi } from "vitest";

const send = vi.fn();

vi.mock("@/utils/s3", () => ({ s3Client: { send: (...a: unknown[]) => send(...a) } }));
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
