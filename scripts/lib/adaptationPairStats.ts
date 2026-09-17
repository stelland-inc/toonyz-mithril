/**
 * Pure aggregation for `npm run pairs:stats` (#737, epic #733).
 *
 * Kept out of the script entry point so it can be unit-tested: the script itself may not
 * be imported from a test, because loading it would run `main()` and reach Firestore.
 *
 * Nothing here touches Firebase — it takes plain `AdaptationPairDocument`s in and returns
 * counts, sentences, and a rendered report.
 */

import type {
  AdaptationPairDocument,
  AdaptedScene,
  ReasonCode,
} from '../../src/components/Mithril/services/firestore/types';

export interface PairFilters {
  /** Matches `directorId` or `directorName`, case-insensitively. */
  director?: string;
  /** Matches `genre`, case-insensitively. */
  genre?: string;
  /** Exact `projectId`. */
  project?: string;
  /** Exact `sourceLanguage` (#886) — `'ko'` or `'en'`. Pairs with no stamp (captured before
   *  this field existed) are treated as `'en'`, matching pre-gate behavior. Without this
   *  filter, `--language` unset, every report pools both languages — deliberate default so
   *  existing callers see no change, but the reason-code counts and sentences in that pooled
   *  view are no longer safely comparable once #887 flips the gate default. */
  language?: string;
}

export interface CodeStat {
  code: ReasonCode;
  count: number;
  /** Share of *coded* pairs, 0–1. Uncoded pairs are excluded from the denominator —
   *  a missing reason is missing data, not a ninth category. */
  share: number;
  /** Every reason sentence given under this code, in capture order. Blank notes are
   *  dropped here and counted in `missingSentences`. */
  sentences: string[];
  missingSentences: number;
}

export interface Tally {
  key: string;
  count: number;
}

export interface PairStats {
  total: number;
  coded: number;
  uncoded: number;
  /** `adopted === false` — excluded from `byCode`/`byDirector`/`byGenre` entirely, since a
   *  rejected correction is not evidence the AI was wrong (#761). Reported here so the
   *  exclusion is visible rather than silently dropped. */
  rejected: number;
  byCode: CodeStat[];
  byDirector: Tally[];
  byGenre: Tally[];
  /** `sourceLanguage` breakdown (#886) — `renderReport` warns when this has more than one
   *  bucket and no `--language` filter narrowed it, since Korean and English pairs are not
   *  comparable (see `PairFilters.language`). */
  byLanguage: Tally[];
}

function matches(value: string | undefined, needle: string): boolean {
  return (value ?? '').toLowerCase() === needle.toLowerCase();
}

/**
 * Canonical genre tags, matched against the free-form `genre` string a case carries.
 *
 * The stored values are author-written and bilingual, so one genre reaches Firestore as
 * `Fantasy`, `fantasy`, `FANTASY`, `판타지`, `어반 판타지`, and `Fantasy Regression Drama`,
 * among others — 85 distinct strings across 157 cases, which makes the by-genre breakdown
 * unreadable and every bucket too thin to carry a signal.
 *
 * The backend's `normalize_genre` (`services/examples.py:20`) is `strip().lower()`, which
 * collapses the case variants and nothing else. This goes further: it recognizes the
 * component genres inside a compound label, in either language.
 *
 * `wholeToken` guards tags short enough to appear inside unrelated words — `bl` would
 * otherwise match `problem` — by requiring them to be a separated token rather than a
 * substring.
 */
