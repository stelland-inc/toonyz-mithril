import { describe, expect, it } from 'vitest';
import {
  aggregatePairs,
  computeFirstPassRate,
  countTouchedByDiff,
  filterPairs,
  normalizeGenreTags,
  renderFirstPassReport,
  renderReport,
  selectReviewedCases,
} from '../lib/adaptationPairStats';
import type { CaseSceneCount } from '../lib/adaptationPairStats';
import type {
  AdaptationPairDocument,
  AdaptedScene,
} from '../../src/components/Mithril/services/firestore/types';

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

  it('slices by sourceLanguage, treating an unstamped pair as en (#886)', () => {
    const langPairs = [
      pair({ pairId: 'ko', sourceLanguage: 'ko' }),
      pair({ pairId: 'en', sourceLanguage: 'en' }),
      pair({ pairId: 'unstamped', sourceLanguage: undefined }),
    ];
    expect(filterPairs(langPairs, { language: 'ko' }).map((p) => p.pairId)).toEqual(['ko']);
    expect(filterPairs(langPairs, { language: 'en' }).map((p) => p.pairId)).toEqual([
      'en',
      'unstamped',
    ]);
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

  it('warns when ko and en pairs are pooled without --language (#886)', () => {
    const report = renderReport(
      aggregatePairs([pair({ sourceLanguage: 'ko' }), pair({ sourceLanguage: 'en' })])
    );

    expect(report).toContain('!! pooling');
    expect(report).toContain('--language ko or --language en');
  });

  it('does not warn once --language narrows to one bucket', () => {
    const report = renderReport(
      aggregatePairs(filterPairs([pair({ sourceLanguage: 'ko' }), pair({ sourceLanguage: 'en' })], {
        language: 'ko',
      })),
      { language: 'ko' }
    );

    expect(report).not.toContain('!! pooling');
  });
});

function sceneCase(overrides: Partial<CaseSceneCount> = {}): CaseSceneCount {
  return {
    projectId: 'p1',
    partIndex: 0,
    sceneCount: 10,
    genre: 'romance',
    ...overrides,
  };
}

