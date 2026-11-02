// @vitest-environment jsdom
import { cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { toRc3Direction, toRc3Run } from '../../services/firestore/rc3Runs';
import type { Rc3Direction, Rc3Run } from '../../services/firestore/types';

let runs: Rc3Run[] = [];
let directions: Rc3Direction[] = [];

vi.mock('../../services/firestore/rc3Runs', async () => {
  const actual = await vi.importActual<typeof import('../../services/firestore/rc3Runs')>(
    '../../services/firestore/rc3Runs'
  );
  return {
    ...actual,
    subscribeToRc3Runs: (_p: string, cb: (r: Rc3Run[]) => void) => {
      cb(runs);
      return () => {};
    },
    subscribeToRc3Directions: (_p: string, _r: string, cb: (d: Rc3Direction[]) => void) => {
      cb(directions);
      return () => {};
    },
    subscribeToRc3Storyboards: () => () => {},
    subscribeToRc3Frames: () => () => {},
  };
});

import { useRc3Upstream } from './useRc3Upstream';

const ts = (seconds: number) => ({ seconds }) as never;
const selection = { runId: null, directionId: null, storyboardId: null };

const approvedRun = (scriptDigest: string) =>
  toRc3Run('r1', {
    status: 'ready',
    views: { story: '', screenplay: '', scriptDigest },
    approval: { scriptDigest, approvedBy: { id: 'u', name: 'n' }, approvedAt: ts(1) },
  });

const approvedDirection = (id: string, scriptDigest: string, createdAt: number) =>
  toRc3Direction(id, 'r1', {
    status: 'ready',
    scriptDigest,
    directionDigest: `dd-${id}`,
    createdAt: ts(createdAt),
    approval: { directionDigest: `dd-${id}`, approvedBy: { id: 'u', name: 'n' }, approvedAt: ts(1) },
  });

beforeEach(() => {
  runs = [approvedRun('d2')];
  directions = [];
});
afterEach(cleanup);

describe('useRc3Upstream directions (#995 D5)', () => {
  it('drops an approved direction made on an older script from the pickers', () => {
    directions = [approvedDirection('stale', 'd1', 5), approvedDirection('fresh', 'd2', 1)];

    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, selection));

    expect(result.current.directions.map((d) => d.id)).toEqual(['fresh']);
    // Stale one is newer, but the current one is chosen.
    expect(result.current.direction?.id).toBe('fresh');
  });

  it('has no direction while only stale ones exist', () => {
    directions = [approvedDirection('stale', 'd1', 5)];

    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, selection));

    expect(result.current.directions).toEqual([]);
    expect(result.current.direction).toBeNull();
  });

  it('ignores a stale direction even when the user had picked it', () => {
    directions = [approvedDirection('stale', 'd1', 5), approvedDirection('fresh', 'd2', 1)];

    const { result } = renderHook(() =>
      useRc3Upstream('p1', true, 2, { ...selection, directionId: 'stale' })
    );

    expect(result.current.direction?.id).toBe('fresh');
  });

  it('keeps a legacy direction with no pinned digest', () => {
    directions = [approvedDirection('legacy', '', 1)];

    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, selection));

    expect(result.current.directions.map((d) => d.id)).toEqual(['legacy']);
  });
});
