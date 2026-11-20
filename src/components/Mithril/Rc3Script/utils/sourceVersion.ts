/**
 * Was an RC3 script written from the story that is applied now?
 *
 * A run records `source.textDigest`, the SHA-256 of the exact part text it was given
 * (mithril-backend/app/services/firestore.py), and, since audit RC3-03, `source.sourceRevision`, the SHA-256 of the
 * applied original story when it was submitted. MithrilContext provides the matching current values
 * (`storySourceState`): the digest of every current part, the applied revision, and when that story was applied.
 * The backend's Direction submit applies the same rules (`app/core/rc3_source_version.py`).
 *
 * A run is:
 * - `outdated` when its revision differs from the applied one; or, with parts loaded, when no current part has its
 *   text; or, for a run made before revisions were stamped, when it was made before the current story was applied;
 * - `current` when a current part has its text, or (no parts loaded) when its revision is the applied one;
 * - `unknown` when nothing can tell: never treated as verified, and shown as such.
 */
export type SourceMatch = 'current' | 'outdated' | 'unknown';

export interface SourceState {
  /** SHA-256 of each current story part; null while no split is loaded. */
  digests: readonly string[] | null;
  /** SHA-256 of the applied original story (`idConverter/data.sourceRevision`); null for older projects. */
  revision: string | null;
  /** When the current story was applied (ms); null for older projects. */
  appliedAt: number | null;
}

export interface RunSourceLike {
  source?: { partIndex?: number | null; textDigest?: string | null; sourceRevision?: string | null } | null;
  createdAt?: { toMillis?: () => number; seconds?: number } | number | string | null;
}

function stateOf(state: SourceState | readonly string[] | null | undefined): SourceState {
  if (!state) return { digests: null, revision: null, appliedAt: null };
  if (Array.isArray(state)) return { digests: state as readonly string[], revision: null, appliedAt: null };
  return state as SourceState;
}

function createdMillis(run: RunSourceLike): number | null {
  const value = run.createdAt;
  if (value == null) return null;
  if (typeof value === 'number') return value;
  if (typeof value === 'string') {
    const ms = Date.parse(value);
    return Number.isNaN(ms) ? null : ms;
  }
  if (typeof value.toMillis === 'function') return value.toMillis();
  return typeof value.seconds === 'number' ? value.seconds * 1000 : null;
}

export function runSourceMatch(run: RunSourceLike, current: SourceState | readonly string[] | null | undefined): SourceMatch {
  const { digests, revision, appliedAt } = stateOf(current);
  const runRevision = run.source?.sourceRevision ?? null;
  if (runRevision && revision && runRevision !== revision) return 'outdated';
  const digest = run.source?.textDigest;
  if (digest && digests && digests.length > 0) {
    const part = run.source?.partIndex;
    if (typeof part === 'number' && digests[part] === digest) return 'current';
    return digests.includes(digest) ? 'current' : 'outdated';
  }
  if (runRevision && revision) return 'current';
  const made = createdMillis(run);
  if (!runRevision && appliedAt !== null && made !== null && made < appliedAt) return 'outdated';
  return 'unknown';
}

/** Runs later steps may build on: everything except runs known to come from an earlier story. */
export function withoutOutdated<T extends RunSourceLike>(runs: T[], current: SourceState | readonly string[] | null | undefined): T[] {
  return runs.filter((run) => runSourceMatch(run, current) !== 'outdated');
}
