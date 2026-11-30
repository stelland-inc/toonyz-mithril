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
const mockSession = vi.fn();
/**
 * P0-4b (P0-7 review P7-L1): the URL check is the real one (`urlSafety.ts`: https only, no port but 443, no
 * credentials, the exact host list, no private address), so the route's tests see its port, protocol and address
 * rules. Only the name lookup is replaced (a public test address by default), so no test reaches the network.
 */
const mockLookup = vi.fn(async (_host: string, _options?: unknown) => [{ address: "203.0.113.10", family: 4 }]);
vi.mock("node:dns/promises", () => ({ lookup: (host: string, options: unknown) => mockLookup(host, options) }));
const mockAssertAllowedUrl = vi.fn(async (url: string, options?: unknown) => {
  const { assertAllowedUrl } = await vi.importActual<typeof import("@/utils/urlSafety")>("@/utils/urlSafety");
  return assertAllowedUrl(url, options as Parameters<typeof assertAllowedUrl>[1]);
});
vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));
vi.mock("@/utils/urlSafety", () => ({ assertAllowedUrl: (url: string, options: unknown) => mockAssertAllowedUrl(url, options) }));
vi.mock("@/utils/s3", () => ({ s3Client: { send: (cmd: unknown) => mockSend(cmd) } }));
vi.mock("@/lib/mithrilAuth", () => ({ getCurrentSession: () => mockSession() }));
/**
 * SR-1 (P0-3): the proxy reads only for a session, and only keys of its user's projects. The real access module and
 * `canWriteProject` run; only Firestore is replaced (projects by ID, `job_queue` by file name).
 */
const projects = new Map<string, Record<string, unknown>>();
const jobs: Array<Record<string, unknown>> = [];
const firestoreReads: string[] = [];
let firestoreFails = false;
vi.mock("@/lib/firestore", () => ({ db: {} }));
vi.mock("firebase/firestore", () => ({
  doc: (_db: unknown, collection: string, id: string) => ({ path: `${collection}/${id}`, id }),
  getDoc: async (ref: { path: string; id: string }) => {
    firestoreReads.push(ref.path);
    if (firestoreFails) throw new Error("firestore down");
    const data = projects.get(ref.id);
    return { exists: () => data !== undefined, data: () => data };
  },
  collection: (_db: unknown, name: string) => ({ name }),
  where: (field: string, op: string, value: unknown) => ({ field, op, value }),
  query: (ref: { name: string }, filter: { field: string; value: unknown }) => ({ ref, filter }),
  getDocs: async (q: { ref: { name: string }; filter: { field: string; value: unknown } }) => {
    firestoreReads.push(`${q.ref.name}?${q.filter.field}=${String(q.filter.value)}`);
    return { docs: jobs.filter((j) => j[q.filter.field] === q.filter.value).map((data) => ({ data: () => data })) };
  },
}));
const OWNER = { userId: "u1", email: "", role: "user" };
const OTHER = { userId: "u2", email: "", role: "user" };
const ADMIN = { userId: "a1", email: "", role: "admin" };

const CDN = "https://cdn.example.net";
const BUCKET = "test-bucket";
/** Production serves these texts from an S3 address: NEXT_PUBLIC_PICTURES_S3 is `<bucket>.s3.<region>.amazonaws.com`. */
const PROD_BUCKET = "prod-bucket";
const S3_HOST = `https://${PROD_BUCKET}.s3.ap-northeast-2.amazonaws.com`;

