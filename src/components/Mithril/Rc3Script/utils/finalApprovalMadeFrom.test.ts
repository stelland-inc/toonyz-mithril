import { describe, expect, it } from 'vitest';
import { toRc3Direction, toRc3Frame, toRc3Run, toRc3Storyboard } from '../../services/firestore/rc3Runs';
import { finalApprovalMadeFrom, shotNumber } from './finalApprovalMadeFrom';

const at = (iso: string) => ({ toDate: () => new Date(iso) }) as never;
const by = { id: 'u', name: 'U' };

const run = toRc3Run('r1', {
  source: { partIndex: 0, textDigest: 'x', paragraphCount: 1 },
  views: { scriptDigest: 'sd2' } as never,
  edits: [{ kind: 'edit', beatId: 'b', field: 'text', before: 'a', after: 'b', baseDigest: 'sd1', newDigest: 'sd2', by, at: at('2026-12-11T03:00:00Z') }],
});
const direction = toRc3Direction('d1', 'r1', { directionDigest: 'dd' });
const storyboard = toRc3Storyboard('s1', 'r1', 'd1', { storyboard: { frames: [{ shot_id: 'A' }, { shot_id: 'B' }] } as never });
const frames = [
  toRc3Frame('B', {
    imageKey: 'i2',
    drawnAt: '2026-12-11T02:00:00Z',
    history: [{ imageKey: 'i1', drawnAt: '2026-12-11T01:00:00Z' } as never],
  }),
];

const base = {
  run,
  direction,
  storyboard,
  frames,
  runTags: { r1: { part: 1, seq: 2 } },
  directionSeq: { d1: 3 },
  partLabel: (n: number) => `Part ${n}`,
};
const pins = [
  { kind: 'script' as const, id: 'r1', pin: 'sd1' },
  { kind: 'direction' as const, id: 'd1', pin: 'dd' },
  { kind: 'frame' as const, id: 'B', pin: 'i1' },
  { kind: 'frame' as const, id: 'A', pin: 'gone' },
];

describe('finalApprovalMadeFrom (#1105 D16)', () => {
  it('names the version approved (v1, before the edit), the direction, the image drawn first', () => {
    const got = finalApprovalMadeFrom({ ...base, approval: { pins, approvedAt: at('2026-12-11T02:30:00Z') } });
    expect(got).toEqual({
      scriptTag: 'Part 1 · #2',
      scriptVersion: 1,
      directionTag: '#3',
      directionVersion: 1,
      frames: [{ shot: '2', image: 1 }],
    });
  });

  it('a script approved at the current digest names the current version', () => {
    const got = finalApprovalMadeFrom({
      ...base,
      approval: { pins: [{ kind: 'script', id: 'r1', pin: 'sd2' }], approvedAt: at('2026-12-11T04:00:00Z') },
    });
    expect(got.scriptVersion).toBe(2);
  });

  it('leaves out what the data cannot back', () => {
    const got = finalApprovalMadeFrom({
      ...base,
      run: null,
      direction: null,
      frames: [],
      approval: { pins, approvedAt: at('2026-12-11T02:30:00Z') },
    });
    expect(got).toEqual({ scriptTag: null, scriptVersion: null, directionTag: null, directionVersion: null, frames: [] });
  });

  it('shot number is the storyboard position, else the id', () => {
    expect(shotNumber(storyboard, 'B')).toBe('2');
    expect(shotNumber(storyboard, 'Z')).toBe('Z');
    expect(shotNumber(null, 'Z')).toBe('Z');
  });
});
