import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * SR-1 (Phase 0, P0-3): a tripwire over every file in `src/` that reads, lists or heads S3 objects, the readers'
 * counterpart of `s3Writers.test.ts` (which does not see reads; that is how the read proxy escaped it).
 *
 * Each reader is either:
 * - **gated:** every exported handler that reads asks for the session, then runs its access check, before its first
 *   read (a direct one, or a call of the file's own function that reads);
 * - **open:** a reader with a known, recorded finding that a later step or phase closes. It is listed here so that it
 *   stays visible, never as reviewed-safe;
 * - **helper:** a shared function that reads the keys it is given; every file that calls it is listed, and each of its
 *   handlers that calls it asks for the session, then runs that caller's check, before the call;
 * - **no read:** it names a read command without making one.
 *
 * A file outside the table that names a read, a new name in a listed file, or a new handler fails this test until
 * someone reviews it and updates the table, with its reason. **A text scan is a tripwire, not a proof.**
 */
const ROOT = join(__dirname, "..", "..");
const SRC = join(ROOT, "src");
const NAMES =
  /\b(GetObjectCommand|HeadObjectCommand|ListObjectsV2Command|ListObjectsCommand|GetObjectAttributesCommand|SelectObjectContentCommand|getObject|headObject|listObjectsV2?)\b/g;
const READ =
  /new (GetObjectCommand|HeadObjectCommand|ListObjectsV2Command|ListObjectsCommand|GetObjectAttributesCommand|SelectObjectContentCommand)\(|\.(getObject|headObject|listObjectsV2?)\(/;

type Review = { names: number } & (
  | { kind: "gated"; handlers: string[]; check: RegExp }
  | { kind: "helper"; functions: string[]; callers: Record<string, RegExp> }
  | { kind: "open"; finding: string; why: string }
  | { kind: "no read"; why: string }
);

const OWNER_CHECK = /await canWriteProject\(session, /;

const REVIEWED: Record<string, Review> = {
  // P0-3: a session, the app's own hosts, then the key's own access rule (`mayRead`) before any read.
  "src/app/api/mithril/s3/proxy/route.ts": { names: 3, kind: "gated", handlers: ["GET"], check: /await mayRead\(session, location\.key\)/ },
  "src/app/api/mithril/s3/clear-project/route.ts": { names: 3, kind: "gated", handlers: ["DELETE"], check: OWNER_CHECK },
  "src/app/api/mithril/s3/copy-project/route.ts": { names: 2, kind: "gated", handlers: ["POST"], check: OWNER_CHECK },
  "src/app/api/mithril/s3/image/route.ts": { names: 8, kind: "gated", handlers: ["POST", "DELETE"], check: OWNER_CHECK },
  // P0-4: a session, then the video routes' rule on each key read (`mayReadVideo`), before any read.
  "src/app/api/video/download/route.ts": { names: 2, kind: "gated", handlers: ["GET"], check: /await mayReadVideo\(session, s3FileName\)/ },
  "src/app/api/video/zip/route.ts": { names: 2, kind: "gated", handlers: ["POST"], check: /await mayReadVideo\(session, clip\.s3FileName\)/ },
  "src/app/api/anime-bg/upload/route.ts": { names: 2, kind: "open", finding: "SR-5", why: "a session, but the tool's files have no owner yet (Phase 3)" },
  // P0-4b (P7-M1): a session, then the video routes' rule (`mayReadVideo`) on every key the export reads (each clip's
  // video; with dialogue, the speech file and the muxed copy), before any read.
  "src/app/api/audio/export-with-audio/route.ts": { names: 2, kind: "gated", handlers: ["POST"], check: /await mayReadVideo\(session, key\)/ },
  // P0-4b (P7-M1): the mux helper reads the two keys it is given; each caller checks them (and the output key) first.
  "src/utils/audio/mux.ts": {
    names: 2,
    kind: "helper",
    functions: ["muxVideoAudio"],
    callers: {
      "src/app/api/audio/export-with-audio/route.ts": /await mayReadVideo\(session, key\)/,
      "src/app/api/audio/mux/route.ts": /await mayReadVideo\(session, key\)/,
    },
  },
  "src/utils/s3.tsx": { names: 2, kind: "no read", why: "imports the read commands, makes no read" },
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
const readers = all.filter(({ source }) => count(source) > 0).map(({ path }) => path).sort();

/** Each exported route handler's text, by name. */
function handlers(source: string): Map<string, string> {
  const starts = [...source.matchAll(/export\s+(?:async\s+)?(?:function\s+|const\s+|let\s+|var\s+)(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\b/g)];
  return new Map(starts.map((m, i) => [m[1], source.slice(m.index, starts[i + 1]?.index ?? source.length)]));
}

/**
 * The file's own functions that read, directly or through another of its functions that reads (copy-project lists
 * objects two calls down), whose calls count as reads in a handler.
 */
function readingFunctions(source: string): string[] {
  const declared = [...source.matchAll(/(?:async\s+)?function\s+(\w+)\s*\(|(?:const|let)\s+(\w+)\s*=\s*(?:async\s*)?\(/g)];
  const bodies = declared
    .map((m, i) => ({ name: m[1] ?? m[2], body: source.slice(m.index, declared[i + 1]?.index ?? source.length) }))
    .filter(({ name }) => !/^(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)$/.test(name));
  const names = new Set(bodies.filter(({ body }) => READ.test(body)).map(({ name }) => name));
  for (let grew = true; grew; ) {
    grew = false;
    for (const { name, body } of bodies) {
      if (!names.has(name) && [...names].some((h) => new RegExp(`\\b${h}\\(`).test(body.slice(body.indexOf("(") + 1)))) {
        names.add(name);
        grew = true;
      }
    }
  }
  return [...names];
}

describe("every S3 reader in src/ is reviewed (SR-1)", () => {
  it("no file names an S3 read without being in the table, and none listed is gone", () => {
    expect(readers).toEqual(Object.keys(REVIEWED).sort());
  });

  it("every open reader names its finding", () => {
    for (const review of Object.values(REVIEWED)) {
      if (review.kind === "open") expect(review.finding).toMatch(/^SR-\d+$/);
    }
  });

  it.each(Object.entries(REVIEWED))("%s", (path, review) => {
    const source = readFileSync(join(ROOT, path), "utf8");
    expect(count(source)).toBe(review.names);
    if (review.kind === "gated") {
      const found = handlers(source);
      for (const name of review.handlers) expect(found.has(name), `${name} is exported`).toBe(true);
      const helpers = readingFunctions(source);
      let checkedReads = 0;
      for (const [name, body] of found) {
        const reads = [body.search(READ), ...helpers.map((h) => body.search(new RegExp(`\\b${h}\\(`)))].filter((i) => i >= 0);
        if (reads.length === 0) continue;
        expect(review.handlers, `${name} reads, so it must be listed`).toContain(name);
        const session = body.indexOf("await getCurrentSession()");
        const access = body.search(review.check);
        expect(session, `${name} asks for the session`).toBeGreaterThanOrEqual(0);
        expect(access, `${name} runs its check`).toBeGreaterThan(session);
        for (const at of reads) expect(at, `${name} reads only after its checks`).toBeGreaterThan(access);
        checkedReads += reads.length;
      }
      expect(checkedReads, "a gated file makes at least one read").toBeGreaterThan(0);
    } else if (review.kind === "helper") {
      expect(readingFunctions(source), "each listed function reads").toEqual(expect.arrayContaining(review.functions));
      const call = new RegExp(`\\b(${review.functions.join("|")})\\(`, "g");
      const callers = all.filter((file) => file.path !== path && new RegExp(call.source).test(file.source)).map((file) => file.path);
      expect(callers.sort(), "every caller is listed").toEqual(Object.keys(review.callers).sort());
      for (const [caller, check] of Object.entries(review.callers)) {
        let calls = 0;
        for (const [name, body] of handlers(readFileSync(join(ROOT, caller), "utf8"))) {
          const at = [...body.matchAll(call)].map((m) => m.index ?? -1);
          if (at.length === 0) continue;
          const session = body.indexOf("await getCurrentSession()");
          const access = body.search(check);
          expect(session, `${caller} ${name} asks for the session`).toBeGreaterThanOrEqual(0);
          expect(access, `${caller} ${name} runs its check`).toBeGreaterThan(session);
          for (const i of at) expect(i, `${caller} ${name} calls the helper only after its checks`).toBeGreaterThan(access);
          calls += at.length;
        }
        expect(calls, `${caller} calls the helper from a handler`).toBeGreaterThan(0);
      }
    } else if (review.kind === "no read") {
      expect(source).not.toMatch(READ);
    }
  });

  it("the read proxy refuses a missing session before it reads the URL, and a refused check before any read", () => {
    const body = handlers(readFileSync(join(ROOT, "src/app/api/mithril/s3/proxy/route.ts"), "utf8")).get("GET") ?? "";
    const session = body.indexOf("await getCurrentSession()");
    expect(body.indexOf('if (!session) return refuse(401')).toBeGreaterThan(session);
    expect(body.indexOf("searchParams.get(\"url\")")).toBeGreaterThan(body.indexOf('if (!session) return refuse(401'));
    expect(body).toMatch(/if \(!\(await mayRead\(session, location\.key\)\)\) return refuse\(403/);
  });
});
