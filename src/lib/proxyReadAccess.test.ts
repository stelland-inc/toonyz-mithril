import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * SR-1 containment (P0-3): what the S3 read proxy may read, and for whom. The project check is the real
 * `canWriteProject`; only Firestore is replaced.
 */
const projects = new Map<string, Record<string, unknown>>();
const jobs: Array<Record<string, unknown>> = [];
const reads: string[] = [];
vi.mock("@/lib/firestore", () => ({ db: { name: "db" } }));
vi.mock("firebase/firestore", () => ({
  doc: (_db: unknown, collection: string, id: string) => ({ path: `${collection}/${id}`, id }),
  getDoc: async (ref: { path: string; id: string }) => {
    reads.push(ref.path);
    const data = projects.get(ref.id);
    return { exists: () => data !== undefined, data: () => data };
  },
  collection: (_db: unknown, name: string) => ({ name }),
  where: (field: string, op: string, value: unknown) => ({ field, op, value }),
  query: (ref: { name: string }, filter: { field: string; op: string; value: unknown }) => ({ ref, filter }),
  getDocs: async (q: { ref: { name: string }; filter: { field: string; op: string; value: unknown } }) => {
    reads.push(`${q.ref.name}?${q.filter.field}${q.filter.op}${String(q.filter.value)}`);
    const matching = q.ref.name === "job_queue" && q.filter.op === "==" ? jobs.filter((j) => j[q.filter.field] === q.filter.value) : [];
    return { docs: matching.map((data) => ({ data: () => data })) };
  },
}));

import { allHosts, keyAccess, locate, mayRead, mayReadVideo, projectsOfVideoFile, proxyHosts, safeContentHeaders } from "./proxyReadAccess";

const OWNER = { userId: "u1", role: "user" };
const OTHER = { userId: "u2", role: "user" };
const ADMIN = { userId: "a1", role: "admin" };
const NO_ROLE = { userId: "u1" };

beforeEach(() => {
  projects.clear();
  jobs.length = 0;
  reads.length = 0;
  projects.set("p1", { ownerId: "u1" });
  projects.set("p2", { ownerId: "u2" });
  projects.set("legacy", { ownerId: "" });
});

const ENV = {
  NEXT_PUBLIC_AWS_BUCKET_NAME: "pictures-bucket",
  VIDEOS_BUCKET_NAME: "videos-bucket",
  AWS_S3_BUCKET: "props-bucket",
  NEXT_PUBLIC_VIDEOS_CLOUDFRONT: "https://cdn.example.net",
  NEXT_PUBLIC_PICTURES_S3: "pictures-cdn.example.net",
} as unknown as NodeJS.ProcessEnv;

describe("proxyHosts: only the app's own buckets and the videos CDN", () => {
  it("lists the three buckets at the two direct S3 host forms, and the videos CDN", () => {
    const hosts = proxyHosts(ENV);
    expect([...hosts.s3.entries()].sort()).toEqual(
      [
        ["pictures-bucket.s3.amazonaws.com", "pictures-bucket"],
        ["pictures-bucket.s3.ap-northeast-2.amazonaws.com", "pictures-bucket"],
        ["videos-bucket.s3.amazonaws.com", "videos-bucket"],
        ["videos-bucket.s3.ap-northeast-2.amazonaws.com", "videos-bucket"],
        ["props-bucket.s3.amazonaws.com", "props-bucket"],
        ["props-bucket.s3.ap-northeast-2.amazonaws.com", "props-bucket"],
      ].sort()
    );
    expect([...hosts.cdn]).toEqual(["cdn.example.net"]);
    // No path-style S3 host, no other CDN (the pictures CDN was never one of the proxy's hosts).
    expect(allHosts(hosts).has("s3.amazonaws.com")).toBe(false);
    expect(allHosts(hosts).has("s3.ap-northeast-2.amazonaws.com")).toBe(false);
    expect(allHosts(hosts).has("pictures-cdn.example.net")).toBe(false);
  });

  it("the videos and props buckets fall back to the names their routes use", () => {
    const hosts = proxyHosts({ ...ENV, VIDEOS_BUCKET_NAME: undefined, AWS_S3_BUCKET: undefined } as unknown as NodeJS.ProcessEnv);
    expect(hosts.s3.get("toonyzvideosbucket.s3.ap-northeast-2.amazonaws.com")).toBe("toonyzvideosbucket");
    expect(hosts.s3.get("toonyzbucket.s3.ap-northeast-2.amazonaws.com")).toBe("toonyzbucket");
  });

  it("a missing or malformed bucket name adds no host", () => {
    const hosts = proxyHosts({
      VIDEOS_BUCKET_NAME: "UPPER",
      AWS_S3_BUCKET: "Bad_Bucket/x",
      NEXT_PUBLIC_VIDEOS_CLOUDFRONT: "",
    } as unknown as NodeJS.ProcessEnv);
    expect(hosts.s3.size).toBe(0);
    expect(hosts.cdn.size).toBe(0);
  });

  it.each(["bad host", "https://", "https://cdn.example.net:99999", "cdn<example>.net", "%zz.example.net"])(
    "a CDN setting the URL parser refuses adds no host (gate GS-5): %s",
    (value) => {
      const hosts = proxyHosts({ ...ENV, NEXT_PUBLIC_VIDEOS_CLOUDFRONT: value } as unknown as NodeJS.ProcessEnv);
      expect(hosts.cdn.size).toBe(0);
      expect([...allHosts(hosts)].every((host) => host.endsWith(".amazonaws.com"))).toBe(true);
    }
  );

  it("a CDN host given with or without its scheme is the same host", () => {
    expect([...proxyHosts({ ...ENV, NEXT_PUBLIC_VIDEOS_CLOUDFRONT: "cdn.example.net" } as unknown as NodeJS.ProcessEnv).cdn]).toEqual([
      "cdn.example.net",
    ]);
  });
});

