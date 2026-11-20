/**
 * Was an RC3 script written from the story text that is current now?
 *
 * Each run records `source.textDigest`, the SHA-256 of the exact text it was given
 * (mithril-backend/app/services/firestore.py). MithrilContext hashes every current story part the
 * same way (`storySourceDigests`). A run is:
 * - `current`  when its digest is the digest of its own part (or, without a part, of any part);
 * - `outdated` when the story or its split changed since (no current part has that text);
 * - `unknown`  when either side is missing (older runs, or digests still being computed). Unknown
 *   runs are treated as before this check existed, so nothing an older project relied on vanishes.
 */
export type SourceMatch = "current" | "outdated" | "unknown";

export interface RunSourceLike {
  source?: { partIndex?: number | null; textDigest?: string | null } | null;
}

export function runSourceMatch(run: RunSourceLike, digests: readonly string[] | null | undefined): SourceMatch {
  const digest = run.source?.textDigest;
  if (!digest || !digests || digests.length === 0) return "unknown";
  const part = run.source?.partIndex;
  if (typeof part === "number" && digests[part] === digest) return "current";
  return digests.includes(digest) ? "current" : "outdated";
}

/** Runs later steps may build on: everything except runs known to come from an earlier story. */
export function withoutOutdated<T extends RunSourceLike>(runs: T[], digests: readonly string[] | null | undefined): T[] {
  return runs.filter((run) => runSourceMatch(run, digests) !== "outdated");
}