describe('computeFirstPassRate', () => {
  it('scores a case with no pairs as 100% passed', () => {
    const stats = computeFirstPassRate([], [sceneCase({ sceneCount: 5 })], 0);

    expect(stats).toMatchObject({ numerator: 5, denominator: 5, rate: 1, caseCount: 1 });
  });

  it('counts distinct sceneUid, not pair count — two corrections to one scene is one miss', () => {
    const stats = computeFirstPassRate(
      [
        pair({ sceneUid: 's1', op: 'patch', reasonCode: null }),
        pair({ sceneUid: 's1', op: 'patch', reasonCode: 'CUT-01' }),
      ],
      [sceneCase({ sceneCount: 10 })],
      0
    );

    expect(stats).toMatchObject({ numerator: 9, denominator: 10, rate: 0.9 });
  });

  it('excludes adopted=false pairs from the touched set (#761)', () => {
    const stats = computeFirstPassRate(
      [pair({ sceneUid: 's1', adopted: false })],
      [sceneCase({ sceneCount: 10 })],
      0
    );

    expect(stats).toMatchObject({ numerator: 10, denominator: 10, rate: 1 });
  });

  it('returns null rate with zero scoreable cases, distinct from a 0% rate', () => {
    const stats = computeFirstPassRate([], [], 3);

    expect(stats.rate).toBeNull();
    expect(stats.excludedCases).toBe(3);
  });

  it('attributes a case to its single director, and to (mixed) when pairs disagree', () => {
    const stats = computeFirstPassRate(
      [
        pair({ projectId: 'p1', partIndex: 0, sceneUid: 's1', directorName: 'Kim' }),
        pair({ projectId: 'p2', partIndex: 0, sceneUid: 's1', directorName: 'Kim' }),
        pair({ projectId: 'p2', partIndex: 0, sceneUid: 's2', directorName: 'Park' }),
      ],
      [
        sceneCase({ projectId: 'p1', partIndex: 0, sceneCount: 10 }),
        sceneCase({ projectId: 'p2', partIndex: 0, sceneCount: 10 }),
      ],
      0
    );

    expect(stats.byDirector).toEqual([
      { key: '(mixed)', passed: 8, total: 10, rate: 0.8 },
      { key: 'Kim', passed: 9, total: 10, rate: 0.9 },
    ]);
  });

  it('leaves a zero-pair case out of the by-director breakdown but keeps it in the overall rate', () => {
    const stats = computeFirstPassRate(
      [pair({ projectId: 'p1', partIndex: 0, sceneUid: 's1', directorName: 'Kim' })],
      [
        sceneCase({ projectId: 'p1', partIndex: 0, sceneCount: 10 }),
        sceneCase({ projectId: 'p2', partIndex: 0, sceneCount: 5 }),
      ],
      0
    );

    expect(stats).toMatchObject({ numerator: 14, denominator: 15, caseCount: 2 });
    expect(stats.byDirector).toEqual([{ key: 'Kim', passed: 9, total: 10, rate: 0.9 }]);
  });

  it('filters cases by project and genre directly', () => {
    const stats = computeFirstPassRate(
      [],
      [
        sceneCase({ projectId: 'p1', genre: 'romance', sceneCount: 10 }),
        sceneCase({ projectId: 'p2', genre: 'action', sceneCount: 20 }),
      ],
      0,
      { project: 'p1' }
    );

    expect(stats).toMatchObject({ denominator: 10, caseCount: 1 });

    const byGenre = computeFirstPassRate(
      [],
      [
        sceneCase({ projectId: 'p1', genre: 'romance', sceneCount: 10 }),
        sceneCase({ projectId: 'p2', genre: 'action', sceneCount: 20 }),
      ],
      0,
      { genre: 'ACTION' }
    );
    expect(byGenre).toMatchObject({ denominator: 20, caseCount: 1 });
  });

  it('filters cases by derived director, skipping unattributed and mismatched ones', () => {
    const stats = computeFirstPassRate(
      [
        pair({ projectId: 'p1', partIndex: 0, sceneUid: 's1', directorName: 'Kim' }),
        pair({ projectId: 'p2', partIndex: 0, sceneUid: 's1', directorName: 'Park' }),
      ],
      [
        sceneCase({ projectId: 'p1', partIndex: 0, sceneCount: 10 }),
        sceneCase({ projectId: 'p2', partIndex: 0, sceneCount: 10 }),
        sceneCase({ projectId: 'p3', partIndex: 0, sceneCount: 10 }),
      ],
      0,
      { director: 'Kim' }
    );

    expect(stats).toMatchObject({ numerator: 9, denominator: 10, caseCount: 1 });
  });
});

describe('renderFirstPassReport', () => {
  it('prints the rate, breakdowns, and case count', () => {
    const report = renderFirstPassReport(
      computeFirstPassRate(
        [pair({ projectId: 'p1', partIndex: 0, sceneUid: 's1', directorName: 'Kim', genre: 'romance' })],
        [sceneCase({ projectId: 'p1', partIndex: 0, sceneCount: 10, genre: 'romance' })],
        2
      )
    );

    expect(report).toContain(
      'first-pass rate   90.0%   (target 80%)   9/10 reviewed scenes passed untouched'
    );
    expect(report).toContain('by director:  Kim 90.0% (9/10)');
    expect(report).toContain('by genre:     romance 90.0% (9/10)');
    expect(report).toContain('cases:        1 of 20');
    expect(report).toContain('2 cases excluded — not yet imported');
  });

  it('reports n/a, not 0%, when nothing has been reviewed', () => {
    const report = renderFirstPassReport(computeFirstPassRate([], [], 0));
    expect(report).toContain('n/a (no reviewed cases yet)');
  });
});

function scene(overrides: Partial<AdaptedScene> = {}): AdaptedScene {
  return {
    sceneTitle: 'rooftop standoff',
    narrativeBeat: 'she refuses to come down',
    hookType: 'escalation',
    clips: [],
    charactersFeatured: ['Yuna'],
    ...overrides,
  };
}

