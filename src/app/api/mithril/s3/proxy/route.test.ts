import { beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import * as Sentry from "@sentry/nextjs";

/**
 * Audit D (MITH-AUD-48): Story setup's story texts (`mithril/<project>/id-converter/source.txt` and `pending.txt`)
 * keep the same address when a story is replaced. A cached copy can then be the previous story: the browser's (the
 * proxy allowed an hour), the Next.js server's (it keeps the proxy's upstream fetch) and the CDN's (one copy per
 * compression type). So these two texts are read from the bucket, which always has the version just written, for every
 * caller, and the browser is told not to keep them. A failed read is an error, never an older copy. Every other request
 * is served as before.
 */
const mockFetch = vi.fn();
const mockSend = vi.fn();
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("@/utils/urlSafety", () => ({ assertAllowedUrl: async (url: string) => new URL(url) }));
vi.mock("@/utils/s3", () => ({ s3Client: { send: (cmd: unknown) => mockSend(cmd) } }));

const CDN = "https://cdn.example.net";
const BUCKET = "test-bucket";
/** Production serves these texts from an S3 address: NEXT_PUBLIC_PICTURES_S3 is `<bucket>.s3.<region>.amazonaws.com`. */
const PROD_BUCKET = "prod-bucket";
const S3_HOST = `https://${PROD_BUCKET}.s3.ap-northeast-2.amazonaws.com`;

async function get(query: string, { bucket = BUCKET }: { bucket?: string } = {}) {
  vi.stubEnv("NEXT_PUBLIC_VIDEOS_CLOUDFRONT", CDN);
  vi.stubEnv("NEXT_PUBLIC_AWS_BUCKET_NAME", bucket);
  vi.resetModules();
  const { GET } = await import("./route");
  return GET(new NextRequest(`http://localhost/api/mithril/s3/proxy?${query}`));
}

const url = (host: string, path: string) => `url=${encodeURIComponent(`${host}${path}`)}`;
const at = (path: string) => url(CDN, path);
const SOURCE = "/mithril/p1/id-converter/source.txt";

/**
 * How each workflow asks for a story text. RC3 Story setup adds `fresh=1`; the old workflow's Story setup (Pipeline A)
 * and the Story Adaptation chip ask without it. The sandbox stores the text's CDN address, production its S3 address.
 */
const CALLERS = [
  { caller: "RC3 Story setup, sandbox CDN address", host: CDN, fresh: true, bucket: BUCKET },
  { caller: "old workflow (Story setup, Story Adaptation chip), sandbox CDN address", host: CDN, fresh: false, bucket: BUCKET },
  { caller: "RC3 Story setup, production S3 address", host: S3_HOST, fresh: true, bucket: PROD_BUCKET },
  { caller: "old workflow (Story setup, Story Adaptation chip), production S3 address", host: S3_HOST, fresh: false, bucket: PROD_BUCKET },
] as const;
type Caller = (typeof CALLERS)[number];
const ask = (c: Caller, file: string) => get(`${url(c.host, `/mithril/p1/id-converter/${file}`)}${c.fresh ? "&fresh=1" : ""}`);

const stored = (bytes: Uint8Array) => ({
  Body: { transformToByteArray: async () => bytes },
  ContentType: "text/plain; charset=utf-8",
});
const s3Error = (name: string, httpStatusCode: number) =>
  Object.assign(new Error(`${name} from S3`), { name, $metadata: { httpStatusCode } });

beforeEach(() => {
  mockFetch.mockReset();
  mockFetch.mockImplementation(async () => new Response("cdn copy", { status: 200, headers: { "content-type": "text/plain" } }));
  vi.stubGlobal("fetch", mockFetch);
  mockSend.mockReset();
  mockSend.mockResolvedValue(stored(new TextEncoder().encode("stored story")));
  vi.mocked(Sentry.captureException).mockClear();
});

describe.each(CALLERS)("S3 proxy, Story setup's story texts: $caller", (c) => {
  it("reads source.txt and pending.txt from the bucket and tells the browser not to keep them", async () => {
    for (const file of ["source.txt", "pending.txt"]) {
      mockSend.mockClear();
      const res = await ask(c, file);
      expect(res.status).toBe(200);
      expect(await res.text()).toBe("stored story");
      expect(mockSend).toHaveBeenCalledTimes(1);
      expect(mockSend.mock.calls[0][0].input).toEqual({ Bucket: c.bucket, Key: `mithril/p1/id-converter/${file}` });
      expect(res.headers.get("Cache-Control")).toBe("no-store");
      expect(res.headers.get("Content-Type")).toBe("text/plain; charset=utf-8");
    }
    // Neither the CDN nor the server's cache of an upstream fetch is asked.
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("answers exactly the stored bytes, even when the read is a view into a larger buffer", async () => {
    const story = new TextEncoder().encode("이야기 B: 새 이야기");
    const pool = new Uint8Array(story.length + 64).fill(0x41);
    pool.set(story, 16);
    mockSend.mockResolvedValue(stored(pool.subarray(16, 16 + story.length)));
    const res = await ask(c, "source.txt");
    expect(res.headers.get("Content-Length")).toBe(String(story.length));
    expect(await res.text()).toBe("이야기 B: 새 이야기");
  });

  it("a story text missing from the bucket is a clear 404, reported, and never an older copy", async () => {
    const error = s3Error("NoSuchKey", 404);
    mockSend.mockRejectedValue(error);
    const res = await ask(c, "source.txt");
    expect(res.status).toBe(404);
    expect(await res.json()).toEqual({ error: "The story text is not in storage.", code: "story_text_not_found" });
    expect(res.headers.get("Cache-Control")).toBe("no-store");
    expect(mockFetch).not.toHaveBeenCalled();
    expect(Sentry.captureException).toHaveBeenCalledTimes(1);
    expect(Sentry.captureException).toHaveBeenCalledWith(
      error,
      expect.objectContaining({
        tags: expect.objectContaining({ code: "story_text_not_found" }),
        extra: { bucket: c.bucket, key: "mithril/p1/id-converter/source.txt" },
      })
    );
  });

  it("any other failed read is a clear 502, reported, and never an older copy", async () => {
    for (const failure of [s3Error("AccessDenied", 403), new Error("socket hang up"), "no body"] as const) {
      mockFetch.mockClear();
      vi.mocked(Sentry.captureException).mockClear();
      if (failure === "no body") mockSend.mockResolvedValue({ Body: undefined });
      else mockSend.mockRejectedValue(failure);
      const res = await ask(c, "pending.txt");
      expect(res.status).toBe(502);
      expect(await res.json()).toEqual({ error: "The story text could not be read from storage.", code: "story_text_unavailable" });
      expect(res.headers.get("Cache-Control")).toBe("no-store");
      expect(mockFetch).not.toHaveBeenCalled();
      expect(Sentry.captureException).toHaveBeenCalledTimes(1);
      expect(Sentry.captureException).toHaveBeenCalledWith(
        failure === "no body" ? expect.any(Error) : failure,
        expect.objectContaining({ tags: expect.objectContaining({ code: "story_text_unavailable" }) })
      );
    }
  });
});

describe("S3 proxy, Story setup's story texts: configuration", () => {
  it("without a text bucket configured, a CDN address is an error, not the CDN's copy", async () => {
    for (const fresh of [true, false]) {
      vi.mocked(Sentry.captureException).mockClear();
      const res = await get(`${at(SOURCE)}${fresh ? "&fresh=1" : ""}`, { bucket: "" });
      expect(res.status).toBe(500);
      expect(await res.json()).toEqual({ error: "Story text storage is not configured.", code: "story_text_unavailable" });
      expect(res.headers.get("Cache-Control")).toBe("no-store");
      expect(Sentry.captureException).toHaveBeenCalledTimes(1);
    }
    expect(mockSend).not.toHaveBeenCalled();
    expect(mockFetch).not.toHaveBeenCalled();
  });
});

describe("S3 proxy: everything else is served as before", () => {
  const LOOK_ALIKES = [
    "/mithril/p1/id-converter/job-1/converted.txt",
    "/mithril/p1/id-converter/source.txt.bak",
    "/mithril/p1/id-converter/sub/source.txt",
    "/mithril/p1%2Fx/id-converter/source.txt",
    "/mithril/p1/id-converter/Source.txt",
    "/story-adaptation/p1/job-1/source.txt",
    "/rc3/p1/job-1/source.txt",
  ];

  it("other texts on the CDN are fetched and cached exactly as before", async () => {
    for (const path of LOOK_ALIKES) {
      mockFetch.mockClear();
      const res = await get(at(path));
      expect(mockFetch).toHaveBeenCalledWith(`${CDN}${path}`, { redirect: "error" });
      expect(await res.text()).toBe("cdn copy");
      expect(res.headers.get("Cache-Control")).toBe("public, max-age=3600");
    }
    expect(mockSend).not.toHaveBeenCalled();
  });

  it("other texts at an S3 address are read as before, with the browser's hour", async () => {
    const res = await get(url(S3_HOST, "/mithril/p1/id-converter/job-1/converted.txt"));
    expect(mockSend.mock.calls[0][0].input).toEqual({ Bucket: PROD_BUCKET, Key: "mithril/p1/id-converter/job-1/converted.txt" });
    expect(await res.text()).toBe("stored story");
    expect(res.headers.get("Cache-Control")).toBe("public, max-age=3600");
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("any other fresh read skips the server cache but still goes through the CDN", async () => {
    const res = await get(`${at("/mithril/p1/id-converter/job-1/converted.txt")}&fresh=1`);
    expect(mockSend).not.toHaveBeenCalled();
    expect(mockFetch).toHaveBeenCalledWith(`${CDN}/mithril/p1/id-converter/job-1/converted.txt`, { redirect: "error", cache: "no-store" });
    expect(res.headers.get("Cache-Control")).toBe("no-store");
  });

  it("media and JSON keep their long cache", async () => {
    mockFetch.mockResolvedValue(new Response("img", { status: 200, headers: { "content-type": "image/png" } }));
    let res = await get(at("/a/b.png"));
    expect(mockFetch).toHaveBeenCalledWith(`${CDN}/a/b.png`, { redirect: "error" });
    expect(res.headers.get("Cache-Control")).toBe("public, max-age=31536000, immutable");

    mockFetch.mockResolvedValue(new Response("{}", { status: 200, headers: { "content-type": "application/json" } }));
    res = await get(at("/rc3/p1/run-1/calls/01_story.json"));
    expect(res.headers.get("Cache-Control")).toBe("public, max-age=31536000, immutable");

    mockSend.mockResolvedValue({ Body: { transformToByteArray: async () => new Uint8Array([1, 2, 3]) }, ContentType: "image/webp" });
    res = await get(url(S3_HOST, "/mithril/p1/characters/c1/profile.webp"));
    expect(mockSend.mock.calls[0][0].input).toEqual({ Bucket: PROD_BUCKET, Key: "mithril/p1/characters/c1/profile.webp" });
    expect(res.headers.get("Cache-Control")).toBe("public, max-age=31536000, immutable");
  });

  it("a CDN error is passed on as before", async () => {
    mockFetch.mockResolvedValue(new Response("nope", { status: 403 }));
    const res = await get(at("/mithril/p1/id-converter/job-1/converted.txt"));
    expect(res.status).toBe(403);
    expect(await res.json()).toEqual({ error: "Failed to fetch resource: 403" });
  });
});
