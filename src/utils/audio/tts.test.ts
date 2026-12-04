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
    const result = await synthesizeDialogue("Hello.", "21m00Tcm4TlvDq8ikWAM", "p1", 2, 3, "test-key-not-real");
    expect(mockFetch).toHaveBeenCalledTimes(1);
    const puts = sent.filter((cmd) => cmd instanceof PutObjectCommand).map((cmd) => (cmd as PutObjectCommand).input.Key);
    expect(puts).toEqual([ttsAudioKey("p1", 2, 3)]);
    expect(result.s3FileName).toBe(ttsAudioKey("p1", 2, 3));
  });

  it("calls the speech service on the voice's own path (P4b-L2)", async () => {
    mockFetch.mockClear();
    const { synthesizeDialogue } = await import("./tts");
    await synthesizeDialogue("Hello.", "21m00Tcm4TlvDq8ikWAM", "p1", 0, 0, "test-key-not-real");
    expect(mockFetch).toHaveBeenCalledTimes(1);
    expect(String((mockFetch.mock.calls[0] as unknown[])[0])).toBe("https://api.elevenlabs.io/v1/text-to-speech/21m00Tcm4TlvDq8ikWAM");
  });

  it.each([
    ["a climbing path", "../../v1/user"],
    ["a folder", "a/b"],
    ["an encoded dot segment", "%2e%2e"],
    ["a dot segment", ".."],
    ["a query", "abc?x=1"],
    ["a hyphen", "voice-1"],
    ["nothing", ""],
    ["65 characters", "a".repeat(65)],
    ["not text", 7],
  ])("refuses a voice ID with %s before any call or write (P4b-L2)", async (_case, voiceId) => {
    mockFetch.mockClear();
    sent.length = 0;
    const { synthesizeDialogue } = await import("./tts");
    await expect(synthesizeDialogue("Hello.", voiceId as string, "p1", 0, 0, "test-key-not-real")).rejects.toThrow(
      "The voice ID is malformed"
    );
    expect(mockFetch).not.toHaveBeenCalled();
    expect(sent).toEqual([]);
  });

  it("accepts the longest allowed voice ID (64 letters and digits)", async () => {
    mockFetch.mockClear();
    const { synthesizeDialogue } = await import("./tts");
    await synthesizeDialogue("Hello.", "A1".repeat(32), "p1", 0, 0, "test-key-not-real");
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });
});