describe('countTouchedByDiff', () => {
  it('counts nothing when the two arrays are identical', () => {
    const scenes = [scene({ sceneTitle: 'a' }), scene({ sceneTitle: 'b' })];
    expect(countTouchedByDiff(scenes, scenes.map((s) => ({ ...s })))).toBe(0);
  });

  it('counts an edited scene', () => {
    const original = [scene({ sceneTitle: 'a' }), scene({ sceneTitle: 'b' })];
    const adapted = [scene({ sceneTitle: 'a' }), scene({ sceneTitle: 'b, rewritten' })];
    expect(countTouchedByDiff(original, adapted)).toBe(1);
  });

  it('ignores sceneUid and clipUid, which are minted at write time', () => {
    const original = [scene({ sceneUid: 'from-the-job-doc' })];
    const adapted = [scene({ sceneUid: 'minted-later-by-the-frontend' })];
    expect(countTouchedByDiff(original, adapted)).toBe(0);
  });

  it('treats an explicit null as equal to an absent key', () => {
    const original = [scene({ directingIntent: undefined })];
    const adapted = [scene({ directingIntent: null as unknown as string })];
    expect(countTouchedByDiff(original, adapted)).toBe(0);
  });

  it('ignores key order', () => {
    const original = [{ b: 2, a: 1 } as unknown as AdaptedScene];
    const adapted = [{ a: 1, b: 2 } as unknown as AdaptedScene];
    expect(countTouchedByDiff(original, adapted)).toBe(0);
  });

  it('counts a deleted scene as touched', () => {
    const original = [scene({ sceneTitle: 'a' }), scene({ sceneTitle: 'b' })];
    expect(countTouchedByDiff(original, [scene({ sceneTitle: 'a' })])).toBe(1);
  });

  it('does not count an added scene — the denominator is the draft', () => {
    const original = [scene({ sceneTitle: 'a' })];
    const adapted = [scene({ sceneTitle: 'a' }), scene({ sceneTitle: 'brand new' })];
    expect(countTouchedByDiff(original, adapted)).toBe(0);
  });

  it('counts a reordered scene as touched — position is part of the sign-off', () => {
    const original = [
      scene({ sceneUid: 'u1', sceneTitle: 'a' }),
      scene({ sceneUid: 'u2', sceneTitle: 'b' }),
    ];
    const adapted = [
      scene({ sceneUid: 'u2', sceneTitle: 'b' }),
      scene({ sceneUid: 'u1', sceneTitle: 'a' }),
    ];
    expect(countTouchedByDiff(original, adapted)).toBe(2);
  });

  it('joins on sceneUid, so an edit is attributed to the scene that moved, not its slot', () => {
    const original = [
      scene({ sceneUid: 'u1', sceneTitle: 'a' }),
      scene({ sceneUid: 'u2', sceneTitle: 'b' }),
      scene({ sceneUid: 'u3', sceneTitle: 'c' }),
    ];
    // u1 and u2 swap; u3 stays put and is untouched.
    const adapted = [
      scene({ sceneUid: 'u2', sceneTitle: 'b' }),
      scene({ sceneUid: 'u1', sceneTitle: 'a' }),
      scene({ sceneUid: 'u3', sceneTitle: 'c' }),
    ];
    expect(countTouchedByDiff(original, adapted)).toBe(2);
  });

  it('falls back to positional when the uids do not overlap (a backfilled case)', () => {
    const original = [scene({ sceneUid: 'job-1', sceneTitle: 'a' })];
    const adapted = [scene({ sceneUid: 'later-1', sceneTitle: 'a, rewritten' })];
    expect(countTouchedByDiff(original, adapted)).toBe(1);
  });

  it('returns 0 when there is nothing to diff against', () => {
    expect(countTouchedByDiff(undefined, [scene()])).toBe(0);
    expect(countTouchedByDiff([scene()], undefined)).toBe(0);
  });
});