describe("locate: the key that is read", () => {
  const hosts = proxyHosts(ENV);
  const at = (url: string) => locate(new URL(url), hosts);

  it("a direct S3 address gives its bucket and the literal key the SDK reads, which is the key checked", () => {
    expect(at("https://pictures-bucket.s3.ap-northeast-2.amazonaws.com/mithril/p1/i2v/pages/1.webp")).toEqual({
      kind: "s3",
      bucket: "pictures-bucket",
      key: "mithril/p1/i2v/pages/1.webp",
    });
    // The SDK escapes `%` itself, so S3 reads the path's text as it is: that text is checked.
    expect(at("https://Videos-Bucket.s3.amazonaws.com/a%20b.mp4")).toEqual({ kind: "s3", bucket: "videos-bucket", key: "a%20b.mp4" });
    expect(at("https://pictures-bucket.s3.amazonaws.com/%6Dithril/p1/x.webp")).toEqual({
      kind: "s3",
      bucket: "pictures-bucket",
      key: "%6Dithril/p1/x.webp",
    });
  });

  it("the videos CDN gives the key S3 reads behind it (decoded once) and the path to send as is", () => {
    expect(at("https://cdn.example.net/projects/p1/audio/x.mp3?t=1")).toEqual({
      kind: "cdn",
      host: "cdn.example.net",
      key: "projects/p1/audio/x.mp3",
      path: "/projects/p1/audio/x.mp3",
    });
    expect(at("https://cdn.example.net/%6Dithril/p1/a%20b.webp")).toEqual({
      kind: "cdn",
      host: "cdn.example.net",
      key: "mithril/p1/a b.webp",
      path: "/%6Dithril/p1/a%20b.webp",
    });
  });

  it.each([
    "https://another-bucket.s3.ap-northeast-2.amazonaws.com/mithril/p1/a.webp", // a bucket that is not the app's
    "https://pictures-bucket.s3.us-east-1.amazonaws.com/mithril/p1/a.webp", // a region form the app never stores
    "https://s3.amazonaws.com/pictures-bucket/mithril/p1/a.webp", // path-style
    "https://s3.ap-northeast-2.amazonaws.com/pictures-bucket/mithril/p1/a.webp",
    "https://pictures-cdn.example.net/mithril/p1/a.webp",
    "https://cdn.example.net.evil.com/mithril/p1/a.webp",
    "https://evil.com/mithril/p1/a.webp",
  ])("a host that is not the app's is refused: %s", (url) => {
    expect(at(url)).toBeNull();
  });

  it.each([
    "https://cdn.example.net/mithril%2Fp2/x.webp", // an encoded slash
    "https://cdn.example.net/mithril/p1%2F..%2Fp2/x.webp",
    "https://cdn.example.net/mithril/p1/a%5Cb.webp", // an encoded backslash
    "https://cdn.example.net/mithril/p1/a%E0%A4%A.webp", // not decodable
    "https://cdn.example.net/",
  ])("a key that cannot be read safely is refused: %s", (url) => {
    expect(at(url)).toBeNull();
  });

  it("a URL is placed by its host name; a port is the URL check's to refuse, not locate's (gate GS-6)", () => {
    expect(at("https://videos-bucket.s3.amazonaws.com:8443/mithril/p1/a.mp4")).toEqual({
      kind: "s3",
      bucket: "videos-bucket",
      key: "mithril/p1/a.mp4",
    });
    expect(at("https://cdn.example.net:8443/mithril/p1/a.webp")).toMatchObject({ kind: "cdn", host: "cdn.example.net" });
  });

  it("the key checked on a direct S3 address is the one its read uses, so an escaped prefix is not a project", () => {
    expect(keyAccess(at("https://pictures-bucket.s3.amazonaws.com/%6Dithril/p1/x.webp")!.key)).toEqual({ kind: "admin" });
    expect(keyAccess(at("https://pictures-bucket.s3.amazonaws.com/mithril/p%31/x.webp")!.key)).toEqual({ kind: "invalid" });
  });

  it("the URL parser's own normalization happens before the check, so the checked key is the read key", () => {
    expect(at("https://cdn.example.net/mithril/p1/../p2/x.webp")?.key).toBe("mithril/p2/x.webp");
    expect(at("https://cdn.example.net/mithril/p1/%2e%2e/p2/x.webp")?.key).toBe("mithril/p2/x.webp");
  });
});

