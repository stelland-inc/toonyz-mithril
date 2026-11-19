import { describe, it, expect, vi, beforeEach } from 'vitest';

const getDocs = vi.fn();
vi.mock('firebase/firestore', () => ({
  collection: (_db: unknown, ...path: string[]) => ({ path: path.join('/') }),
  query: (c: unknown) => c,
  limit: () => ({}),
  getDocs: (c: { path: string }) => getDocs(c.path),
}));
vi.mock('@/lib/firestore', () => ({ db: {} }));

import { hasDownstreamOutput } from './downstream';

const ADAPTATION = 'projects/p1/storyAdaptation/data/parts';
const RC3 = 'projects/p1/rc3Runs';

function stub(nonEmpty: string[]) {
  getDocs.mockImplementation(async (path: string) => ({ empty: !nonEmpty.includes(path) }));
}

beforeEach(() => {
  getDocs.mockReset();
});

describe('hasDownstreamOutput', () => {
  it('is false when neither collection has a document', async () => {
    stub([]);
    expect(await hasDownstreamOutput('p1')).toBe(false);
  });

  it('is true for a Story Adaptation part doc', async () => {
    stub([ADAPTATION]);
    expect(await hasDownstreamOutput('p1')).toBe(true);
  });

  it('is true for an RC3 run', async () => {
    stub([RC3]);
    expect(await hasDownstreamOutput('p1')).toBe(true);
  });

  it('asks about this project only', async () => {
    stub([]);
    await hasDownstreamOutput('p1');
    expect(getDocs.mock.calls.map((c) => c[0]).sort()).toEqual([RC3, ADAPTATION].sort());
  });

  it('answers true when a read fails, so the PD is still asked', async () => {
    getDocs.mockRejectedValue(new Error('offline'));
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
    expect(await hasDownstreamOutput('p1')).toBe(true);
    spy.mockRestore();
  });
});
