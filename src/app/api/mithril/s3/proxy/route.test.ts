import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

/**
 * Audit D (MITH-AUD-48): a stored story text is read again after "Apply changes" from the same address. Next.js 14
 * keeps the proxy's upstream `fetch` in its data cache, so without `fresh=1` the proxy can answer with the previous
 * story even when the browser skips its own cache. `fresh=1` is opt-in; every other request is served as before.
 */
const mockFetch = vi.fn();
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("@/utils/urlSafety", () => ({ assertAllowedUrl: async (url: string) => new URL(url) }));
vi.mock("@/utils/s3", () => ({ s3Client: { send: vi.fn() } }));

const CDN = "https://cdn.example.net";

async function get(query: string) {
  vi.stubEnv("NEXT_PUBLIC_VIDEOS_CLOUDFRONT", CDN);
  vi.resetModules();
  const { GET } = await import("./route");
  return GET(new NextRequest(`http://localhost/api/mithril/s3/proxy?${query}`));
}

const story = `url=${encodeURIComponent(`${CDN}/mithril/p1/id-converter/source.txt`)}`;

beforeEach(() => {
  mockFetch.mockReset();
  mockFetch.mockResolvedValue(new Response("story text", { status: 200, headers: { "content-type": "text/plain" } }));
  vi.stubGlobal("fetch", mockFetch);
});

describe("S3 proxy: fresh reads (audit D)", () => {
  it("fresh=1 skips the server's cache and tells the browser not to keep the answer", async () => {
    const res = await get(`${story}&fresh=1`);
    expect(res.status).toBe(200);
    expect(await res.text()).toBe("story text");
    expect(mockFetch).toHaveBeenCalledWith(`${CDN}/mithril/p1/id-converter/source.txt`, { redirect: "error", cache: "no-store" });
    expect(res.headers.get("Cache-Control")).toBe("no-store");
  });

  it("without fresh=1 a text is fetched and cached exactly as before", async () => {
    const res = await get(story);
    expect(mockFetch).toHaveBeenCalledWith(`${CDN}/mithril/p1/id-converter/source.txt`, { redirect: "error" });
    expect(res.headers.get("Cache-Control")).toBe("public, max-age=3600");
  });

  it("media keeps its long cache", async () => {
    mockFetch.mockResolvedValue(new Response("img", { status: 200, headers: { "content-type": "image/png" } }));
    const res = await get(`url=${encodeURIComponent(`${CDN}/a/b.png`)}`);
    expect(mockFetch).toHaveBeenCalledWith(`${CDN}/a/b.png`, { redirect: "error" });
    expect(res.headers.get("Cache-Control")).toBe("public, max-age=31536000, immutable");
  });
});