const GENRE_TAGS: ReadonlyArray<{ tag: string; keys: string[]; wholeToken?: boolean }> = [
  { tag: 'fantasy', keys: ['fantasy', '판타지'] },
  { tag: 'romance', keys: ['roman', '로맨스'] },
  { tag: 'drama', keys: ['drama', '드라마'] },
  { tag: 'thriller', keys: ['thriller', '스릴러'] },
  { tag: 'action', keys: ['action', '액션', '격투'] },
  { tag: 'comedy', keys: ['comedy', 'comic', '코미디'] },
  { tag: 'regression', keys: ['regression', 'regressor', 'time-regression', '회귀'] },
  { tag: 'reincarnation', keys: ['reincarnation', 'isekai', '환생', '빙의'] },
  { tag: 'wuxia', keys: ['wuxia', 'martial arts', '무협'] },
  { tag: 'revenge', keys: ['revenge', '복수'] },
  { tag: 'political', keys: ['political', 'intrigue', '정치', '궁중', '암투'] },
  { tag: 'mystery', keys: ['mystery', '미스터리'] },
  { tag: 'supernatural', keys: ['supernatural', 'occult', '오컬트'] },
  { tag: 'psychological', keys: ['psychological', 'suspense', '심리', '서스펜스'] },
  { tag: 'historical', keys: ['historical', 'joseon', '조선', '사극'] },
  { tag: 'obsession', keys: ['obsessive', 'obsession', '집착'] },
  { tag: 'tragedy', keys: ['tragedy', 'tragic', '비극'] },
  { tag: 'medical', keys: ['medical', '메디컬'] },
  { tag: 'game', keys: ['game', 'vr', '게임'] },
  { tag: 'adventure', keys: ['adventure', '모험'] },
  { tag: 'sf', keys: ['sf', 'sci-fi', 'science fiction'], wholeToken: true },
  { tag: 'bl', keys: ['bl'], wholeToken: true },
];

/** Separators that join component genres in a compound label. */
const GENRE_SPLIT = /[,/·+&()[\]]|\s-\s/;

/**
 * Every canonical tag a free-form genre string carries, sorted and deduped.
 *
 * A compound label yields several tags, so genre buckets built from this **overlap** —
 * `판타지, 회귀` counts toward both `fantasy` and `regression`. That is deliberate: the
 * question the breakdown answers is "does the AI do worse on thrillers", and a case is
 * evidence about every genre it belongs to. It does mean the buckets are not a partition
 * and their totals will exceed the overall denominator.
 *
 * A label matching no known tag becomes `(unclassified)` rather than passing through as
 * itself, so an unrecognized string is visible as a gap in this table instead of quietly
 * re-fragmenting the report it exists to make readable.
 */
export function normalizeGenreTags(raw: string | undefined): string[] {
  const value = (raw ?? '').trim().toLowerCase();
  if (!value) return ['(unknown)'];

  const tokens = value
    .split(GENRE_SPLIT)
    .map((token) => token.trim())
    .filter(Boolean);

  const tags = new Set<string>();
  for (const { tag, keys, wholeToken } of GENRE_TAGS) {
    const hit = wholeToken
      ? keys.some((key) => tokens.includes(key))
      : keys.some((key) => value.includes(key));
    if (hit) tags.add(tag);
  }

  return tags.size > 0 ? [...tags].sort() : ['(unclassified)'];
}

/** True when a `--genre` filter matches the case: against a canonical tag, or against the
 *  raw stored string so an exact historical label still selects what it always did. */
function genreMatches(raw: string | undefined, needle: string): boolean {
  if (matches(raw, needle)) return true;
  const wanted = needle.trim().toLowerCase();
  return normalizeGenreTags(raw).includes(wanted);
}

export function filterPairs(
  pairs: AdaptationPairDocument[],
  filters: PairFilters
): AdaptationPairDocument[] {
  return pairs.filter((pair) => {
    if (filters.project && pair.projectId !== filters.project) return false;
    if (filters.genre && !genreMatches(pair.genre, filters.genre)) return false;
    if (
      filters.director &&
      !matches(pair.directorId, filters.director) &&
      !matches(pair.directorName, filters.director)
    ) {
      return false;
    }
    if (filters.language && !matches(pair.sourceLanguage ?? 'en', filters.language)) {
      return false;
    }
    return true;
  });
}

