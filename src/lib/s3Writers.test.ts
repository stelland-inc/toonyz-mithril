import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * M1 U3 (security): a tripwire over every file in `src/` that writes, deletes, copies or presigns S3 objects.
 *
 * U3 trusts what lies under `mithril/{project}/id-converter/` in the pictures bucket (`NEXT_PUBLIC_AWS_BUCKET_NAME`):
 * the story's originals, and a conversion's chunks and tag reports. Every writer below was reviewed for whether a
 * browser can reach that place through it. Each one is either:
 *
 * - **gated:** signed in, the project's owner or an admin, and a key rule that keeps it out of `id-converter/`'s server
 *   files. Every mutating handler of the file is gated before its first write;
 * - or it **writes elsewhere:** another fixed prefix, or the videos bucket.
 *
 * Pinned, for each file: how many times it names an S3 write (a command, a method, a presigner; imports and re-exports
 * included), and for gated files its exported handlers, each asking for the session and the project before its first
 * write (a direct one, or a call of the file's own function that writes). A file outside the table that names a write
 * at all, a new name in a reviewed file, or a new handler fails this test until someone reviews it and updates the
 * table, with its reason.
 *
 * **A text scan is a tripwire, not a proof.** It cannot follow a key through variables, nor a write through a helper it
 * does not list. The lasting protection is a bucket policy that keeps the app's credentials out of a conversion's files,
 * proposed to the owner (see U3's security report).
 */
const ROOT = join(__dirname, "..", "..");
const SRC = join(ROOT, "src");
/** Every name of an S3 write: commands, the aggregated client's methods, presigners, the upload helper's package. */
const NAMES =
  /\b(PutObjectCommand|DeleteObjectCommand|DeleteObjectsCommand|CopyObjectCommand|CreateMultipartUploadCommand|UploadPartCommand|UploadPartCopyCommand|CompleteMultipartUploadCommand|PutObjectAclCommand|RestoreObjectCommand|putObject|deleteObjects?|copyObject|uploadPart|createMultipartUpload|completeMultipartUpload|getSignedUrl|createPresignedPost)\b|@aws-sdk\/(lib-storage|s3-presigned-post)/g;
/** A write being made (for the order check). */
const WRITE =
  /new (PutObjectCommand|DeleteObjectCommand|DeleteObjectsCommand|CopyObjectCommand|CreateMultipartUploadCommand|UploadPartCommand|UploadPartCopyCommand|CompleteMultipartUploadCommand)\(|getSignedUrl\(|createPresignedPost\(|new Upload\(|\.(putObject|deleteObjects?|copyObject|uploadPart)\(/;
const ID_CONVERTER = /id[-_]?converter/i;

type Review = { names: number } & (
  | { gated: true; handlers: string[]; keyRule: string }
  | { gated: false; prefix: string; why: string }
  | { gated: false; bucket: "VIDEOS"; why: string }
);

const REVIEWED: Record<string, Review> = {
  "src/app/api/mithril/s3/presign/route.ts": { names: 6, gated: true, handlers: ["POST", "DELETE"], keyRule: "uploadTarget(key)" },
  "src/app/api/mithril/s3/text/route.ts": { names: 2, gated: true, handlers: ["POST"], keyRule: "getIdConverterTextKey" },
  "src/app/api/mithril/s3/clear-project/route.ts": { names: 3, gated: true, handlers: ["DELETE"], keyRule: "getProjectPrefix" },
  "src/app/api/mithril/s3/copy-project/route.ts": { names: 2, gated: true, handlers: ["POST"], keyRule: "getProjectPrefix" },
  "src/app/api/mithril/s3/image/route.ts": { names: 4, gated: true, handlers: ["POST", "DELETE"], keyRule: "isRawImageKey(projectId, rawKey)" },
  "src/app/api/anime-bg/upload/route.ts": { names: 4, gated: false, prefix: "`tools/anime-bg/", why: "its own tools/ prefix" },
  "src/app/api/pixai/convert/route.ts": { names: 2, gated: false, prefix: "`mithril/temp/pixai-source/", why: "mithril/temp/, no project" },
  // Shared data-URL upload; the callers pick the prefix: video proxy mithril/temp/video-frames/{project}, direction-test proxy mithril/direction-test/{userId}. Neither is under mithril/{project}/id-converter/.
  "src/lib/s3/uploadDataUrl.ts": { names: 2, gated: false, prefix: "`${s3Prefix}/", why: "the prefix its two callers give: mithril/temp/ or mithril/direction-test/, no project" },
  "src/app/api/prop-design/orchestrator/batch/route.ts": { names: 2, gated: false, prefix: "`props/", why: "its own props/ prefix" },
  "src/app/api/prop-design/orchestrator/submit/route.ts": { names: 2, gated: false, prefix: "`props/", why: "its own props/ prefix" },
  "src/app/api/prop-design/style-anchors/upload/route.ts": { names: 2, gated: false, prefix: "`props/", why: "its own props/ prefix" },
  "src/app/api/video-splitter/orchestrator/presign/route.ts": { names: 4, gated: true, handlers: ["POST"], keyRule: "projects/${safeProjectId}/source_clips/" },
  // R-1: signed in and the project's owner (or an admin) before any write. Root-level `sora_` files must also be the
  // output of one of the project's own jobs (`videoFilesOfProject`).
  "src/app/api/video/delete/route.ts": { names: 2, gated: true, handlers: ["POST"], keyRule: "videoFilesOfProject(projectId as string, validFileNames)" },
  "src/app/api/mithril/s3/video/route.ts": { names: 4, gated: true, handlers: ["POST", "DELETE"], keyRule: "getVideoKey(projectId, clipId)" },
  "src/app/api/video/providers/sora.ts": { names: 2, gated: false, bucket: "VIDEOS", why: "the videos bucket" },
  "src/app/api/video/providers/veo3.ts": { names: 2, gated: false, bucket: "VIDEOS", why: "the videos bucket" },
  "src/utils/audio/mux.ts": { names: 2, gated: false, bucket: "VIDEOS", why: "the videos bucket (audio/mux, audio/export-with-audio)" },
  "src/utils/audio/tts.ts": { names: 2, gated: false, bucket: "VIDEOS", why: "the videos bucket" },
  "src/utils/video/concatClips.ts": { names: 2, gated: false, bucket: "VIDEOS", why: "the videos bucket (mithril/trailer/concat)" },
  "src/utils/s3.tsx": { names: 4, gated: false, bucket: "VIDEOS", why: "the shared client; its own writes go to the videos bucket" },
};

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === "node_modules" ? [] : files(path);
    return /\.(ts|tsx|js|jsx|mjs|cjs)$/.test(name) && !/\.test\.(ts|tsx|js|jsx|mjs|cjs)$/.test(name) ? [path] : [];
  });
}

const all = files(SRC).map((path) => ({ path: relative(ROOT, path).split("\\").join("/"), source: readFileSync(path, "utf8") }));
const count = (source: string) => (source.match(NAMES) ?? []).length;
const writers = all.filter(({ source }) => count(source) > 0).map(({ path }) => path).sort();

/** Each exported route handler's text, by name (``export (async) function NAME``, ``export const NAME =``). */
function handlers(source: string): Map<string, string> {
  const starts = [...source.matchAll(/export\s+(?:async\s+)?(?:function\s+|const\s+|let\s+|var\s+)(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\b/g)];
  return new Map(starts.map((m, i) => [m[1], source.slice(m.index, starts[i + 1]?.index ?? source.length)]));
}

/** The file's own functions that write (directly), whose calls count as writes in a handler. */
function writingFunctions(source: string): string[] {
  const names: string[] = [];
  const declared = [...source.matchAll(/(?:async\s+)?function\s+(\w+)\s*\(|(?:const|let)\s+(\w+)\s*=\s*(?:async\s*)?\(/g)];
  declared.forEach((m, i) => {
    const name = m[1] ?? m[2];
    const body = source.slice(m.index, declared[i + 1]?.index ?? source.length);
    if (!/^(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)$/.test(name) && WRITE.test(body)) names.push(name);
  });
  return names;
}

describe("every S3 writer in src/ is reviewed for U3's inputs", () => {
  it("no file names an S3 write without being in the table, and none listed is gone", () => {
    expect(writers).toEqual(Object.keys(REVIEWED).sort());
  });

  it("no file re-exports the SDK under other names or loads it by a path this scan cannot follow", () => {
    const hidden = all
      .filter(({ source }) =>
        /export\s*(\*|\{[^}]*\})\s*from\s*["']@aws-sdk\/client-s3["']|import\s*\*\s*as\s*\w+\s*from\s*["']@aws-sdk\/client-s3["']|(import|require)\(\s*["']@aws-sdk\/client-s3["']\s*\)/.test(source))
      .map(({ path }) => path);
    expect(hidden).toEqual([]);
  });

  it.each(Object.entries(REVIEWED))("%s", (path, review) => {
    const source = readFileSync(join(ROOT, path), "utf8");
    expect(count(source)).toBe(review.names);
    if (review.gated) {
      const found = handlers(source);
      expect([...found.keys()].sort()).toEqual([...review.handlers].sort());
      const helpers = writingFunctions(source);
      for (const [name, body] of found) {
        const session = body.indexOf("await getCurrentSession()");
        const access = body.search(/await canWriteProject\(session, /);
        expect(session, `${name} asks for the session`).toBeGreaterThanOrEqual(0);
        expect(access, `${name} checks the project`).toBeGreaterThan(session);
        const writes = [body.search(WRITE), ...helpers.map((h) => body.search(new RegExp(`\\b${h}\\(`)))].filter((i) => i >= 0);
        for (const at of writes) expect(at, `${name} writes only after its checks`).toBeGreaterThan(access);
      }
      expect(source).toContain(review.keyRule);
    } else if ("prefix" in review) {
      // Every key it builds starts with its own fixed prefix, nowhere near mithril/{project}/id-converter/.
      expect(source).toContain(review.prefix);
      expect(source).not.toMatch(ID_CONVERTER);
      expect(source).not.toMatch(/Key:\s*(body|request|req|params|input)\b/);
    } else {
      // Every bucket it names is the videos bucket.
      const buckets = [...source.matchAll(/Bucket:\s*([^,}\s]+)/g)].map((m) => m[1]);
      expect(buckets.length).toBeGreaterThan(0);
      for (const bucket of buckets) expect(bucket).toMatch(/^VIDEOS_BUCKET\w*$/);
      expect(source).not.toMatch(ID_CONVERTER);
    }
  });
});
