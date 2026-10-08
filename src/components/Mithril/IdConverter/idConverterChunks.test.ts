import { describe, it, expect, vi } from "vitest";
import { loadConvertedText } from "./idConverterChunks";
import type { IdConverterChunk } from "../services/firestore/types";

const chunk = (i: number, t: string): IdConverterChunk => ({
  originalIndex: i,
  originalText: "",
  translatedText: t,
  status: "completed",
});

describe("loadConvertedText", () => {
  it("fetches via the proxy when convertedTextUrl is set", async () => {
    const f = vi.fn().mockResolvedValue({ ok: true, text: async () => "from s3" });
    const out = await loadConvertedText(
      { convertedTextUrl: "https://b.s3.r.amazonaws.com/k a.txt", chunks: [chunk(0, "old")] },
      f as unknown as typeof fetch,
    );
    expect(out).toBe("from s3");
    expect(f).toHaveBeenCalledWith(
      `/api/mithril/s3/proxy?url=${encodeURIComponent("https://b.s3.r.amazonaws.com/k a.txt")}`,
    );
  });

  it("falls back to inline chunks without a url", async () => {
    const f = vi.fn();
    const out = await loadConvertedText(
      { chunks: [chunk(0, "a"), chunk(1, "b")] },
      f as unknown as typeof fetch,
    );
    expect(out).toBe("a\n\nb");
    expect(f).not.toHaveBeenCalled();
  });

  it("throws on a failed fetch and returns empty for no doc", async () => {
    const f = vi.fn().mockResolvedValue({ ok: false, status: 404 });
    await expect(
      loadConvertedText({ convertedTextUrl: "u" }, f as unknown as typeof fetch),
    ).rejects.toThrow();
    expect(await loadConvertedText(null)).toBe("");
  });
});