describe("keyAccess: who may read a key", () => {
  it.each([
    ["mithril/p1/id-converter/source.txt", "p1"],
    ["mithril/p1/i2v/pages/1.webp", "p1"],
    ["mithril/p1/videos/c1.mp4", "p1"],
    ["projects/p1/audio/muxed_s1_c1.mp4", "p1"],
    ["images/p1/x.png", "p1"],
    ["backgrounds/p1/bg1/front_1.png", "p1"],
    ["props/p1/x.png", "p1"],
    ["refs/p1/x.png", "p1"],
    ["rc3/p1/run/call.json", "p1"],
    ["story-adaptation/p1/job/source.txt", "p1"],
    ["video-splitter/p1/x.mp4", "p1"],
    ["mithril/rc3/p1/identity/x.webp", "p1"],
    ["rc3-bible/projects/p1/x.webp", "p1"],
    ["voice-bible/projects/p1/x.mp3", "p1"],
    ["mithril/story-splitter/inputs/p1/x.txt", "p1"],
    ["mithril/story-splitter/results/p1/x.json", "p1"],
    ["mithril/eval/frames/p1/x.png", "p1"],
    ["mithril/temp/video-frames/p1/x.png", "p1"],
    ["mithril/Ab_9-x/a.webp", "Ab_9-x"],
  ])("%s belongs to project %s", (key, projectId) => {
    expect(keyAccess(key)).toEqual({ kind: "project", projectId });
  });

  it.each(["sora_1700000000000_abc.mp4", "veo3_1_x.mp4", "video_1700000000.mp4", "kling_17_job-1.mp4"])(
    "%s is a root-level video file",
    (key) => {
      expect(keyAccess(key)).toEqual({ kind: "video-file", name: key });
    }
  );

  it("the anime-background tool's files need a sign-in only", () => {
    expect(keyAccess("tools/anime-bg/s1/result/r1.png")).toEqual({ kind: "signed-in" });
  });

  it.each([
    // The app's own folders under mithril/ are never projects (SR-8's reserved names).
    "mithril/temp/pixai-source/x.png",
    "mithril/temp/wan-source/x.png",
    "mithril/3d-screenshots/1-x.png",
    "mithril/story-splitter/other/p1/x",
    "mithril/eval/other/p1/x",
    "rc3-bible/series/s1/x.webp", // series-scoped: no project to check
    "voice-bible/series/s1/x.mp3",
    "tools/anime-bg/s1", // not a file of a session
    "tools/other/x.png",
    "tools/other/s1/result/r1.png", // only the anime-background tool's folder needs no more than a sign-in
    "tools/anime-bgx/s1/result/r1.png",
    "tool/anime-bg/s1/result/r1.png",
    "unknown/p1/x.png",
    "readme.txt", // root level, not a video file
    "sora_1.mp4.json",
  ])("%s is for admins only", (key) => {
    expect(keyAccess(key)).toEqual({ kind: "admin" });
  });

  it.each([
    "mithril/p1", // a project without a file
    "projects/p1",
    "mithril/rc3/p1",
    "mithril/p.1/x.webp", // not a project ID
    "mithril/p 1/x.webp",
    "mithril/한국/x.webp",
    `mithril/${"a".repeat(129)}/x.webp`,
    "mithril//p1/x.webp",
    "mithril/p1//x.webp",
    "mithril/p1/./x.webp",
    "mithril/p1/../p2/x.webp",
    "mithril/p1/a\\b.webp",
    "mithril/p1/a\nb.webp",
    "mithril/p1/a\u007fb.webp",
    "/mithril/p1/x.webp",
    "mithril/p1/x.webp/",
    "",
  ])("%j is refused", (key) => {
    expect(keyAccess(key)).toEqual({ kind: "invalid" });
  });
});

