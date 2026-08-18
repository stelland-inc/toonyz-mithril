/**
 * Pure aggregation for `npm run pairs:stats` (#737, epic #733).
 *
 * Kept out of the script entry point so it can be unit-tested: the script itself may not
 * be imported from a test, because loading it would run `main()` and reach Firestore.
 *
 * Nothing here touches Firebase — it takes plain `AdaptationPairDocument`s in and returns
 * counts, sentences, and a rendered report.
 */

import type { AdaptationPairDocument, ReasonCode } from '../../src/components/Mithril/services/firestore/types';

export interface PairFilters {
  /** Matches `directorId` or `directorName`, case-insensitively. */
  director?: string;
  /** Matches `genre`, case-insensitively. */
  genre?: string;
  /** Exact `projectId`. */
  project?: string;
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
}

function matches(value: string | undefined, needle: string): boolean {
  return (value ?? '').toLowerCase() === needle.toLowerCase();
}

export function filterPairs(
  pairs: AdaptationPairDocument[],
  filters: PairFilters
): AdaptationPairDocument[] {
  return pairs.filter((pair) => {
    if (filters.project && pair.projectId !== filters.project) return false;
    if (filters.genre && !matches(pair.genre, filters.genre)) return false;
    if (
      filters.director &&
      !matches(pair.directorId, filters.director) &&
      !matches(pair.directorName, filters.director)
    ) {
      return false;
    }
    return true;
  });
}

function tally(pairs: AdaptationPairDocument[], pick: (pair: AdaptationPairDocument) => string): Tally[] {
  const counts = new Map<string, number>();
  for (const pair of pairs) {
    const key = pick(pair) || '(unknown)';
    counts.set(key, (counts.get(key) ?? 0) + 1);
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
    byGenre: tally(counted, (pair) => pair.genre),
  };
}

export interface CaseSceneCount {
  projectId: string;
  partIndex: number;
  sceneCount: number;
  genre: string;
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
    if (filters.genre && !matches(c.genre, filters.genre)) return false;
    return true;
  });

  let numerator = 0;
  let denominator = 0;
  let caseCount = 0;
  const byDirector = new Map<string, { passed: number; total: number }>();
  const byGenre = new Map<string, { passed: number; total: number }>();

  for (const c of matchedCases) {
    const key = `${c.projectId}_${c.partIndex}`;
    const casePairs = pairsByCase.get(key) ?? [];
    const director = caseDirector(casePairs);

    if (filters.director) {
      if (!director || !matches(director, filters.director)) continue;
    }

    const touched = new Set(casePairs.map((pair) => pair.sceneUid));
    const passed = Math.max(0, c.sceneCount - touched.size);

    numerator += passed;
    denominator += c.sceneCount;
    caseCount += 1;

    if (director) {
      const bucket = byDirector.get(director) ?? { passed: 0, total: 0 };
      bucket.passed += passed;
      bucket.total += c.sceneCount;
      byDirector.set(director, bucket);
    }

    const genreKey = c.genre || '(unknown)';
    const genreBucket = byGenre.get(genreKey) ?? { passed: 0, total: 0 };
    genreBucket.passed += passed;
    genreBucket.total += c.sceneCount;
    byGenre.set(genreKey, genreBucket);
  }

  return {
    numerator,
    denominator,
    rate: denominator === 0 ? null : numerator / denominator,
    caseCount,
    excludedCases,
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

const CASE_TARGET = 20;

export function renderFirstPassReport(stats: FirstPassStats): string {
  const lines: string[] = [];

  if (stats.rate === null) {
    lines.push(
      `first-pass rate   n/a (no scoreable cases)` +
        (stats.excludedCases > 0 ? `   (${stats.excludedCases} cases excluded — not yet imported)` : '')
    );
    return lines.join('\n');
  }

  lines.push(
    `first-pass rate   ${(stats.rate * 100).toFixed(1)}%   (target 80%)   ` +
      `${stats.numerator}/${stats.denominator} scenes passed untouched`
  );

  const inline = (entries: DirectorOrGenreRate[]) =>
    entries
      .map((entry) => `${entry.key} ${(entry.rate * 100).toFixed(1)}% (${entry.passed}/${entry.total})`)
      .join('  ·  ') || '(none)';

  lines.push(`  by director:  ${inline(stats.byDirector)}`);
  lines.push(`  by genre:     ${inline(stats.byGenre)}`);
  lines.push(`  cases:        ${stats.caseCount} of ${CASE_TARGET}`);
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

  return lines.join('\n');
}