async function get(query: string, { bucket = BUCKET }: { bucket?: string } = {}) {
  vi.stubEnv("NEXT_PUBLIC_VIDEOS_CLOUDFRONT", CDN);
  vi.stubEnv("NEXT_PUBLIC_AWS_BUCKET_NAME", bucket);
  vi.stubEnv("VIDEOS_BUCKET_NAME", "videos-bucket");
  vi.stubEnv("AWS_S3_BUCKET", "props-bucket");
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
// The bucket the caller's address names is the app's configured pictures bucket (SR-1: no other bucket is read).
const ask = (c: Caller, file: string) =>
  get(`${url(c.host, `/mithril/p1/id-converter/${file}`)}${c.fresh ? "&fresh=1" : ""}`, { bucket: c.bucket });

const stored = (bytes: Uint8Array) => ({
  Body: { transformToByteArray: async () => bytes },
  ContentType: "text/plain; charset=utf-8",
});
const s3Error = (name: string, httpStatusCode: number) =>
  Object.assign(new Error(`${name} from S3`), { name, $metadata: { httpStatusCode } });

beforeEach(() => {
  mockSession.mockReset();
  mockSession.mockResolvedValue(OWNER);
  mockAssertAllowedUrl.mockClear();
  mockLookup.mockClear();
  projects.clear();
  projects.set("p1", { ownerId: "u1" });
  projects.set("p2", { ownerId: "u2" });
  projects.set("legacy", { ownerId: "" });
  jobs.length = 0;
  firestoreReads.length = 0;
  firestoreFails = false;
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
      expect(res.headers.get("Cache-Control")).toBe("private, max-age=3600");
    }
    expect(mockSend).not.toHaveBeenCalled();
  });

  it("other texts at an S3 address are read as before, with the browser's hour", async () => {
    const res = await get(url(S3_HOST, "/mithril/p1/id-converter/job-1/converted.txt"), { bucket: PROD_BUCKET });
    expect(mockSend.mock.calls[0][0].input).toEqual({ Bucket: PROD_BUCKET, Key: "mithril/p1/id-converter/job-1/converted.txt" });
    expect(await res.text()).toBe("stored story");
    expect(res.headers.get("Cache-Control")).toBe("private, max-age=3600");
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
    let res = await get(at("/backgrounds/p1/bg-1/front.png"));
    expect(mockFetch).toHaveBeenCalledWith(`${CDN}/backgrounds/p1/bg-1/front.png`, { redirect: "error" });
    expect(res.headers.get("Cache-Control")).toBe("private, max-age=31536000, immutable");

    mockFetch.mockResolvedValue(new Response("{}", { status: 200, headers: { "content-type": "application/json" } }));
    res = await get(at("/rc3/p1/run-1/calls/01_story.json"));
    expect(res.headers.get("Cache-Control")).toBe("private, max-age=31536000, immutable");

    mockSend.mockResolvedValue({ Body: { transformToByteArray: async () => new Uint8Array([1, 2, 3]) }, ContentType: "image/webp" });
    res = await get(url(S3_HOST, "/mithril/p1/characters/c1/profile.webp"), { bucket: PROD_BUCKET });
    expect(mockSend.mock.calls[0][0].input).toEqual({ Bucket: PROD_BUCKET, Key: "mithril/p1/characters/c1/profile.webp" });
    expect(res.headers.get("Cache-Control")).toBe("private, max-age=31536000, immutable");
  });

  it("a CDN error is passed on as before", async () => {
    mockFetch.mockResolvedValue(new Response("nope", { status: 403 }));
    const res = await get(at("/mithril/p1/id-converter/job-1/converted.txt"));
    expect(res.status).toBe(403);
    expect(await res.json()).toEqual({ error: "Failed to fetch resource: 403" });
  });
});