describe("mayRead: the owner or an admin, by the key's kind", () => {
  it("a project's key: its owner and admins, nobody else", async () => {
    expect(await mayRead(OWNER, "mithril/p1/i2v/pages/1.webp")).toBe(true);
    expect(await mayRead(NO_ROLE, "mithril/p1/i2v/pages/1.webp")).toBe(true);
    expect(await mayRead(ADMIN, "mithril/p1/i2v/pages/1.webp")).toBe(true);
    expect(await mayRead(OTHER, "mithril/p1/i2v/pages/1.webp")).toBe(false);
    expect(reads).toEqual(["projects/p1", "projects/p1", "projects/p1", "projects/p1"]);
  });

  it("the project checked is the one in the key", async () => {
    await mayRead(OWNER, "backgrounds/p2/bg/front.png");
    await mayRead(OWNER, "mithril/story-splitter/results/p2/x.json");
    expect(reads).toEqual(["projects/p2", "projects/p2"]);
  });

  it("a project with no owner is the admins' only; a missing project is nobody's", async () => {
    expect(await mayRead(OWNER, "mithril/legacy/a.webp")).toBe(false);
    expect(await mayRead({ userId: "", role: "user" }, "mithril/legacy/a.webp")).toBe(false);
    expect(await mayRead(ADMIN, "mithril/legacy/a.webp")).toBe(true);
    expect(await mayRead(ADMIN, "mithril/missing/a.webp")).toBe(false);
  });

  it("a root-level video file is readable by the owner of the project whose job made it", async () => {
    jobs.push({ project_id: "p1", s3_file_name: "sora_1_a.mp4" });
    expect(await mayRead(OWNER, "sora_1_a.mp4")).toBe(true);
    expect(await mayRead(OTHER, "sora_1_a.mp4")).toBe(false);
    expect(reads).toContain("job_queue?s3_file_name==sora_1_a.mp4");
  });

  it("a file with no job (the older video page's) is for admins only, without a lookup", async () => {
    expect(await mayRead(OWNER, "sora_2_b.mp4")).toBe(false);
    reads.length = 0;
    expect(await mayRead(ADMIN, "sora_2_b.mp4")).toBe(true);
    expect(reads).toEqual([]);
  });

  it("every job that names the file must be the user's", async () => {
    jobs.push({ project_id: "p1", s3_file_name: "sora_3_c.mp4" }, { project_id: "p2", s3_file_name: "sora_3_c.mp4" });
    expect(await mayRead(OWNER, "sora_3_c.mp4")).toBe(false);
    expect(await mayRead(OTHER, "sora_3_c.mp4")).toBe(false);
  });

  it("a job whose project is not a project ID gives no access", async () => {
    jobs.push({ project_id: 7, s3_file_name: "sora_4_d.mp4" }, { s3_file_name: "sora_5_e.mp4" });
    expect(await mayRead(OWNER, "sora_4_d.mp4")).toBe(false);
    expect(await mayRead(OWNER, "sora_5_e.mp4")).toBe(false);
  });

  it("projectsOfVideoFile reads job_queue by the exact file name", async () => {
    jobs.push({ project_id: "p1", s3_file_name: "sora_6_f.mp4" }, { project_id: "p2", s3_file_name: "sora_7_g.mp4" });
    expect(await projectsOfVideoFile("sora_6_f.mp4")).toEqual(["p1"]);
  });

  it("the anime-background tool's files: any signed-in user, without a lookup", async () => {
    expect(await mayRead(OTHER, "tools/anime-bg/s1/result/r1.png")).toBe(true);
    expect(reads).toEqual([]);
  });

  it("an admins-only key: admins only, whatever the role's spelling", async () => {
    expect(await mayRead(ADMIN, "mithril/temp/pixai-source/x.png")).toBe(true);
    for (const role of [undefined, "", "user", "Admin", "admin "]) {
      expect(await mayRead({ userId: "u1", role }, "mithril/temp/pixai-source/x.png")).toBe(false);
    }
    expect(reads).toEqual([]);
  });

  it("the role must be exactly \"admin\" on every kind of key (review L2)", async () => {
    for (const role of [undefined, "", "Admin", "admin ", "ADMIN", "superadmin"]) {
      const user = { userId: "u2", role };
      expect(await mayRead(user, "mithril/p1/i2v/pages/1.webp")).toBe(false); // another user's project
      expect(await mayRead(user, "sora_8_h.mp4")).toBe(false); // a video file with no job
      expect(await mayRead(user, "mithril/legacy/a.webp")).toBe(false); // an owner-less project
    }
  });

  it("a failed job_queue read is an error, never access", async () => {
    const firestore = await import("firebase/firestore");
    const spy = vi.spyOn(firestore, "getDocs").mockRejectedValueOnce(new Error("firestore down"));
    await expect(mayRead(OWNER, "sora_9_i.mp4")).rejects.toThrow("firestore down");
    spy.mockRestore();
  });

  it("a refused key is nobody's, admins included, and reads nothing", async () => {
    expect(await mayRead(ADMIN, "mithril/p1/../p2/x.webp")).toBe(false);
    expect(await mayRead(ADMIN, "mithril/p1")).toBe(false);
    expect(reads).toEqual([]);
  });
});

