import { describe, expect, it, vi, beforeEach } from 'vitest';

const mockSetDoc = vi.fn();
const mockOnSnapshot = vi.fn();

vi.mock('firebase/firestore', () => ({
  collection: vi.fn((_db: unknown, ...path: string[]) => ({ path: path.join('/') })),
  doc: vi.fn((_db: unknown, ...path: string[]) => ({ path: path.join('/') })),
  onSnapshot: (...args: unknown[]) => mockOnSnapshot(...args),
  setDoc: (...args: unknown[]) => mockSetDoc(...args),
  Timestamp: { now: vi.fn(() => ({ seconds: 1000, marker: 'now' })) },
}));
vi.mock('@/lib/firestore', () => ({ db: {} }));

import {
  isRc3DirectionApproved,
  isRc3ScriptApproved,
  markRc3DirectionApproved,
  markRc3ScriptApproved,
  sortRc3Directions,
  sortRc3Runs,
  subscribeToRc3Directions,
  subscribeToRc3Runs,
  toRc3Direction,
  toRc3Run,
} from '../rc3Runs';
import type { Rc3Direction, Rc3Run } from '../types';

const ts = (seconds: number) => ({ seconds }) as unknown as Rc3Run['createdAt'];

describe('markRc3ScriptApproved', () => {
  beforeEach(() => mockSetDoc.mockReset());

  it('stores digest, approver and time on the run, merging only the approval key', async () => {
    await markRc3ScriptApproved('p1', 'run1', 'abc', { id: 'u1', name: 'PD' });

    expect(mockSetDoc).toHaveBeenCalledTimes(1);
    const [ref, data, options] = mockSetDoc.mock.calls[0];
    expect(ref).toEqual({ path: 'projects/p1/rc3Runs/run1' });
    expect(Object.keys(data)).toEqual(['approval']);
    expect(data.approval).toEqual({
      scriptDigest: 'abc',
      approvedBy: { id: 'u1', name: 'PD' },
      approvedAt: { seconds: 1000, marker: 'now' },
    });
    expect(options).toEqual({ merge: true });
  });
});

describe('toRc3Run', () => {
  it('a new run has no approval and empty lists', () => {
    const run = toRc3Run('r1', { status: 'running' });
    expect(run.approval).toBeNull();
    expect(run.calls).toEqual([]);
    expect(run.checkErrors).toEqual([]);
    expect(run.views).toBeNull();
    expect(run.id).toBe('r1');
  });

  it('keeps stored fields over defaults', () => {
    const run = toRc3Run('r1', { status: 'ready', checkErrors: ['UNKNOWN_ACTOR'] });
    expect(run.status).toBe('ready');
    expect(run.checkErrors).toEqual(['UNKNOWN_ACTOR']);
  });
});

describe('isRc3ScriptApproved', () => {
  const views = { story: 's', screenplay: 'p', scriptDigest: 'd1' };
  const approval = {
    scriptDigest: 'd1',
    approvedBy: { id: 'u', name: 'n' },
    approvedAt: ts(1) as never,
  };

  it('is true only when the approval digest matches the views digest', () => {
    expect(isRc3ScriptApproved(toRc3Run('r', { views, approval }))).toBe(true);
    expect(
      isRc3ScriptApproved(toRc3Run('r', { views, approval: { ...approval, scriptDigest: 'old' } }))
    ).toBe(false);
  });

  it('is false with no approval or no views', () => {
    expect(isRc3ScriptApproved(toRc3Run('r', { views }))).toBe(false);
    expect(isRc3ScriptApproved(toRc3Run('r', { approval }))).toBe(false);
  });
});

describe('sortRc3Runs / subscribeToRc3Runs', () => {
  it('sorts newest first, pending server timestamp first', () => {
    const runs = [
      toRc3Run('old', { createdAt: ts(1) }),
      toRc3Run('pending', { createdAt: null }),
      toRc3Run('new', { createdAt: ts(5) }),
    ];
    expect(sortRc3Runs(runs).map((r) => r.id)).toEqual(['pending', 'new', 'old']);
  });

  it('maps snapshot docs to runs and returns the unsubscribe', () => {
    const unsubscribe = vi.fn();
    mockOnSnapshot.mockImplementation((_ref: unknown, next: (s: unknown) => void) => {
      next({
        docs: [
          { id: 'a', data: () => ({ status: 'ready', createdAt: ts(1) }) },
          { id: 'b', data: () => ({ status: 'running', createdAt: ts(2) }) },
        ],
      });
      return unsubscribe;
    });
    const callback = vi.fn();

    const result = subscribeToRc3Runs('p1', callback);

    expect(result).toBe(unsubscribe);
    expect(callback.mock.calls[0][0].map((r: Rc3Run) => r.id)).toEqual(['b', 'a']);
  });
});

