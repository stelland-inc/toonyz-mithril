import { describe, expect, it } from 'vitest';
import { aggregatePairs, filterPairs, renderReport } from '../lib/adaptationPairStats';
import type { AdaptationPairDocument } from '../../src/components/Mithril/services/firestore/types';

function pair(overrides: Partial<AdaptationPairDocument> = {}): AdaptationPairDocument {
  return {
    pairId: 'p1_0_u1',
    projectId: 'p1',
    partIndex: 0,
    sceneUid: 'u1',
    op: 'patch',
    original: {} as AdaptationPairDocument['original'],
    edited: null,
    fromIndex: null,
    toIndex: null,
    reasonCode: 'CUT-01',
    reasonNote: 'corridor beat adds nothing',
    directorId: 'd-kim',
    directorName: 'Kim',
    genre: 'romance',
    targetDurationSeconds: 90,
    originalJobId: 'job-1',
    createdAt: {} as AdaptationPairDocument['createdAt'],
    updatedAt: {} as AdaptationPairDocument['updatedAt'],
    ...overrides,
  };
}

describe('aggregatePairs', () => {
  it('counts coded and uncoded pairs separately', () => {
    const stats = aggregatePairs([
      pair({ reasonCode: 'CUT-01' }),
      pair({ reasonCode: 'CUT-01' }),
      pair({ reasonCode: 'HOOK-01' }),
      pair({ reasonCode: null, reasonNote: '' }),
    ]);

    expect(stats.total).toBe(4);
    expect(stats.coded).toBe(3);
    expect(stats.uncoded).toBe(1);
  });

  it('shares are of coded pairs, not of the total', () => {
    const stats = aggregatePairs([
      pair({ reasonCode: 'CUT-01' }),
      pair({ reasonCode: 'CUT-01' }),
      pair({ reasonCode: 'CUT-01' }),
      pair({ reasonCode: 'HOOK-01' }),
      pair({ reasonCode: null }),
      pair({ reasonCode: null }),
    ]);

    expect(stats.byCode[0]).toMatchObject({ code: 'CUT-01', count: 3, share: 0.75 });
    expect(stats.byCode[1]).toMatchObject({ code: 'HOOK-01', count: 1, share: 0.25 });
  });

  it('sorts codes by count, descending', () => {
    const stats = aggregatePairs([
      pair({ reasonCode: 'HOOK-01' }),
      pair({ reasonCode: 'CUT-01' }),
      pair({ reasonCode: 'CUT-01' }),
    ]);

    expect(stats.byCode.map((entry) => entry.code)).toEqual(['CUT-01', 'HOOK-01']);
  });

  it('groups every sentence under its own code', () => {
    const stats = aggregatePairs([
      pair({ reasonCode: 'CUT-01', reasonNote: '90초 포맷에서 8초 무드씬은 사치' }),
      pair({ reasonCode: 'CUT-01', reasonNote: '복도 이동 장면 낭비' }),
      pair({ reasonCode: 'HOOK-01', reasonNote: 'opening is too slow' }),
    ]);

    expect(stats.byCode.find((entry) => entry.code === 'CUT-01')?.sentences).toEqual([
      '90초 포맷에서 8초 무드씬은 사치',
      '복도 이동 장면 낭비',
    ]);
    expect(stats.byCode.find((entry) => entry.code === 'HOOK-01')?.sentences).toEqual([
      'opening is too slow',
    ]);
  });

  it('counts a coded pair with a blank sentence rather than listing an empty line', () => {
    const stats = aggregatePairs([
      pair({ reasonCode: 'CUT-01', reasonNote: '   ' }),
      pair({ reasonCode: 'CUT-01', reasonNote: 'real reason' }),
    ]);

    expect(stats.byCode[0].sentences).toEqual(['real reason']);
    expect(stats.byCode[0].missingSentences).toBe(1);
  });

  it('tallies directors and genres over every pair, coded or not', () => {
    const stats = aggregatePairs([
      pair({ directorName: 'Kim', genre: 'romance' }),
      pair({ directorName: 'Kim', genre: 'action' }),
      pair({ directorName: 'Park', genre: 'action', reasonCode: null }),
    ]);

    expect(stats.byDirector).toEqual([
      { key: 'Kim', count: 2 },
      { key: 'Park', count: 1 },
    ]);
    expect(stats.byGenre).toEqual([
      { key: 'action', count: 2 },
      { key: 'romance', count: 1 },
    ]);
  });

  it('handles an empty collection', () => {
    const stats = aggregatePairs([]);

    expect(stats).toMatchObject({ total: 0, coded: 0, uncoded: 0, byCode: [], byDirector: [], byGenre: [] });
  });

  it('excludes adopted=false from every aggregate but still counts it separately (#761)', () => {
    const stats = aggregatePairs([
      pair({ reasonCode: 'CUT-01', directorName: 'Kim', genre: 'romance' }),
      pair({ reasonCode: 'CUT-01', directorName: 'Kim', genre: 'romance', adopted: false }),
      pair({ reasonCode: 'HOOK-01', directorName: 'Park', genre: 'action', adopted: true }),
    ]);

    expect(stats.total).toBe(2);
    expect(stats.rejected).toBe(1);
    expect(stats.byCode.find((entry) => entry.code === 'CUT-01')?.count).toBe(1);
    expect(stats.byDirector).toEqual([
      { key: 'Kim', count: 1 },
      { key: 'Park', count: 1 },
    ]);
  });

  it('treats adopted=undefined as counted, not rejected', () => {
    const stats = aggregatePairs([pair({ reasonCode: 'CUT-01' })]);

    expect(stats.total).toBe(1);
    expect(stats.rejected).toBe(0);
  });
});