describe('computeFirstPassRate — diff fallback', () => {
  it('scores a case with no pairs by diffing, instead of assuming a clean pass', () => {
    const original = [scene({ sceneTitle: 'a' }), scene({ sceneTitle: 'b' })];
    const adapted = [scene({ sceneTitle: 'a' }), scene({ sceneTitle: 'b, rewritten' })];

    const stats = computeFirstPassRate(
      [],
      [sceneCase({ sceneCount: 2, originalScenes: original, adaptedScenes: adapted })],
      0
    );

    expect(stats.numerator).toBe(1);
    expect(stats.denominator).toBe(2);
    expect(stats.casesFromDiff).toBe(1);
    expect(stats.casesAssumedPassed).toBe(0);
  });

  it('still assumes a pass when the case carries neither pairs nor scene arrays', () => {
    const stats = computeFirstPassRate([], [sceneCase({ sceneCount: 4 })], 0);
    expect(stats.numerator).toBe(4);
    expect(stats.casesAssumedPassed).toBe(1);
    expect(stats.casesFromDiff).toBe(0);
  });

  it('prefers pairs over the diff where both exist', () => {
    const original = [scene({ sceneTitle: 'a' }), scene({ sceneTitle: 'b' })];
    // The diff would see both scenes as touched; the single pair says one.
    const adapted = [scene({ sceneTitle: 'a!' }), scene({ sceneTitle: 'b!' })];

    const stats = computeFirstPassRate(
      [pair({ projectId: 'p1', partIndex: 0, sceneUid: 's1' })],
      [sceneCase({ sceneCount: 2, originalScenes: original, adaptedScenes: adapted })],
      0
    );

    expect(stats.numerator).toBe(1);
    expect(stats.casesFromPairs).toBe(1);
    expect(stats.casesFromDiff).toBe(0);
  });

  it('reports how the two methods compare on cases carrying both', () => {
    const original = [scene({ sceneTitle: 'a' }), scene({ sceneTitle: 'b' })];
    const adapted = [scene({ sceneTitle: 'a!' }), scene({ sceneTitle: 'b!' })];

    const stats = computeFirstPassRate(
      [pair({ projectId: 'p1', partIndex: 0, sceneUid: 's1' })],
      [sceneCase({ sceneCount: 2, originalScenes: original, adaptedScenes: adapted })],
      0
    );

    expect(stats.reconciliation).toEqual({
      cases: 1,
      pairTouched: 1,
      diffTouched: 2,
      disagreeing: 1,
    });
    expect(renderFirstPassReport(stats)).toContain('methods:      disagree on 1/1 case');
  });

  it('reports agreement when the two methods match', () => {
    const original = [scene({ sceneUid: 'u1', sceneTitle: 'a' }), scene({ sceneUid: 'u2', sceneTitle: 'b' })];
    const adapted = [scene({ sceneUid: 'u1', sceneTitle: 'a!' }), scene({ sceneUid: 'u2', sceneTitle: 'b' })];

    const stats = computeFirstPassRate(
      [pair({ projectId: 'p1', partIndex: 0, sceneUid: 'u1' })],
      [sceneCase({ sceneCount: 2, originalScenes: original, adaptedScenes: adapted })],
      0
    );

    expect(stats.reconciliation.disagreeing).toBe(0);
    expect(renderFirstPassReport(stats)).toContain('methods:      agree');
  });
});

describe('normalizeGenreTags', () => {
  it('collapses case variants of one genre', () => {
    for (const raw of ['Fantasy', 'fantasy', 'FANTASY', '  Fantasy  ']) {
      expect(normalizeGenreTags(raw)).toEqual(['fantasy']);
    }
  });

  it('maps Korean and English labels to the same tag', () => {
    expect(normalizeGenreTags('판타지')).toEqual(['fantasy']);
    expect(normalizeGenreTags('무협')).toEqual(['wuxia']);
    expect(normalizeGenreTags('Martial Arts')).toEqual(['wuxia']);
  });

  it('pulls every component genre out of a compound label', () => {
    expect(normalizeGenreTags('Fantasy Regression Drama')).toEqual([
      'drama',
      'fantasy',
      'regression',
    ]);
    expect(normalizeGenreTags('회귀, 판타지, 육아')).toEqual(['fantasy', 'regression']);
    expect(normalizeGenreTags('Romance / Drama')).toEqual(['drama', 'romance']);
  });

  it('matches a qualified genre on its head noun', () => {
    expect(normalizeGenreTags('어반 판타지, 회귀, 액션')).toEqual([
      'action',
      'fantasy',
      'regression',
    ]);
    expect(normalizeGenreTags('Romantic Fantasy')).toEqual(['fantasy', 'romance']);
  });

  it('requires a whole token for tags short enough to appear inside other words', () => {
    expect(normalizeGenreTags('BL, 현대 로맨스')).toEqual(['bl', 'romance']);
    // "problem" contains "bl" as a substring and must not be tagged as BL.
    expect(normalizeGenreTags('problem drama')).toEqual(['drama']);
  });

  it('flags an unrecognized label instead of passing it through', () => {
    expect(normalizeGenreTags('cooking show')).toEqual(['(unclassified)']);
  });

  it('reports a missing genre as unknown', () => {
    expect(normalizeGenreTags(undefined)).toEqual(['(unknown)']);
    expect(normalizeGenreTags('   ')).toEqual(['(unknown)']);
  });
});

