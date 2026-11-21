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
 * - `outdated` when its revision differs from the applied one; or when it has a revision and, once the story state
 *   has loaded, no story is applied any more (a reset, audit F5); or, with parts loaded, when no current part has
 *   its text; or when it was made with another glossary (`source.glossaryDigest`, audit F5); or, for a run made
 *   before revisions were stamped, when it was made before the current story was applied;
 * - `current` when a current part has its text, or (no parts loaded) when its revision is the applied one;
 * - `unknown` when nothing can tell: never treated as verified, and shown as such.
 */
import { sha256Hex } from "@/lib/digest";

export type SourceMatch = 'current' | 'outdated' | 'unknown';

export interface SourceState {
  /** SHA-256 of each current story part; null while no split is loaded. */
  digests: readonly string[] | null;
  /** SHA-256 of the applied original story (`idConverter/data.sourceRevision`); null for older projects. */
  revision: string | null;
  /** When the current story was applied (ms); null for older projects. */
  appliedAt: number | null;
  /** Audit F5: `glossaryDigest` of the current glossary; null or absent while it is not known. */
  glossaryDigest?: string | null;
  /** Audit F5: true once the story state has loaded, so a missing revision means no story, not "not read yet". */
  loaded?: boolean;
}

export interface RunSourceLike {
  source?: {
    partIndex?: number | null;
    textDigest?: string | null;
    sourceRevision?: string | null;
    glossaryDigest?: string | null;
  } | null;
  createdAt?: { toMillis?: () => number; seconds?: number } | number | string | null;
}

/**
 * JSON with sorted keys and no spaces, strings as they are: the form of the backend's
 * `json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))`. Glossaries hold only strings,
 * lists and maps, for which the two match byte for byte (pinned by shared test values).
 */
export function canonicalJson(value: unknown): string {
  if (value === null || value === undefined) return 'null';
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(',')}]`;
  if (typeof value === 'object') {
    const record = value as Record<string, unknown>;
    return `{${Object.keys(record).sort().map((key) => `${JSON.stringify(key)}:${canonicalJson(record[key])}`).join(',')}}`;
  }
  return JSON.stringify(value);
}

/** Audit F5: the backend's `rc3_source_version.glossary_digest` (`[]` for no glossary). */
export function glossaryDigest(glossary: unknown): Promise<string> {
  return sha256Hex(canonicalJson(glossary ?? []));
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
  const state = stateOf(current);
  const { digests, revision, appliedAt } = state;
  const runRevision = run.source?.sourceRevision ?? null;
  if (runRevision && revision && runRevision !== revision) return 'outdated';
  if (runRevision && !revision && state.loaded === true) return 'outdated'; // audit F5: the story was removed
  const digest = run.source?.textDigest;
  const partsLoaded = !!digest && !!digests && digests.length > 0;
  if (partsLoaded && !digests!.includes(digest!)) return 'outdated';
  const runGlossary = run.source?.glossaryDigest;
  if (runGlossary && state.glossaryDigest && runGlossary !== state.glossaryDigest) return 'outdated'; // audit F5
  if (partsLoaded) return 'current';
  if (runRevision && revision) return 'current';
  const made = createdMillis(run);
  if (!runRevision && appliedAt !== null && made !== null && made < appliedAt) return 'outdated';
  return 'unknown';
}

/** Why a run is outdated (the backend's `rc3_source_version.source_match` reasons). */
export type OutdatedReason = 'story_changed' | 'story_removed' | 'part_changed' | 'glossary_changed';

/**
 * UX follow-up (21 Nov): why `runSourceMatch` calls a run outdated, in the same order, so the page can say what
 * changed (a glossary-only change is not "an earlier story"). Null exactly when the run is not outdated.
 */
export function runOutdatedReason(run: RunSourceLike, current: SourceState | readonly string[] | null | undefined): OutdatedReason | null {
  if (runSourceMatch(run, current) !== 'outdated') return null;
  const state = stateOf(current);
  const runRevision = run.source?.sourceRevision ?? null;
  if (runRevision && state.revision && runRevision !== state.revision) return 'story_changed';
  if (runRevision && !state.revision && state.loaded === true) return 'story_removed';
  const digest = run.source?.textDigest;
  if (digest && state.digests && state.digests.length > 0 && !state.digests.includes(digest)) return 'part_changed';
  const runGlossary = run.source?.glossaryDigest;
  if (runGlossary && state.glossaryDigest && runGlossary !== state.glossaryDigest) return 'glossary_changed';
  return 'story_changed'; // made before the current story was applied (no revision on the run)
}

/** Runs later steps may build on: everything except runs known to come from an earlier story. */
export function withoutOutdated<T extends RunSourceLike>(runs: T[], current: SourceState | readonly string[] | null | undefined): T[] {
  return runs.filter((run) => runSourceMatch(run, current) !== 'outdated');
}
