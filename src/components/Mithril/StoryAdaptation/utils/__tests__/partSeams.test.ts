import { describe, expect, it } from 'vitest';
import { buildPartSeams, seamHasProblem, type SeamPart } from '../partSeams';

const gap = (startRatio: number, endRatio: number) => ({ startRatio, endRatio, startChar: 0, endChar: 0, preview: '' });
const part = (gaps: ReturnType<typeof gap>[] = [], quotes: number[] = [], status: 'full' | 'partial' | 'unverified' = gaps.length ? 'partial' : 'full'): SeamPart => ({
  coverage: { status, coveredRatio: 1, gaps, unlocatedSceneCount: 0, locatedSceneCount: 5 },
  orderLint: { scenes: quotes.map((partIndex) => ({ sourceStartRatio: null, outOfPart: { partIndex, sourceStartRatio: 0.5 } })) } as SeamPart['orderLint'],
});

describe('buildPartSeams', () => {
  it('clean seam has no problem', () => {
    const [seam] = buildPartSeams({ 0: part(), 1: part() });
    expect(seam).toMatchObject({ from: 0, to: 1, skippedTail: 0, skippedHead: 0, overlap: 0, unverified: false });
    expect(seamHasProblem(seam)).toBe(false);
  });

  it('tail gap of part N is a skip', () => {
    const [seam] = buildPartSeams({ 0: part([gap(0.8, 1)]), 1: part() });
    expect(seam.skippedTail).toBeCloseTo(0.2);
    expect(seamHasProblem(seam)).toBe(true);
  });

  it('head gap of part N+1 is a skip', () => {
    const [seam] = buildPartSeams({ 0: part(), 1: part([gap(0, 0.3)]) });
    expect(seam.skippedHead).toBeCloseTo(0.3);
  });

  it('middle gaps are not a seam problem', () => {
    const [seam] = buildPartSeams({ 0: part([gap(0.4, 0.6)]), 1: part() });
    expect(seamHasProblem(seam)).toBe(false);
  });

  it('quotes of the neighbour, either direction, are an overlap', () => {
    const [seam] = buildPartSeams({ 0: part([], [1]), 1: part([], [0, 0]) });
    expect(seam.overlap).toBe(3);
  });

  it('quotes of a part further away are not a seam overlap', () => {
    const seams = buildPartSeams({ 0: part(), 1: part([], [3]) });
    expect(seams[0].overlap).toBe(0);
  });

  it('flags a seam with an unverified or missing report', () => {
    expect(buildPartSeams({ 0: part([], [], 'unverified'), 1: part() })[0].unverified).toBe(true);
    expect(buildPartSeams({ 0: { coverage: null }, 1: part() })[0].unverified).toBe(true);
  });

  it('makes no seam for a part that is not generated, or a lone part', () => {
    expect(buildPartSeams({ 0: part() })).toEqual([]);
    expect(buildPartSeams({ 0: part(), 2: part() })).toEqual([]);
  });
});