function tally(
  pairs: AdaptationPairDocument[],
  /** One key, or several when a pair belongs to several buckets — a compound genre label
   *  contributes to each of its tags, so those counts overlap. */
  pick: (pair: AdaptationPairDocument) => string | string[]
): Tally[] {
  const counts = new Map<string, number>();
  for (const pair of pairs) {
    const picked = pick(pair);
    const keys = Array.isArray(picked) ? picked : [picked || '(unknown)'];
    for (const key of keys) {
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
  }
  return [...counts.entries()]
    .map(([key, count]) => ({ key, count }))
    .sort((a, b) => b.count - a.count || a.key.localeCompare(b.key));
}

export function aggregatePairs(pairs: AdaptationPairDocument[]): PairStats {
  const rejected = pairs.filter((pair) => pair.adopted === false);
  const counted = pairs.filter((pair) => pair.adopted !== false);

  const coded = counted.filter((pair) => Boolean(pair.reasonCode));
  const uncoded = counted.length - coded.length;

  const grouped = new Map<ReasonCode, AdaptationPairDocument[]>();
  for (const pair of coded) {
    const code = pair.reasonCode as ReasonCode;
    const bucket = grouped.get(code);
    if (bucket) bucket.push(pair);
    else grouped.set(code, [pair]);
  }

  const byCode: CodeStat[] = [...grouped.entries()]
    .map(([code, group]) => {
      const sentences = group
        .map((pair) => (pair.reasonNote ?? '').trim())
        .filter((note) => note.length > 0);
      return {
        code,
        count: group.length,
        share: coded.length === 0 ? 0 : group.length / coded.length,
        sentences,
        missingSentences: group.length - sentences.length,
      };
    })
    .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code));

  return {
    total: counted.length,
    coded: coded.length,
    uncoded,
    rejected: rejected.length,
    byCode,
    // Directors are never pooled: one may cut mood scenes while another keeps them,
    // so a combined distribution is an average of two different editors.
    byDirector: tally(counted, (pair) => pair.directorName || pair.directorId),
    byGenre: tally(counted, (pair) => normalizeGenreTags(pair.genre)),
    byLanguage: tally(counted, (pair) => pair.sourceLanguage ?? 'en'),
  };
}

export interface CaseSceneCount {
  projectId: string;
  partIndex: number;
  sceneCount: number;
  genre: string;
  /** The frozen AI draft. Present once the doc has `originalScenes`; enables the diff path
   *  below. Absent on docs not yet backfilled. */
  originalScenes?: AdaptedScene[];
  /** The director's current version, diffed against `originalScenes`. */
  adaptedScenes?: AdaptedScene[];
  /** A director explicitly signed off on this draft (#733). Cases without it are
   *  abstentions, not passes — see `FirstPassStats.reviewedOnly`. */
  reviewed?: boolean;
}

/** Identity fields that are minted at write time rather than authored, so a difference in
 *  them is never a director edit.
 *
 *  `sceneUid`/`clipUid` are backfilled by `saveStoryAdaptation` on whichever write happens
 *  to come first. A draft recovered from a job document carries whatever uids that job
 *  wrote — which will not match uids minted later on `adaptedScenes` — so comparing them
 *  would report every scene of every backfilled case as touched. */
const IDENTITY_KEYS = new Set(['sceneUid', 'clipUid']);

/**
 * Stable, comparable string form of a scene: keys sorted, identity fields dropped, and
 * `null`/`undefined` values treated as absent.
 *
 * The null handling matters because the two sides reach Firestore by different routes —
 * the draft through the backend's `model_dump`, the edited version through the frontend's
 * `stripUndefined` — and an optional field can legitimately be missing on one side and
 * explicitly null on the other without anyone having edited anything.
 */
function canonicalize(value: unknown): string {
  if (value === null || value === undefined) return 'null';
  if (Array.isArray(value)) return `[${value.map(canonicalize).join(',')}]`;
  if (typeof value !== 'object') return JSON.stringify(value);

  const entries = Object.entries(value as Record<string, unknown>)
    .filter(([key, val]) => !IDENTITY_KEYS.has(key) && val !== null && val !== undefined)
    .sort(([a], [b]) => a.localeCompare(b));

  return `{${entries.map(([key, val]) => `${JSON.stringify(key)}:${canonicalize(val)}`).join(',')}}`;
}

/** True when both arrays carry a `sceneUid` on every scene and share at least one, meaning
 *  the two sides were written by the same lineage and can be joined on identity rather than
 *  position. A backfilled historical case fails this and falls back to positional. */
function canJoinOnUid(original: AdaptedScene[], adapted: AdaptedScene[]): boolean {
  if (original.length === 0 || adapted.length === 0) return false;
  if (!original.every((scene) => scene?.sceneUid)) return false;
  if (!adapted.every((scene) => scene?.sceneUid)) return false;

  const adaptedUids = new Set(adapted.map((scene) => scene.sceneUid));
  return original.some((scene) => adaptedUids.has(scene.sceneUid));
}