describe('genre filtering and bucketing', () => {
  it('filters by canonical tag across languages', () => {
    const pairs = [
      pair({ sceneUid: 'u1', genre: '판타지, 회귀' }),
      pair({ sceneUid: 'u2', genre: 'Fantasy Comedy' }),
      pair({ sceneUid: 'u3', genre: 'Modern Romance' }),
    ];
    expect(filterPairs(pairs, { genre: 'fantasy' })).toHaveLength(2);
  });

  it('still honours an exact stored label', () => {
    const pairs = [pair({ genre: 'Fantasy Comedy' })];
    expect(filterPairs(pairs, { genre: 'Fantasy Comedy' })).toHaveLength(1);
  });

  it('counts a compound genre into every tag it carries', () => {
    const stats = computeFirstPassRate(
      [],
      [sceneCase({ sceneCount: 4, genre: 'Fantasy Regression Drama' })],
      0
    );
    const keys = stats.byGenre.map((entry) => entry.key).sort();
    expect(keys).toEqual(['drama', 'fantasy', 'regression']);
    // Buckets overlap by design: each sees all 4 scenes.
    for (const entry of stats.byGenre) expect(entry.total).toBe(4);
  });

  it('summarizes the tail instead of printing every bucket', () => {
    // 13 distinct canonical tags against a 12-bucket render cap.
    const genres = [
      'fantasy',
      'romance',
      'drama',
      'thriller',
      'action',
      'comedy',
      '회귀',
      '환생',
      '무협',
      '복수',
      '정치',
      'mystery',
      'supernatural',
    ];
    const cases = genres.map((genre, index) =>
      sceneCase({ projectId: `p${index}`, sceneCount: 2, genre })
    );
    const report = renderFirstPassReport(computeFirstPassRate([], cases, 0));
    expect(report).toContain('…+1 more');
  });
});

describe('selectReviewedCases', () => {
  it('keeps a case a director signed off on', () => {
    const cases = [sceneCase({ reviewed: true }), sceneCase({ projectId: 'p2' })];
    expect(selectReviewedCases([], cases)).toHaveLength(1);
  });

  it('keeps a corrected case even with no sign-off — someone demonstrably read it', () => {
    const cases = [sceneCase({ projectId: 'p1', partIndex: 0 })];
    expect(selectReviewedCases([pair({ projectId: 'p1', partIndex: 0 })], cases)).toHaveLength(1);
  });

  it('does not let a rejected correction stand in for a review', () => {
    const cases = [sceneCase({ projectId: 'p1', partIndex: 0 })];
    const pairs = [pair({ projectId: 'p1', partIndex: 0, adopted: false })];
    expect(selectReviewedCases(pairs, cases)).toHaveLength(0);
  });

  it('drops a case with neither sign-off nor corrections', () => {
    expect(selectReviewedCases([], [sceneCase()])).toHaveLength(0);
  });

  it('keeps the headline off the unreviewed corpus entirely', () => {
    const cases = [
      sceneCase({ projectId: 'p1', partIndex: 0, sceneCount: 2, reviewed: true }),
      ...Array.from({ length: 20 }, (_, index) =>
        sceneCase({ projectId: `unreviewed${index}`, sceneCount: 10 })
      ),
    ];
    const pairs = [pair({ projectId: 'p1', partIndex: 0, sceneUid: 'u1' })];

    const reviewed = computeFirstPassRate(pairs, selectReviewedCases(pairs, cases), 0);
    const all = computeFirstPassRate(pairs, cases, 0);

    // One of two reviewed scenes was corrected; the 200 unreviewed scenes stay out of it.
    expect(reviewed.rate).toBe(0.5);
    expect(all.rate).toBeGreaterThan(0.99);

    const report = renderFirstPassReport(reviewed, all);
    expect(report).toContain('50.0%');
    expect(report).toContain('20 cases not signed off');
    expect(report).toContain('not a quality measure');
  });
});
