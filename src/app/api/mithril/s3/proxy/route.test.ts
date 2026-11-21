import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

/**
 * Audit D (MITH-AUD-48): Story setup's story texts (`mithril/<project>/id-converter/source.txt` and `pending.txt`)
 * keep the same address when a story is replaced. A read through the CDN can then return the previous story: the CDN
 * keeps a copy per compression type, and Next.js 14 keeps the proxy's upstream fetch. `fresh=1` (opt-in) reads such a
 * text straight from the bucket, which always has the version just written. Every other request is served as before.
 */
const mockFetch = vi.fn();
const mockSend = vi.fn();
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("@/utils/urlSafety", () => ({ assertAllowedUrl: async (url: string) => new URL(url) }));
vi.mock("@/utils/s3", () => ({ s3Client: { send: (cmd: unknown) => mockSend(cmd) } }));

const CDN = "https://cdn.example.net";
const BUCKET = "test-bucket";

async function get(query: string) {
  vi.stubEnv("NEXT_PUBLIC_VIDEOS_CLOUDFRONT", CDN);
  vi.stubEnv("NEXT_PUBLIC_AWS_BUCKET_NAME", BUCKET);
  vi.resetModules();
  const { GET } = await import("./route");
  return GET(new NextRequest(`http://localhost/api/mithril/s3/proxy?${query}`));
}

const at = (path: string) => `url=${encodeURIComponent(`${CDN}${path}`)}`;
const SOURCE = "/mithril/p1/id-converter/source.txt";

beforeEach(() => {
  mockFetch.mockReset();
  mockFetch.mockResolvedValue(new Response("cdn copy", { status: 200, headers: { "content-type": "text/plain" } }));
  vi.stubGlobal("fetch", mockFetch);
  mockSend.mockReset();
  mockSend.mockResolvedValue({
    Body: { transformToByteArray: async () => new TextEncoder().encode("stored story") },
    ContentType: "text/plain; charset=utf-8",
  });
});

describe("S3 proxy: fresh reads of Story setup's texts (audit D)", () => {
  it("reads source.txt and pending.txt straight from the bucket, and tells the browser not to keep them", async () => {
    for (const file of ["source.txt", "pending.txt"]) {
      mockSend.mockClear();
      const res = await get(`${at(`/mithril/p1/id-converter/${file}`)}&fresh=1`);
      expect(res.status).toBe(200);
      expect(await res.text()).toBe("stored story");
      expect(mockSend).toHaveBeenCalledTimes(1);
      expect(mockSend.mock.calls[0][0].input).toEqual({ Bucket: BUCKET, Key: `mithril/p1/id-converter/${file}` });
      expect(res.headers.get("Cache-Control")).toBe("no-store");
    }
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("any other fresh read skips the server cache but still goes through the CDN", async () => {
    const res = await get(`${at("/mithril/p1/id-converter/job-1/converted.txt")}&fresh=1`);
    expect(mockSend).not.toHaveBeenCalled();
    expect(mockFetch).toHaveBeenCalledWith(`${CDN}/mithril/p1/id-converter/job-1/converted.txt`, { redirect: "error", cache: "no-store" });
    expect(res.headers.get("Cache-Control")).toBe("no-store");
  });

  it("without fresh=1 a story text is fetched and cached exactly as before", async () => {
    const res = await get(at(SOURCE));
    expect(mockSend).not.toHaveBeenCalled();
    expect(mockFetch).toHaveBeenCalledWith(`${CDN}${SOURCE}`, { redirect: "error" });
    expect(await res.text()).toBe("cdn copy");
    expect(res.headers.get("Cache-Control")).toBe("public, max-age=3600");
  });

  it("media keeps its long cache", async () => {
    mockFetch.mockResolvedValue(new Response("img", { status: 200, headers: { "content-type": "image/png" } }));
    const res = await get(at("/a/b.png"));
    expect(mockFetch).toHaveBeenCalledWith(`${CDN}/a/b.png`, { redirect: "error" });
    expect(res.headers.get("Cache-Control")).toBe("public, max-age=31536000, immutable");
  });
});