describe("safeContentHeaders: a stored file never runs as the app (SR-10)", () => {
  it.each([
    ["image/png", "image/png"],
    ["image/webp", "image/webp"],
    ["IMAGE/JPEG; foo=bar", "image/jpeg"],
    ["image/svg+xml", "image/svg+xml"], // inline, but sandboxed and unsniffable like every answer
    ["video/mp4", "video/mp4"],
    ["audio/mpeg", "audio/mpeg"],
    ["text/plain", "text/plain; charset=utf-8"],
    ["text/plain; charset=utf-8", "text/plain; charset=utf-8"],
    ["application/json", "application/json; charset=utf-8"],
  ])("%s is answered inline as %s", (stored, answered) => {
    expect(safeContentHeaders(stored)).toEqual({
      "Content-Type": answered,
      "X-Content-Type-Options": "nosniff",
      "Content-Security-Policy": "sandbox",
    });
  });

  it.each([
    "text/html",
    "TEXT/HTML; charset=utf-8",
    "application/xhtml+xml",
    "text/xml",
    "application/xml",
    "text/javascript",
    "application/javascript",
    "text/css",
    "application/pdf",
    "application/octet-stream",
    "binary/octet-stream",
    "multipart/x-mixed-replace",
    "text/plainx",
    "image/",
    "image/png<script>",
    "text/html, image/png", // a list: browsers may take its last type, so the whole value must match (round-2 review L1)
    "x/image/png",
    "image/png, text/html",
    "",
    null,
    undefined,
  ])("%j is answered as a download", (stored) => {
    expect(safeContentHeaders(stored)).toEqual({
      "Content-Type": "application/octet-stream",
      "Content-Disposition": "attachment",
      "X-Content-Type-Options": "nosniff",
      "Content-Security-Policy": "sandbox",
    });
  });
});

describe("mayReadVideo: the video routes' rule (P0-4)", () => {
  it("the anime-background tool's kind is admins only; everything else is mayRead", async () => {
    expect(await mayReadVideo(OTHER, "tools/anime-bg/s1/result/r1.mp4")).toBe(false);
    expect(await mayReadVideo({ userId: "u2", role: "Admin" }, "tools/anime-bg/s1/result/r1.mp4")).toBe(false);
    expect(await mayReadVideo(ADMIN, "tools/anime-bg/s1/result/r1.mp4")).toBe(true);
    expect(await mayRead(OTHER, "tools/anime-bg/s1/result/r1.mp4")).toBe(true); // the proxy keeps the owner's P0-3 choice
    expect(await mayReadVideo(OWNER, "projects/p1/rc3/run/cuts/a.mp4")).toBe(true);
    expect(await mayReadVideo(OTHER, "projects/p1/rc3/run/cuts/a.mp4")).toBe(false);
    expect(await mayReadVideo(OWNER, "unknown/x.mp4")).toBe(false);
  });
});
