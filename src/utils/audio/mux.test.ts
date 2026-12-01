import { beforeEach, describe, expect, it, vi } from "vitest";
import { GetObjectCommand, PutObjectCommand } from "@aws-sdk/client-s3";

/**
 * P0-4b (Phase 0): both audio routes check `muxedVideoKey(…)` before the mux runs, so the helper must write to exactly
 * that key, and read exactly the two keys it is given. S3 and FFmpeg are replaced; nothing leaves the process.
 */
const sent: unknown[] = [];
vi.mock("@/utils/s3", () => ({
  s3Client: {
    send: async (cmd: { input: { Key: string } }) => {
      sent.push(cmd);
      return { Body: { transformToByteArray: async () => new TextEncoder().encode(cmd.input.Key) } };
    },
  },
}));
vi.mock("ffmpeg-static", () => ({ default: "/usr/bin/ffmpeg" }));
vi.mock("fluent-ffmpeg", async () => {
  const { writeFileSync } = await vi.importActual<typeof import("fs")>("fs");
  const command = () => {
    let output = "";
    const handlers: Record<string, () => void> = {};
    const chain = {
      input: () => chain,
      outputOptions: () => chain,
      output: (path: string) => ((output = path), chain),
      on: (event: string, handler: () => void) => ((handlers[event] = handler), chain),
      run: () => {
        writeFileSync(output, "muxed");
        handlers.end?.();
      },
    };
    return chain;
  };
  return { default: Object.assign(command, { setFfmpegPath: () => {} }) };
});

beforeEach(() => {
  sent.length = 0;
});

describe("muxVideoAudio and muxedVideoKey (P0-4b)", () => {
  it("reads exactly the two keys it is given and writes the copy to muxedVideoKey", async () => {
    const { muxVideoAudio, muxedVideoKey } = await import("./mux");
    expect(muxedVideoKey("p1", 2, 3)).toBe("projects/p1/audio/muxed_s2_c3.mp4");
    const result = await muxVideoAudio("mithril/p1/videos/c1.mp4", "projects/p1/audio/s2_c3.mp3", "p1", 2, 3);
    const keys = (kind: unknown) =>
      sent.filter((cmd) => cmd instanceof (kind as typeof GetObjectCommand)).map((cmd) => (cmd as GetObjectCommand).input.Key);
    expect(keys(GetObjectCommand).sort()).toEqual(["mithril/p1/videos/c1.mp4", "projects/p1/audio/s2_c3.mp3"]);
    expect(keys(PutObjectCommand)).toEqual([muxedVideoKey("p1", 2, 3)]);
    expect(result.muxedS3FileName).toBe(muxedVideoKey("p1", 2, 3));
  });
});