describe('markRc3DirectionApproved', () => {
  beforeEach(() => mockSetDoc.mockReset());

  it('stores digest, approver and time on the direction, merging only the approval key', async () => {
    await markRc3DirectionApproved('p1', 'run1', 'dir1', 'dd', { id: 'u1', name: 'PD' });

    expect(mockSetDoc).toHaveBeenCalledTimes(1);
    const [ref, data, options] = mockSetDoc.mock.calls[0];
    expect(ref).toEqual({ path: 'projects/p1/rc3Runs/run1/directions/dir1' });
    expect(Object.keys(data)).toEqual(['approval']);
    expect(data.approval).toEqual({
      directionDigest: 'dd',
      approvedBy: { id: 'u1', name: 'PD' },
      approvedAt: { seconds: 1000, marker: 'now' },
    });
    expect(options).toEqual({ merge: true });
  });
});

describe('toRc3Direction', () => {
  it('a new direction starts unapproved with empty lists and carries its run id', () => {
    const direction = toRc3Direction('d1', 'r1', { status: 'running' });
    expect(direction.approval).toBeNull();
    expect(direction.direction).toBeNull();
    expect(direction.assets).toEqual([]);
    expect(direction.missing).toEqual({ characters: [], locations: [] });
    expect(direction.id).toBe('d1');
    expect(direction.runId).toBe('r1');
  });

  it('keeps stored fields over defaults', () => {
    const direction = toRc3Direction('d1', 'r1', { status: 'ready', checkErrors: ['UNKNOWN_ASSET'] });
    expect(direction.status).toBe('ready');
    expect(direction.checkErrors).toEqual(['UNKNOWN_ASSET']);
  });
});

describe('isRc3DirectionApproved', () => {
  const approval = {
    directionDigest: 'dd1',
    approvedBy: { id: 'u', name: 'n' },
    approvedAt: ts(1) as never,
  };

  it('is true only when the approval digest matches the direction digest', () => {
    expect(
      isRc3DirectionApproved(toRc3Direction('d', 'r', { directionDigest: 'dd1', approval }))
    ).toBe(true);
    expect(
      isRc3DirectionApproved(
        toRc3Direction('d', 'r', { directionDigest: 'dd1', approval: { ...approval, directionDigest: 'old' } })
      )
    ).toBe(false);
  });

  it('is false with no approval or no digest', () => {
    expect(isRc3DirectionApproved(toRc3Direction('d', 'r', { directionDigest: 'dd1' }))).toBe(false);
    expect(isRc3DirectionApproved(toRc3Direction('d', 'r', { approval }))).toBe(false);
  });
});

describe('sortRc3Directions / subscribeToRc3Directions', () => {
  it('sorts newest first, pending server timestamp first', () => {
    const directions = [
      toRc3Direction('old', 'r', { createdAt: ts(1) }),
      toRc3Direction('pending', 'r', { createdAt: null }),
      toRc3Direction('new', 'r', { createdAt: ts(5) }),
    ];
    expect(sortRc3Directions(directions).map((d) => d.id)).toEqual(['pending', 'new', 'old']);
  });

  it('subscribes to the directions subcollection of the run and maps docs', () => {
    const unsubscribe = vi.fn();
    mockOnSnapshot.mockImplementation((ref: unknown, next: (s: unknown) => void) => {
      expect(ref).toEqual({ path: 'projects/p1/rc3Runs/r1/directions' });
      next({
        docs: [
          { id: 'a', data: () => ({ status: 'ready', createdAt: ts(1) }) },
          { id: 'b', data: () => ({ status: 'running', createdAt: ts(2) }) },
        ],
      });
      return unsubscribe;
    });
    const callback = vi.fn();

    const result = subscribeToRc3Directions('p1', 'r1', callback);

    expect(result).toBe(unsubscribe);
    const mapped = callback.mock.calls[0][0] as Rc3Direction[];
    expect(mapped.map((d) => d.id)).toEqual(['b', 'a']);
    expect(mapped.every((d) => d.runId === 'r1')).toBe(true);
  });
});