describe("SR-1 (P0-3): a session, the app's own hosts, and only the user's projects", () => {
  const VIDEOS_HOST = "https://videos-bucket.s3.ap-northeast-2.amazonaws.com";
  const nothingRead = () => {
    expect(mockSend).not.toHaveBeenCalled();
    expect(mockFetch).not.toHaveBeenCalled();
  };
  const refusedPlainly = async (res: Response, status: number) => {
    expect(res.status).toBe(status);
    expect(res.headers.get("Cache-Control")).toBe("no-store");
    expect(res.headers.get("Access-Control-Allow-Origin")).toBeNull();
    const body = JSON.stringify(await res.json());
    expect(body).not.toMatch(/mithril|p1|p2|bucket|sora_/); // the key is never echoed
  };

  it("without a session: 401 before the URL is read, nothing is read, nothing is looked up", async () => {
    mockSession.mockResolvedValue(null);
    for (const query of [at("/mithril/p1/i2v/pages/1.webp"), at(SOURCE), "", "url=not-a-url"]) {
      await refusedPlainly(await get(query), 401);
    }
    nothingRead();
    expect(firestoreReads).toEqual([]);
    expect(mockAssertAllowedUrl).not.toHaveBeenCalled();
  });

  it("another user's project: 403 and nothing read, on the CDN and at S3, story texts included", async () => {
    mockSession.mockResolvedValue(OTHER);
    await refusedPlainly(await get(at("/mithril/p1/i2v/pages/1.webp")), 403);
    await refusedPlainly(await get(url(S3_HOST, "/mithril/p1/characters/c1/profile.webp"), { bucket: PROD_BUCKET }), 403);
    await refusedPlainly(await get(at(SOURCE)), 403);
    await refusedPlainly(await get(`${url(S3_HOST, "/mithril/p1/id-converter/pending.txt")}&fresh=1`, { bucket: PROD_BUCKET }), 403);
    await refusedPlainly(await get(at("/backgrounds/p1/bg-1/front.png")), 403);
    nothingRead();
    expect(firestoreReads.every((r) => r === "projects/p1")).toBe(true);
  });

  it("the project checked is the one in the key the proxy reads", async () => {
    const res = await get(at("/mithril/p1/../p2/x.webp")); // the URL parser makes this mithril/p2/x.webp
    expect(res.status).toBe(403);
    expect(firestoreReads).toEqual(["projects/p2"]);
    nothingRead();
  });

  it("an admin may read any existing project's key, the owner-less ones included", async () => {
    mockSession.mockResolvedValue(ADMIN);
    expect((await get(at("/mithril/p1/i2v/pages/1.webp"))).status).toBe(200);
    expect((await get(at("/mithril/legacy/i2v/pages/1.webp"))).status).toBe(200);
    expect((await get(at("/mithril/missing/i2v/pages/1.webp"))).status).toBe(403);
  });

  it.each([
    "https://another-bucket.s3.ap-northeast-2.amazonaws.com/mithril/p1/a.webp",
    "https://s3.amazonaws.com/test-bucket/mithril/p1/a.webp",
    "https://s3.ap-northeast-2.amazonaws.com/test-bucket/mithril/p1/a.webp",
    "https://test-bucket.s3.us-east-1.amazonaws.com/mithril/p1/a.webp",
    "https://evil.example.com/mithril/p1/a.webp",
    "https://cdn.example.net.evil.example.com/mithril/p1/a.webp",
  ])("a host that is not the app's is refused before any lookup: %s", async (address) => {
    await refusedPlainly(await get(`url=${encodeURIComponent(address)}`), 403);
    nothingRead();
    expect(firestoreReads).toEqual([]);
    expect(mockAssertAllowedUrl).not.toHaveBeenCalled();
  });

  it("the URL check gets only the app's exact hosts, no suffix", async () => {
    await get(at("/mithril/p1/i2v/pages/1.webp"));
    const options = mockAssertAllowedUrl.mock.calls[0][1] as { allowedHostSuffixes: string[]; allowedHostnames: Set<string> };
    expect(options.allowedHostSuffixes).toEqual([]);
    expect([...options.allowedHostnames].sort()).toEqual(
      [
        "cdn.example.net",
        "test-bucket.s3.amazonaws.com",
        "test-bucket.s3.ap-northeast-2.amazonaws.com",
        "videos-bucket.s3.amazonaws.com",
        "videos-bucket.s3.ap-northeast-2.amazonaws.com",
        "props-bucket.s3.amazonaws.com",
        "props-bucket.s3.ap-northeast-2.amazonaws.com",
      ].sort()
    );
  });

  it.each(["/mithril/p1%2Fx/id-converter/source.txt", "/mithril%2Fp1/a.webp", "/mithril/p1/a%5C..%5Cb.webp", "/mithril/p1/a%E0%A4%A.webp"])(
    "a key that cannot be read safely is refused: %s",
    async (path) => {
      await refusedPlainly(await get(at(path)), 403);
      nothingRead();
    }
  );

  it("a malformed URL is a 400, after the session", async () => {
    const res = await get("url=not-a-url");
    expect(res.status).toBe(400);
    nothingRead();
  });

  it("a root-level video file: the owner of the project whose job made it; a file with no job is the admins'", async () => {
    jobs.push({ project_id: "p1", s3_file_name: "sora_1_a.mp4" });
    mockFetch.mockImplementation(async () => new Response("mp4", { status: 200, headers: { "content-type": "video/mp4" } }));
    expect((await get(at("/sora_1_a.mp4"))).status).toBe(200);
    mockSession.mockResolvedValue(OTHER);
    expect((await get(at("/sora_1_a.mp4"))).status).toBe(403);
    mockSession.mockResolvedValue(OWNER);
    expect((await get(at("/sora_2_old-page.mp4"))).status).toBe(403);
    mockSession.mockResolvedValue(ADMIN);
    expect((await get(at("/sora_2_old-page.mp4"))).status).toBe(200);
  });

  it("a video in the videos bucket is read with the SDK for its project's owner", async () => {
    const res = await get(url(VIDEOS_HOST, "/mithril/p1/videos/c1.mp4"));
    expect(res.status).toBe(200);
    expect(mockSend.mock.calls[0][0].input).toEqual({ Bucket: "videos-bucket", Key: "mithril/p1/videos/c1.mp4" });
  });

  it("an S3 key is checked and read in the URL's own form (the SDK sends it literally)", async () => {
    await get(url(VIDEOS_HOST, "/mithril/p1/i2v/pages/a%20b.webp"));
    expect(mockSend.mock.calls[0][0].input).toEqual({ Bucket: "videos-bucket", Key: "mithril/p1/i2v/pages/a%20b.webp" });
    expect(firestoreReads).toEqual(["projects/p1"]);
  });

  it("the anime-background tool's files: any signed-in user", async () => {
    mockSession.mockResolvedValue(OTHER);
    expect((await get(at("/tools/anime-bg/s1/result/r1.png"))).status).toBe(200);
  });

  it("a key of no project (the app's own folders, unknown prefixes): admins only", async () => {
    for (const path of ["/mithril/temp/pixai-source/x.png", "/mithril/3d-screenshots/1-x.png", "/a/b.png", "/rc3-bible/series/s1/x.webp"]) {
      mockSession.mockResolvedValue(OWNER);
      await refusedPlainly(await get(at(path)), 403);
      mockSession.mockResolvedValue(ADMIN);
      expect((await get(at(path))).status).toBe(200);
    }
  });

  it("no CORS grant on any answer; a granted answer is private to the user", async () => {
    const ok = await get(at("/mithril/p1/i2v/pages/1.webp"));
    expect(ok.status).toBe(200);
    expect(ok.headers.get("Access-Control-Allow-Origin")).toBeNull();
    expect(ok.headers.get("Cache-Control")).toMatch(/^private, /);
    const story = await get(at(SOURCE));
    expect(story.headers.get("Access-Control-Allow-Origin")).toBeNull();
    const { OPTIONS } = await import("./route");
    const preflight = await OPTIONS();
    expect(preflight.status).toBe(204);
    expect(preflight.headers.get("Access-Control-Allow-Origin")).toBeNull();
  });

  it("when the ownership read fails, the answer is an error and nothing is read", async () => {
    firestoreFails = true;
    const res = await get(at("/mithril/p1/i2v/pages/1.webp"));
    expect(res.status).toBe(500);
    nothingRead();
  });

  it("the key checked on a direct S3 address is exactly the key S3 is asked for (review M1)", async () => {
    // `%6D` is `m`: decoded this would be mithril/p1/x.webp, but the SDK sends the text as it is.
    mockSession.mockResolvedValue(OWNER);
    await refusedPlainly(await get(url(VIDEOS_HOST, "/%6Dithril/p1/x.webp")), 403);
    expect(firestoreReads).toEqual([]); // placed as an admins-only key, not as project p1
    mockSession.mockResolvedValue(ADMIN);
    expect((await get(url(VIDEOS_HOST, "/%6Dithril/p1/x.webp"))).status).toBe(200);
    expect(mockSend.mock.calls[0][0].input).toEqual({ Bucket: "videos-bucket", Key: "%6Dithril/p1/x.webp" });
    mockSend.mockClear();
    await refusedPlainly(await get(url(VIDEOS_HOST, "/mithril/p%31/x.webp")), 403); // not a project ID as read
    expect(mockSend).not.toHaveBeenCalled();
  });

  it("a story-text address with an escape at S3 is checked and read on the same literal key (round-2 review L1)", async () => {
    // Decoded this would be the fixed story text; as read by the SDK it is another key, so it is no story text either.
    const res = await get(url(VIDEOS_HOST, "/mithril/p1/id-converter/source%2Etxt"));
    expect(res.status).toBe(200);
    expect(firestoreReads).toEqual(["projects/p1"]);
    expect(mockSend).toHaveBeenCalledTimes(1);
    expect(mockSend.mock.calls[0][0].input).toEqual({ Bucket: "videos-bucket", Key: "mithril/p1/id-converter/source%2Etxt" });
  });

  it("the CDN is sent the path exactly as checked, escapes included (review L2, H1)", async () => {
    const res = await get(at("/%6Dithril/p1/a%20b.webp"));
    expect(res.status).toBe(200);
    expect(firestoreReads).toEqual(["projects/p1"]);
    expect(mockFetch).toHaveBeenCalledWith(`${CDN}/%6Dithril/p1/a%20b.webp`, { redirect: "error" });
  });

  it("errors carry a fixed message and are never cached (review L1)", async () => {
    firestoreFails = true;
    const failed = await get(at("/mithril/p1/i2v/pages/1.webp"));
    expect(failed.status).toBe(500);
    expect(failed.headers.get("Cache-Control")).toBe("no-store");
    expect(await failed.json()).toEqual({ error: "The resource could not be read." });
    firestoreFails = false;
    const missing = await get("");
    expect(missing.status).toBe(400);
    expect(missing.headers.get("Cache-Control")).toBe("no-store");
    mockFetch.mockResolvedValue(new Response("nope", { status: 404 }));
    const passed = await get(at("/mithril/p1/i2v/pages/1.webp"));
    expect(passed.status).toBe(404);
    expect(passed.headers.get("Cache-Control")).toBe("no-store");
  });

  it("a failed job_queue read fails closed: an error, nothing read (review L2)", async () => {
    const firestore = await import("firebase/firestore");
    const spy = vi.spyOn(firestore, "getDocs").mockRejectedValueOnce(new Error("firestore down"));
    const res = await get(at("/sora_1_a.mp4"));
    expect(res.status).toBe(500);
    expect(JSON.stringify(await res.json())).not.toContain("firestore down");
    nothingRead();
    spy.mockRestore();
  });

  it("a stored page is answered as a download, on the CDN, at S3 and for story texts (SR-10)", async () => {
    const download = (res: Response) => {
      expect(res.status).toBe(200);
      expect(res.headers.get("Content-Type")).toBe("application/octet-stream");
      expect(res.headers.get("Content-Disposition")).toBe("attachment");
      expect(res.headers.get("X-Content-Type-Options")).toBe("nosniff");
      expect(res.headers.get("Content-Security-Policy")).toBe("sandbox");
    };
    mockSession.mockResolvedValue(OTHER); // any signed-in user may read the anime-background tool's files
    mockFetch.mockImplementation(async () => new Response("<script>x</script>", { status: 200, headers: { "content-type": "text/html" } }));
    download(await get(at("/tools/anime-bg/s1/result/r1.png")));
    mockSession.mockResolvedValue(OWNER);
    mockSend.mockResolvedValue({ Body: { transformToByteArray: async () => new Uint8Array([60]) }, ContentType: "text/html; charset=utf-8" });
    download(await get(url(VIDEOS_HOST, "/mithril/p1/i2v/pages/1.png")));
    mockSend.mockResolvedValue({ Body: { transformToByteArray: async () => new Uint8Array([60]) }, ContentType: "application/xhtml+xml" });
    download(await get(at(SOURCE)));
    mockSend.mockResolvedValue({ Body: { transformToByteArray: async () => new Uint8Array([60]) } }); // no type at all
    download(await get(url(VIDEOS_HOST, "/mithril/p1/i2v/pages/2.png")));
    // A fresh read keeps the same headers (round-2 review L1).
    download(await get(`${at("/tools/anime-bg/s1/result/r1.png")}&fresh=1`));
    mockSend.mockResolvedValue({ Body: { transformToByteArray: async () => new Uint8Array([60]) }, ContentType: "text/html" });
    const freshS3 = await get(`${url(VIDEOS_HOST, "/mithril/p1/i2v/pages/3.png")}&fresh=1`);
    download(freshS3);
    expect(freshS3.headers.get("Cache-Control")).toBe("no-store");
  });

  it("images, video, plain text and JSON stay inline, but sandboxed and unsniffable (SR-10)", async () => {
    for (const [stored, answered] of [
      ["image/png", "image/png"],
      ["video/mp4", "video/mp4"],
      ["text/plain", "text/plain; charset=utf-8"],
      ["application/json", "application/json; charset=utf-8"],
    ]) {
      mockFetch.mockImplementation(async () => new Response("x", { status: 200, headers: { "content-type": stored } }));
      const res = await get(at("/mithril/p1/i2v/pages/1.webp"));
      expect(res.headers.get("Content-Type")).toBe(answered);
      expect(res.headers.get("Content-Disposition")).toBeNull();
      expect(res.headers.get("X-Content-Type-Options")).toBe("nosniff");
      expect(res.headers.get("Content-Security-Policy")).toBe("sandbox");
    }
    const story = await get(at(SOURCE));
    expect(story.headers.get("Content-Type")).toBe("text/plain; charset=utf-8");
    expect(story.headers.get("Content-Security-Policy")).toBe("sandbox");
  });

  it("a refusal is logged with its reason and the user, never the key", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    mockSession.mockResolvedValue(OTHER);
    await get(at("/mithril/p1/i2v/pages/1.webp"));
    expect(warn).toHaveBeenCalledTimes(1);
    expect(warn.mock.calls[0]).toHaveLength(1);
    expect(warn.mock.calls[0][0]).toBe("[s3-proxy] refused (no access to this key) user=u2");
    warn.mockRestore();
  });

  describe("the real URL check runs between the two host checks (P0-7 review P7-L1)", () => {
    it.each([
      ["another port on the CDN", "https://cdn.example.net:8443/mithril/p1/i2v/pages/1.webp"],
      ["another port at S3", "https://test-bucket.s3.amazonaws.com:8443/mithril/p1/i2v/pages/1.webp"],
      ["plain http", "http://cdn.example.net/mithril/p1/i2v/pages/1.webp"],
      ["credentials in the address", "https://user:secret@cdn.example.net/mithril/p1/i2v/pages/1.webp"],
    ])("%s: refused by the URL check, nothing read or fetched", async (_case, address) => {
      const error = vi.spyOn(console, "error").mockImplementation(() => {});
      await refusedPlainly(await get(`url=${encodeURIComponent(address)}`), 500);
      expect(mockAssertAllowedUrl).toHaveBeenCalledTimes(1);
      nothingRead();
      error.mockRestore();
    });

    it("an app host whose name resolves to a private address: refused, nothing fetched", async () => {
      const error = vi.spyOn(console, "error").mockImplementation(() => {});
      mockLookup.mockResolvedValueOnce([{ address: "10.0.0.8", family: 4 }]);
      await refusedPlainly(await get(at("/mithril/p1/i2v/pages/1.webp")), 500);
      expect(mockLookup).toHaveBeenCalledWith("cdn.example.net", { all: true });
      nothingRead();
      error.mockRestore();
    });

    it("the default port is the same address: the CDN is fetched on its own host, without a port", async () => {
      mockFetch.mockResolvedValue(new Response("img", { status: 200, headers: { "content-type": "image/png" } }));
      const res = await get(`url=${encodeURIComponent("https://cdn.example.net:443/mithril/p1/i2v/pages/1.webp")}`);
      expect(res.status).toBe(200);
      expect(mockFetch).toHaveBeenCalledTimes(1);
      expect(String(mockFetch.mock.calls[0][0])).toBe("https://cdn.example.net/mithril/p1/i2v/pages/1.webp");
    });
  });
});