/**
 * Scenes of the AI draft the director did not leave alone — the numerator's complement,
 * derived from the two stored arrays rather than from `adaptationPairs` rows.
 *
 * This exists because pair capture (#736) postdates most of the corpus: a document written
 * before it has no pair rows at all, and counting only pairs would score every one of its
 * scenes as passed. The diff sees any edit that reached Firestore, whatever wrote it.
 *
 * A deleted scene counts as touched; an *added* scene does not, because the denominator is
 * the draft's scene count and an addition has no draft scene to have failed.
 *
 * Known conservative bias: a backend rewrite that is not a director edit — a promoted regen
 * (`promote_story_adaptation_result`) landing on a doc whose original was frozen from an
 * earlier job — reads here as touched. That under-reports the pass rate rather than
 * inflating it, which is the direction to err in for a metric that decides whether to keep
 * investing in the stage.
 */
export function countTouchedByDiff(
  original: AdaptedScene[] | undefined,
  adapted: AdaptedScene[] | undefined
): number {
  if (!Array.isArray(original) || original.length === 0) return 0;
  // No edited array at all is missing data, not a clean pass — but there is nothing to
  // diff against, so report zero and let the pair path or the exclusion count own it.
  if (!Array.isArray(adapted)) return 0;

  if (canJoinOnUid(original, adapted)) {
    const byUid = new Map(adapted.map((scene, index) => [scene.sceneUid, { scene, index }]));
    return original.filter((scene, index) => {
      const match = byUid.get(scene.sceneUid);
      if (!match) return true; // deleted
      // Position is part of what the director signed off on: a scene moved to a different
      // slot was not passed through untouched, even though its own fields are identical.
      // Reorder is a first-class correction (`op: 'reorder'`, reason code ORDER-01), and
      // scoring it as a pass is what made this method under-count against pair capture.
      if (match.index !== index) return true;
      return canonicalize(scene) !== canonicalize(match.scene);
    }).length;
  }

  let touched = 0;
  const shared = Math.min(original.length, adapted.length);
  for (let index = 0; index < shared; index += 1) {
    if (canonicalize(original[index]) !== canonicalize(adapted[index])) touched += 1;
  }
  // Draft scenes with no counterpart were deleted. Extra edited scenes are additions and
  // are deliberately not counted — see the doc comment.
  touched += Math.max(0, original.length - adapted.length);
  return touched;
}

export interface DirectorOrGenreRate {
  key: string;
  passed: number;
  total: number;
  rate: number;
}

export interface FirstPassStats {
  /** Scenes untouched, summed over every scoreable case that survives the filters. */
  numerator: number;
  denominator: number;
  /** `null` when `denominator` is 0 — no scoreable case matched, not a 0% or 100% rate. */
  rate: number | null;
  /** Cases that contributed to the rate, against the 20-case target from A6. */
  caseCount: number;
  /** Cases with no frozen `originalScenes` — "not yet imported", excluded from the
   *  denominator entirely per #762's caution. Not affected by filters: it is a read-time
   *  count from `listAdaptationSceneCounts`, before any case is known to match. */
  excludedCases: number;
  byDirector: DirectorOrGenreRate[];
  byGenre: DirectorOrGenreRate[];
  /** Cases whose touched count came from `adaptationPairs` rows. */
  casesFromPairs: number;
  /** Cases with no pair rows, scored by diffing the two stored scene arrays. */
  casesFromDiff: number;
  /** Cases with neither pairs nor a diffable pair of arrays — counted as fully passed,
   *  which is the pre-existing assumption and the one the diff path exists to retire. */
  casesAssumedPassed: number;
  reconciliation: Reconciliation;
}

/** Agreement between the two touched-scene methods, over the cases that support both.
 *
 *  The diff path is only trustworthy on the historical corpus if it reproduces the
 *  pair-based count where pairs exist. Reported rather than asserted: a disagreement is
 *  information about which edits pair capture misses, not necessarily a bug. */
export interface Reconciliation {
  /** Cases carrying both pair rows and a diffable pair of arrays. */
  cases: number;
  pairTouched: number;
  diffTouched: number;
  /** Cases where the two methods disagree on the touched count. */
  disagreeing: number;
}

