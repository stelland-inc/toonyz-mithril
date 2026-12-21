import { beforeEach, describe, expect, it, vi } from "vitest";

const send = vi.fn();
vi.mock("@/utils/s3", () => ({ s3Client: { send: (...a: unknown[]) => send(...a) } }));

import { resolveImageUrl } from "./uploadDataUrl";

beforeEach(() => {
  send.mockReset();
  vi.stubEnv("NEXT_PUBLIC_AWS_BUCKET_NAME", "bucket");
  vi.stubEnv("NEXT_PUBLIC_PICTURES_S3", "cdn.example");
});

describe("resolveImageUrl", () => {
  it("uploads a data URL under the prefix and returns the CDN URL", async () => {
    const url = await resolveImageUrl("data:image/webp;base64,QUJD", "mithril/direction-test/u1");
    expect(url).toMatch(/^https:\/\/cdn\.example\/mithril\/direction-test\/u1\/[0-9a-f-]+\.webp$/);
    const cmd = send.mock.calls[0][0] as { input: { Bucket: string; Key: string; ContentType: string } };
    expect(cmd.input.Bucket).toBe("bucket");
    expect(cmd.input.Key.startsWith("mithril/direction-test/u1/")).toBe(true);
    expect(cmd.input.ContentType).toBe("image/webp");
  });

  it("returns a plain URL unchanged", async () => {
    expect(await resolveImageUrl("https://x/y.png", "p")).toBe("https://x/y.png");
    expect(send).not.toHaveBeenCalled();
  });
});