describe('filterPairs', () => {
  const pairs = [
    pair({ pairId: 'a', projectId: 'p1', directorId: 'd-kim', directorName: 'Kim', genre: 'romance' }),
    pair({ pairId: 'b', projectId: 'p2', directorId: 'd-park', directorName: 'Park', genre: 'action' }),
    pair({ pairId: 'c', projectId: 'p1', directorId: 'd-park', directorName: 'Park', genre: 'romance' }),
  ];

  it('slices by project', () => {
    expect(filterPairs(pairs, { project: 'p1' }).map((p) => p.pairId)).toEqual(['a', 'c']);
  });

  it('slices by genre, case-insensitively', () => {
    expect(filterPairs(pairs, { genre: 'ROMANCE' }).map((p) => p.pairId)).toEqual(['a', 'c']);
  });

  it('slices by director name or id', () => {
    expect(filterPairs(pairs, { director: 'Park' }).map((p) => p.pairId)).toEqual(['b', 'c']);
    expect(filterPairs(pairs, { director: 'd-kim' }).map((p) => p.pairId)).toEqual(['a']);
  });

  it('combines filters', () => {
    expect(filterPairs(pairs, { director: 'Park', genre: 'romance' }).map((p) => p.pairId)).toEqual(['c']);
  });

  it('returns everything with no filters', () => {
    expect(filterPairs(pairs, {})).toHaveLength(3);
  });
});

describe('renderReport', () => {
  it('prints counts, shares, sentences and breakdowns', () => {
    const report = renderReport(
      aggregatePairs([
        pair({ reasonCode: 'CUT-01', reasonNote: 'first', directorName: 'Kim' }),
        pair({ reasonCode: 'CUT-01', reasonNote: 'second', directorName: 'Kim' }),
        pair({ reasonCode: 'HOOK-01', reasonNote: 'third', directorName: 'Park', genre: 'action' }),
        pair({ reasonCode: null, reasonNote: '', directorName: 'Park' }),
      ])
    );

    expect(report).toContain('CUT-01');
    expect(report).toContain('(67%)');
    expect(report).toContain('(uncoded)');
    expect(report).toContain('-- CUT-01 sentences --');
    expect(report).toContain(' . first');
    expect(report).toContain(' . second');
    expect(report).toContain('-- HOOK-01 sentences --');
    expect(report).toContain(' . third');
    expect(report).toContain('by director:  Kim 2 / Park 2');
    expect(report).toContain('by genre:     romance 3 / action 1');
  });

  it('echoes the active filters', () => {
    const report = renderReport(aggregatePairs([pair()]), { director: 'Kim', genre: 'romance' });

    expect(report).toContain('filters: --director Kim  --genre romance');
  });

  it('says so when nothing matches', () => {
    expect(renderReport(aggregatePairs([]), { project: 'nope' })).toContain(
      'No adaptation pairs match.'
    );
  });
});