/** A case has no stored director — `StoryAdaptationDocument` never records one, only each
 *  `AdaptationPairDocument` does, at the moment a director made a correction. A case with
 *  every pair from the same director is attributed to them; a case split across directors
 *  is `(mixed)`; a case with zero pairs (100% pass, nothing to attribute) is left out of
 *  the by-director breakdown, though it still counts toward the overall rate. */
function caseDirector(casePairs: AdaptationPairDocument[]): string | null {
  if (casePairs.length === 0) return null;
  const names = new Set(casePairs.map((pair) => pair.directorName || pair.directorId));
  return names.size === 1 ? [...names][0] : '(mixed)';
}

function bucketRate(entries: DirectorOrGenreRate[]): DirectorOrGenreRate[] {
  return entries.sort((a, b) => b.total - a.total || a.key.localeCompare(b.key));
}

/**
 * `first-pass rate` (A6's only success metric): the share of scenes a director passed
 * through untouched. `pairs` should already be filtered (`filterPairs`); `cases` is the
 * matching set of `CaseSceneCount` — filtered here by `project`/`genre` directly, and by
 * `director` via each case's derived director.
 */
export function computeFirstPassRate(
  pairs: AdaptationPairDocument[],
  cases: CaseSceneCount[],
  excludedCases: number,
  filters: PairFilters = {}
): FirstPassStats {
  const counted = pairs.filter((pair) => pair.adopted !== false);

  const pairsByCase = new Map<string, AdaptationPairDocument[]>();
  for (const pair of counted) {
    const key = `${pair.projectId}_${pair.partIndex}`;
    const bucket = pairsByCase.get(key);
    if (bucket) bucket.push(pair);
    else pairsByCase.set(key, [pair]);
  }

  const matchedCases = cases.filter((c) => {
    if (filters.project && c.projectId !== filters.project) return false;
    if (filters.genre && !genreMatches(c.genre, filters.genre)) return false;
    return true;
  });

  let numerator = 0;
  let denominator = 0;
  let caseCount = 0;
  let casesFromPairs = 0;
  let casesFromDiff = 0;
  let casesAssumedPassed = 0;
  const reconciliation: Reconciliation = {
    cases: 0,
    pairTouched: 0,
    diffTouched: 0,
    disagreeing: 0,
  };
  const byDirector = new Map<string, { passed: number; total: number }>();
  const byGenre = new Map<string, { passed: number; total: number }>();

  for (const c of matchedCases) {
    const key = `${c.projectId}_${c.partIndex}`;
    const casePairs = pairsByCase.get(key) ?? [];
    const director = caseDirector(casePairs);

    if (filters.director) {
      if (!director || !matches(director, filters.director)) continue;
    }

    const pairTouched = new Set(casePairs.map((pair) => pair.sceneUid)).size;
    const diffable = Array.isArray(c.originalScenes) && Array.isArray(c.adaptedScenes);
    const diffTouched = diffable ? countTouchedByDiff(c.originalScenes, c.adaptedScenes) : 0;

    if (casePairs.length > 0 && diffable) {
      reconciliation.cases += 1;
      reconciliation.pairTouched += pairTouched;
      reconciliation.diffTouched += diffTouched;
      if (pairTouched !== diffTouched) reconciliation.disagreeing += 1;
    }

    // Pairs win where they exist: they are the richer record (they carry `adopted`, so a
    // rejected correction is already excluded, #761) and they are what the 18 pre-backfill
    // cases were measured with. The diff is the fallback that stops a case with no pair
    // rows from being scored as a clean pass by default.
    let touchedCount: number;
    if (casePairs.length > 0) {
      touchedCount = pairTouched;
      casesFromPairs += 1;
    } else if (diffable) {
      touchedCount = diffTouched;
      casesFromDiff += 1;
    } else {
      touchedCount = 0;
      casesAssumedPassed += 1;
    }

    const passed = Math.max(0, c.sceneCount - touchedCount);

    numerator += passed;
    denominator += c.sceneCount;
    caseCount += 1;

    if (director) {
      const bucket = byDirector.get(director) ?? { passed: 0, total: 0 };
      bucket.passed += passed;
      bucket.total += c.sceneCount;
      byDirector.set(director, bucket);
    }

    // A compound label lands in every one of its tags, so these buckets overlap and their
    // totals sum past the overall denominator — see `normalizeGenreTags`.
    for (const genreKey of normalizeGenreTags(c.genre)) {
      const genreBucket = byGenre.get(genreKey) ?? { passed: 0, total: 0 };
      genreBucket.passed += passed;
      genreBucket.total += c.sceneCount;
      byGenre.set(genreKey, genreBucket);
    }
  }

  return {
    numerator,
    denominator,
    rate: denominator === 0 ? null : numerator / denominator,
    caseCount,
    excludedCases,
    casesFromPairs,
    casesFromDiff,
    casesAssumedPassed,
    reconciliation,
    byDirector: bucketRate(
      [...byDirector.entries()].map(([key, { passed, total }]) => ({
        key,
        passed,
        total,
        rate: total === 0 ? 0 : passed / total,
      }))
    ),
    byGenre: bucketRate(
      [...byGenre.entries()].map(([key, { passed, total }]) => ({
        key,
        passed,
        total,
        rate: total === 0 ? 0 : passed / total,
      }))
    ),
  };
}

