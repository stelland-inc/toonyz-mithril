// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { toRc3Direction, toRc3Frame, toRc3Run, toRc3Storyboard } from '../../services/firestore/rc3Runs';

type Listener = { id: string; read: (items: unknown[], answered?: boolean) => void; fail: () => void };
const open = vi.hoisted(() => ({ list: [] as Listener[] }));

vi.mock('./useRc3SheetDocs', () => ({ useRc3SheetDocs: () => ({ props: [], backgrounds: [], loaded: false }) }));
vi.mock('../../services/firestore/rc3Runs', async (importOriginal) => {
  const held = (kind: string) => (...args: unknown[]) => {
    const [read, fail] = args.slice(-2) as [Listener['read'], (e: Error) => void];
    const listener = { id: [kind, ...args.slice(0, -2)].join('/'), read, fail: () => fail(new Error('denied')) };
    open.list.push(listener);
    return () => {
      open.list = open.list.filter((l) => l !== listener);
    };
  };
  return {
    ...(await importOriginal<typeof import('../../services/firestore/rc3Runs')>()),
    subscribeToRc3Runs: held('runs'),
    subscribeToRc3Directions: held('directions'),
    subscribeToRc3Storyboards: held('storyboards'),
    subscribeToRc3Frames: held('frames'),
  };
});

import { useRc3Upstream } from './useRc3Upstream';

const ts = (seconds: number) => ({ seconds }) as never;
const by = { approvedBy: { id: 'u', name: 'n' }, approvedAt: ts(1) };
const selection = { partIndex: null, runId: null, directionId: null, storyboardId: null, planId: null };
const run = (id: string) =>
  toRc3Run(id, {
    status: 'ready',
    views: { story: '', screenplay: '', scriptDigest: 'd' },
    approval: { scriptDigest: 'd', ...by },
  });
const direction = (id: string) =>
  toRc3Direction(id, 'r1', { status: 'ready', scriptDigest: 'd', directionDigest: 'dd', approval: { directionDigest: 'dd', ...by } });
const storyboard = (id: string) =>
  toRc3Storyboard(id, 'r1', 'd1', {
    status: 'ready',
    directionDigest: 'dd',
    storyboardDigest: 'sd',
    storyboard: { frames: [{ shot_id: 'SH1', asset_ids: [], start_state: 'S', visual_instruction: 'V' }] } as never,
  });

const listener = (id: string) => {
  const found = open.list.find((l) => l.id === id);
  if (!found) throw new Error(`no listener ${id}; open: ${open.list.map((l) => l.id).join(', ')}`);
  return found;
};
const answer = (id: string, items: unknown[], answered?: boolean) => act(() => listener(id).read(items, answered));
const fail = (id: string) => act(() => listener(id).fail());
const mount = (projectId: string | null = 'p1') =>
  renderHook(({ id }) => useRc3Upstream(id, true, 3, selection), { initialProps: { id: projectId } });

beforeEach(() => {
  open.list = [];
});
afterEach(cleanup);

describe('useRc3Upstream: still loading is not "there is none"', () => {
  it('runs: loading, then ready with none, with data, or error', () => {
    const { result } = mount();
    expect(result.current.runsState).toBe('loading');
    answer('runs/p1', []);
    expect(result.current.runsState).toBe('ready');
    answer('runs/p1', [run('r1')]);
    expect(result.current.runsState).toBe('ready');
    expect(result.current.run?.id).toBe('r1');
    fail('runs/p1');
    expect(result.current.runsState).toBe('error');
    expect(result.current.runsLoaded).toBe(false);
  });

  it('runs: an empty list the server has not answered for is still loading', () => {
    const { result } = mount();
    answer('runs/p1', [], false);
    expect(result.current.runsState).toBe('loading');
    answer('runs/p1', [], true);
    expect(result.current.runsState).toBe('ready');
  });

  it('runs: loading while no project is open yet', () => {
    expect(mount(null).result.current.runsState).toBe('loading');
  });

  it('another project: loading again, and none of the last one\'s runs are offered', () => {
    const { result, rerender } = mount();
    answer('runs/p1', [run('r1')]);
    rerender({ id: 'p2' });
    expect(result.current.runsState).toBe('loading');
    expect(result.current.runs).toEqual([]);
  });

  it('directions: loading, unanswered, ready with none, with data, or error', () => {
    const { result } = mount();
    answer('runs/p1', [run('r1')]);
    expect(result.current.directionsState).toBe('loading');
    answer('directions/p1/r1', [], false);
    expect(result.current.directionsState).toBe('loading');
    answer('directions/p1/r1', []);
    expect(result.current.directionsState).toBe('ready');
    answer('directions/p1/r1', [direction('d1')]);
    expect(result.current.direction?.id).toBe('d1');
    expect(result.current.directionsState).toBe('ready');
    fail('directions/p1/r1');
    expect(result.current.directionsState).toBe('error');
  });

  it('storyboards: loading, unanswered, ready with none, or error', () => {
    const { result } = mount();
    answer('runs/p1', [run('r1')]);
    answer('directions/p1/r1', [direction('d1')]);
    expect(result.current.storyboardsState).toBe('loading');
    answer('storyboards/p1/r1/d1', [], false);
    expect(result.current.storyboardsState).toBe('loading');
    answer('storyboards/p1/r1/d1', []);
    expect(result.current.storyboardsState).toBe('ready');
    fail('storyboards/p1/r1/d1');
    expect(result.current.storyboardsState).toBe('error');
  });

  it('storyboards with data: "none approved" is known only when every one\'s frames are read', () => {
    const { result } = mount();
    answer('runs/p1', [run('r1')]);
    answer('directions/p1/r1', [direction('d1')]);
    answer('storyboards/p1/r1/d1', [storyboard('s1'), storyboard('s2')]);
    expect(result.current.storyboards).toEqual([]);
    expect(result.current.storyboardsState).toBe('loading');
    expect(result.current.storyboardsLoaded).toBe(true);
    const frame = toRc3Frame('SH1', { order: 0, status: 'done' });
    answer('frames/p1/r1/d1/s1', [frame]);
    expect(result.current.storyboardsState).toBe('loading');
    answer('frames/p1/r1/d1/s2', [frame], false);
    expect(result.current.storyboardsState).toBe('loading');
    answer('frames/p1/r1/d1/s2', [frame]);
    expect(result.current.storyboardsState).toBe('ready');
    fail('frames/p1/r1/d1/s1');
    expect(result.current.storyboardsState).toBe('error');
  });
});
