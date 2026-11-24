import { describe, expect, it } from 'vitest';
import { toRc3Run } from '../../services/firestore/rc3Runs';
import { formatRc3RunTag, rc3RunTags, seqById } from './runLabel';

const run = (id: string, partIndex: number | null) =>
  toRc3Run(id, { source: { partIndex, textDigest: '', paragraphCount: null } });

const partLabel = (n: number) => `Part ${n}`;

describe('rc3RunTags', () => {
  it('numbers runs per part, oldest first', () => {
    // newest first, as subscribeToRc3Runs delivers them
    const tags = rc3RunTags([run('d', 0), run('c', 1), run('b', 0), run('a', 1)]);
    expect(tags).toEqual({
      a: { part: 2, seq: 1 },
      b: { part: 1, seq: 1 },
      c: { part: 2, seq: 2 },
      d: { part: 1, seq: 2 },
    });
  });

  it('keeps old labels when a new run lands', () => {
    const before = rc3RunTags([run('b', 0), run('a', 0)]);
    const after = rc3RunTags([run('c', 0), run('b', 0), run('a', 0)]);
    expect(after.a).toEqual(before.a);
    expect(after.b).toEqual(before.b);
    expect(after.c).toEqual({ part: 1, seq: 3 });
  });

  it('groups runs without a part together', () => {
    expect(rc3RunTags([run('b', null), run('a', null)])).toEqual({
      a: { part: null, seq: 1 },
      b: { part: null, seq: 2 },
    });
  });
});

describe('formatRc3RunTag', () => {
  it('shows part and number', () => {
    expect(formatRc3RunTag({ part: 2, seq: 1 }, partLabel)).toBe('Part 2 · #1');
  });

  it('shows only the number when the run has no part', () => {
    expect(formatRc3RunTag({ part: null, seq: 3 }, partLabel)).toBe('#3');
  });

  it('falls back when the tag is missing', () => {
    expect(formatRc3RunTag(undefined, partLabel)).toBe('#?');
  });
});

describe('seqById (audit P1.7, UX-09)', () => {
  it('numbers oldest first, so a new doc does not shift the others', () => {
    expect(seqById([{ id: 'c' }, { id: 'b' }, { id: 'a' }])).toEqual({ a: 1, b: 2, c: 3 });
    expect(seqById([{ id: 'd' }, { id: 'c' }, { id: 'b' }, { id: 'a' }])).toEqual({ a: 1, b: 2, c: 3, d: 4 });
  });
});