/**
 * The cases a first-pass rate may honestly be computed over: a director either signed off
 * on the draft, or corrected it.
 *
 * A case with pairs counts as reviewed whether or not the button was ever pressed — someone
 * demonstrably read it, and the sign-off marker postdates the corrections already recorded.
 * Everything else is an abstention: no edit and no approval is "nobody opened the stage",
 * and scoring it 100% is what put 153 unreviewed cases into a 98.7% headline.
 */
export function selectReviewedCases(
  pairs: AdaptationPairDocument[],
  cases: CaseSceneCount[]
): CaseSceneCount[] {
  const corrected = new Set(
    pairs
      .filter((pair) => pair.adopted !== false)
      .map((pair) => `${pair.projectId}_${pair.partIndex}`)
  );

  return cases.filter(
    (c) => c.reviewed === true || corrected.has(`${c.projectId}_${c.partIndex}`)
  );
}

const CASE_TARGET = 20;

/** Buckets shown per breakdown line before the tail is summarized. */
const BREAKDOWN_LIMIT = 12;

/**
 * `stats` must be the **reviewed** set — the headline rate is only defined over cases a
 * director actually looked at. `context`, when given, is the same computation over every
 * scoreable case and is printed as a dimmer second line: useful for knowing how much of the
 * corpus is still unreviewed, never the number to quote.
 */
export function renderFirstPassReport(
  stats: FirstPassStats,
  context?: FirstPassStats
): string {
  const lines: string[] = [];

  const contextLine = () => {
    if (!context || context.rate === null) return;
    const abstained = context.caseCount - stats.caseCount;
    lines.push(
      `  unreviewed:   ${abstained} case${abstained === 1 ? '' : 's'} not signed off ` +
        `(all-cases rate ${(context.rate * 100).toFixed(1)}% — not a quality measure)`
    );
  };

  if (stats.rate === null) {
    lines.push(
      `first-pass rate   n/a (no reviewed cases yet)` +
        (stats.excludedCases > 0 ? `   (${stats.excludedCases} cases excluded — not yet imported)` : '')
    );
    contextLine();
    return lines.join('\n');
  }

  lines.push(
    `first-pass rate   ${(stats.rate * 100).toFixed(1)}%   (target 80%)   ` +
      `${stats.numerator}/${stats.denominator} reviewed scenes passed untouched`
  );
  contextLine();

  // Capped: the breakdown exists to be read at a glance, and an uncapped tail buried the
  // whole report in one line when the corpus widened to 157 cases.
  const inline = (entries: DirectorOrGenreRate[], limit = BREAKDOWN_LIMIT) => {
    if (entries.length === 0) return '(none)';
    const shown = entries
      .slice(0, limit)
      .map((entry) => `${entry.key} ${(entry.rate * 100).toFixed(1)}% (${entry.passed}/${entry.total})`)
      .join('  ·  ');
    const hidden = entries.length - Math.min(limit, entries.length);
    return hidden > 0 ? `${shown}  …+${hidden} more` : shown;
  };

  lines.push(`  by director:  ${inline(stats.byDirector)}`);
  lines.push(`  by genre:     ${inline(stats.byGenre)}`);
  lines.push(
    `  cases:        ${stats.caseCount} of ${CASE_TARGET}` +
      `   (${stats.casesFromPairs} scored from pairs, ${stats.casesFromDiff} from diff` +
      (stats.casesAssumedPassed > 0 ? `, ${stats.casesAssumedPassed} assumed passed` : '') +
      ')'
  );

  // Printed whenever both methods had something to say: if the diff cannot reproduce the
  // pair count on the cases that have both, it should not be trusted on the cases that
  // only have a diff.
  const { cases, pairTouched, diffTouched, disagreeing } = stats.reconciliation;
  if (cases > 0) {
    const verdict =
      disagreeing === 0
        ? 'agree'
        : `disagree on ${disagreeing}/${cases} case${disagreeing === 1 ? '' : 's'}`;
    lines.push(
      `  methods:      ${verdict} — pairs saw ${pairTouched} touched, diff saw ${diffTouched} ` +
        `(over ${cases} case${cases === 1 ? '' : 's'} carrying both)`
    );
  }

  if (stats.excludedCases > 0) {
    lines.push(`  (${stats.excludedCases} cases excluded — not yet imported)`);
  }

  return lines.join('\n');
}

