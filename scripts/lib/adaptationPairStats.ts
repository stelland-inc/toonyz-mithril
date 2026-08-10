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
