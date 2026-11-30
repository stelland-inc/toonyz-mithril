import { describe, expect, it, vi } from "vitest";
import { PutObjectCommand } from "@aws-sdk/client-s3";

/**
 * P0-4b (Phase 0): `/api/audio/export-with-audio` checks `ttsAudioKey(…)` before anything is synthesized, so the speech
 * file must be written to exactly that key. The speech service and S3 are replaced; nothing leaves the process.
 */
const sent: unknown[] = [];
vi.mock("@/utils/s3", () => ({ s3Client: { send: async (cmd: unknown) => (sent.push(cmd), {}) } }));
const mockFetch = vi.fn(async () => new Response(new Uint8Array([1, 2, 3]), { status: 200 }));
vi.stubGlobal("fetch", mockFetch);

describe("synthesizeDialogue and ttsAudioKey (P0-4b)", () => {
  it("writes the speech file to ttsAudioKey and returns that key", async () => {
    const { synthesizeDialogue, ttsAudioKey } = await import("./tts");
    expect(ttsAudioKey("p1", 2, 3)).toBe("projects/p1/audio/s2_c3.mp3");
    const result = await synthesizeDialogue("Hello.", "voice-1", "p1", 2, 3, "test-key-not-real");
    expect(mockFetch).toHaveBeenCalledTimes(1);
    const puts = sent.filter((cmd) => cmd instanceof PutObjectCommand).map((cmd) => (cmd as PutObjectCommand).input.Key);
    expect(puts).toEqual([ttsAudioKey("p1", 2, 3)]);
    expect(result.s3FileName).toBe(ttsAudioKey("p1", 2, 3));
  });
});