const BAR_MAX = 40;

function bar(count: number): string {
  return '#'.repeat(Math.min(count, BAR_MAX));
}

function pad(value: string, width: number): string {
  return value.length >= width ? value : value + ' '.repeat(width - value.length);
}

function padStart(value: string, width: number): string {
  return value.length >= width ? value : ' '.repeat(width - value.length) + value;
}

export function renderReport(stats: PairStats, filters: PairFilters = {}): string {
  const lines: string[] = [];

  const active = Object.entries(filters)
    .filter(([, value]) => Boolean(value))
    .map(([key, value]) => `--${key} ${value}`);
  if (active.length > 0) {
    lines.push(`filters: ${active.join('  ')}`);
    lines.push('');
  }

  if (stats.total === 0) {
    lines.push(
      stats.rejected > 0
        ? `No adaptation pairs match (${stats.rejected} excluded as adopted=false).`
        : 'No adaptation pairs match.'
    );
    return lines.join('\n');
  }

  // #886: reason codes survive pooling ko/en, but the sentences below do not — a Korean
  // pair's `reasonNote` is about Korean prose, an English pair's about the old translation.
  if (stats.byLanguage.length > 1 && !filters.language) {
    lines.push(
      `!! pooling ${stats.byLanguage.map((l) => `${l.key} ${l.count}`).join(' + ')} — ` +
        `re-run with --language ko or --language en, sentence-level stats are not comparable across them`
    );
    lines.push('');
  }

  const codeWidth = Math.max(9, ...stats.byCode.map((entry) => entry.code.length + 1));
  const countWidth = Math.max(2, String(stats.total).length);

  for (const entry of stats.byCode) {
    lines.push(
      `${pad(entry.code, codeWidth)}${padStart(String(entry.count), countWidth)}  ` +
        `(${Math.round(entry.share * 100)}%)   ${bar(entry.count)}`
    );
  }
  lines.push(`${pad('(uncoded)', codeWidth)}${padStart(String(stats.uncoded), countWidth)}`);
  lines.push('');
  lines.push(
    `${stats.total} pairs — ${stats.coded} coded, ${stats.uncoded} uncoded. Shares are of coded pairs.` +
      (stats.rejected > 0 ? ` (${stats.rejected} excluded as adopted=false)` : '')
  );

  // The sentences are the point. A count cannot tell "one real pattern" from "eleven
  // unrelated calls that landed in the same bucket", and that is the difference between
  // a rule worth writing and a taxonomy that needs revising.
  for (const entry of stats.byCode) {
    lines.push('');
    lines.push(`-- ${entry.code} sentences --`);
    if (entry.sentences.length === 0) {
      lines.push(' (none written)');
    } else {
      for (const sentence of entry.sentences) {
        lines.push(` . ${sentence}`);
      }
    }
    if (entry.missingSentences > 0) {
      lines.push(` (${entry.missingSentences} coded without a sentence)`);
    }
  }

  const inline = (entries: Tally[]) =>
    entries.map((entry) => `${entry.key} ${entry.count}`).join(' / ') || '(none)';

  lines.push('');
  lines.push(`by director:  ${inline(stats.byDirector)}`);
  lines.push(`by genre:     ${inline(stats.byGenre)}`);
  lines.push(`by language:  ${inline(stats.byLanguage)}`);

  return lines.join('\n');
}
