// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { Rc3Cut } from '../../services/firestore/types';

type Snapshot = (cuts: Rc3Cut[]) => void;

const subscribers: Snapshot[] = [];
const unsubscribe = vi.fn();
const subscribe = vi.fn(
  (_p: string, _r: string, _d: string, _s: string, _pl: string, callback: Snapshot) => {
    subscribers.push(callback);
    return unsubscribe;
  }
);

vi.mock('../../services/firestore/rc3Runs', async () => {
  const actual = await vi.importActual<typeof import('../../services/firestore/rc3Runs')>(
    '../../services/firestore/rc3Runs'
  );
  return {
    ...actual,
    subscribeToRc3Cuts: (p: string, r: string, d: string, s: string, pl: string, callback: Snapshot) =>
      subscribe(p, r, d, s, pl, callback),
  };
});

import { toRc3Cut } from '../../services/firestore/rc3Runs';
import { useRc3CutOrchestrator } from './useRc3CutOrchestrator';

const cut = (id: string, status: Rc3Cut['status'], extra: Partial<Rc3Cut> = {}) =>
  toRc3Cut(id, { status, ...extra });

const emit = (cuts: Rc3Cut[], index = subscribers.length - 1) => act(() => subscribers[index](cuts));

const scope = { projectId: 'p1', runId: 'run1', directionId: 'dir1', storyboardId: 'sb1', planId: 'plan1' };

afterEach(() => cleanup());

beforeEach(() => {
  subscribers.length = 0;
  subscribe.mockClear();
  unsubscribe.mockClear();
  vi.stubGlobal('fetch', vi.fn());
});

describe('useRc3CutOrchestrator', () => {
  it('lists the cuts of the plan', () => {
    const { result } = renderHook(() => useRc3CutOrchestrator(scope));
    emit([cut('c2', 'completed'), cut('c1', 'completed')]);
    expect(result.current.cuts.map((c) => c.id)).toEqual(['c2', 'c1']);
  });

  it('queues cuts that finished before the page opened and never reports them as new completions', () => {
    const onCutUpdate = vi.fn();
    const { result } = renderHook(() => useRc3CutOrchestrator({ ...scope, onCutUpdate }));

    emit([cut('done', 'completed', { videoUrl: 'https://cdn/a.mp4' }), cut('bad', 'failed')]);

    expect(onCutUpdate).not.toHaveBeenCalled();
    expect(result.current.pendingCompletedUpdates.map((c) => c.id).sort()).toEqual(['bad', 'done']);

    act(() => result.current.clearPendingUpdates());
    expect(result.current.pendingCompletedUpdates).toEqual([]);

    // Seeing the same finished cut again does not replay it.
    emit([cut('done', 'completed'), cut('bad', 'failed')]);
    expect(onCutUpdate).not.toHaveBeenCalled();
  });

  it('returning to an export that ran meanwhile shows it finished in the list (R8)', () => {
    const first = renderHook(() => useRc3CutOrchestrator(scope));
    first.unmount();
    expect(unsubscribe).toHaveBeenCalled();

    const onCutUpdate = vi.fn();
    const second = renderHook(() => useRc3CutOrchestrator({ ...scope, onCutUpdate }));
    emit([cut('c1', 'completed', { videoUrl: 'https://cdn/c1.mp4' })]);

    expect(second.result.current.cuts[0]).toMatchObject({ id: 'c1', status: 'completed' });
    expect(second.result.current.pendingCompletedUpdates.map((c) => c.id)).toEqual(['c1']);
    expect(onCutUpdate).not.toHaveBeenCalled();
  });

  it('re-tracks an export still running after a remount and reports its progress and its end once', () => {
    const onCutUpdate = vi.fn();
    const first = renderHook(() => useRc3CutOrchestrator({ ...scope, onCutUpdate }));
    first.unmount();

    const second = renderHook(() => useRc3CutOrchestrator({ ...scope, onCutUpdate }));
    emit([cut('c1', 'running', { progress: 0.2 })]);
    expect(onCutUpdate).not.toHaveBeenCalled();
    expect(second.result.current.running).toBe(true);
    expect(second.result.current.pendingCompletedUpdates).toEqual([]);

    emit([cut('c1', 'running', { progress: 0.6 })]);
    expect(onCutUpdate).toHaveBeenCalledTimes(1);
    expect(onCutUpdate.mock.calls[0][0]).toMatchObject({ id: 'c1', progress: 0.6 });

    emit([cut('c1', 'completed', { videoUrl: 'https://cdn/c1.mp4', progress: 1 })]);
    expect(onCutUpdate).toHaveBeenCalledTimes(2);
    expect(onCutUpdate.mock.calls[1][0]).toMatchObject({ id: 'c1', status: 'completed' });
    expect(second.result.current.running).toBe(false);

    emit([cut('c1', 'completed')]);
    expect(onCutUpdate).toHaveBeenCalledTimes(2);
  });

  it('adopts an export started elsewhere, and ignores a finished one it never saw', () => {
    const onCutUpdate = vi.fn();
    renderHook(() => useRc3CutOrchestrator({ ...scope, onCutUpdate }));
    emit([]);

    emit([cut('other-tab', 'pending')]);
    expect(onCutUpdate).toHaveBeenCalledTimes(1);

    emit([cut('missed', 'completed')]);
    expect(onCutUpdate).toHaveBeenCalledTimes(1);
  });

  it('running is true only while an export is pending or rendering', () => {
    const { result } = renderHook(() => useRc3CutOrchestrator(scope));
    emit([cut('a', 'completed')]);
    expect(result.current.running).toBe(false);
    emit([cut('a', 'completed'), cut('b', 'pending')]);
    expect(result.current.running).toBe(true);
    emit([cut('a', 'completed'), cut('b', 'cancelled')]);
    expect(result.current.running).toBe(false);
  });

  it.each([
    ['directionId', { directionId: 'dir2' }, ['p1', 'run1', 'dir2', 'sb1', 'plan1']],
    ['storyboardId', { storyboardId: 'sb2' }, ['p1', 'run1', 'dir1', 'sb2', 'plan1']],
    ['planId', { planId: 'plan2' }, ['p1', 'run1', 'dir1', 'sb1', 'plan2']],
    ['runId', { runId: 'run2' }, ['p1', 'run2', 'dir1', 'sb1', 'plan1']],
    ['projectId', { projectId: 'p2' }, ['p2', 'run1', 'dir1', 'sb1', 'plan1']],
  ])('resets tracking and resubscribes when %s changes', (_name, change, args) => {
    const onCutUpdate = vi.fn();
    const { result, rerender } = renderHook(
      (props: typeof scope) => useRc3CutOrchestrator({ ...props, onCutUpdate }),
      { initialProps: scope }
    );
    emit([cut('c1', 'running')]);

    rerender({ ...scope, ...change });
    expect(subscribe).toHaveBeenLastCalledWith(...args, expect.any(Function));
    expect(result.current.cuts).toEqual([]);

    // A fresh initial snapshot: queued, not forwarded, and the old export is no longer tracked.
    emit([cut('c2', 'completed')]);
    expect(onCutUpdate).not.toHaveBeenCalled();
    expect(result.current.pendingCompletedUpdates.map((c) => c.id)).toEqual(['c2']);
  });

  it('does not subscribe when disabled or without a full scope', () => {
    renderHook(() => useRc3CutOrchestrator({ ...scope, enabled: false }));
    renderHook(() => useRc3CutOrchestrator({ ...scope, projectId: null }));
    renderHook(() => useRc3CutOrchestrator({ ...scope, runId: null }));
    renderHook(() => useRc3CutOrchestrator({ ...scope, directionId: null }));
    renderHook(() => useRc3CutOrchestrator({ ...scope, storyboardId: null }));
    renderHook(() => useRc3CutOrchestrator({ ...scope, planId: null }));
    expect(subscribe).not.toHaveBeenCalled();
  });

  it('submitJob posts the scope and the clips to the proxy and tracks the new export', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ jobId: 'j9', status: 'pending', createdAt: 'now' }),
    });
    vi.stubGlobal('fetch', fetchMock);
    const onCutUpdate = vi.fn();
    const { result } = renderHook(() => useRc3CutOrchestrator({ ...scope, onCutUpdate }));
    emit([]);

    const input = {
      clips: [{ shotId: 'SH1', videoKey: 'k/SH1.mp4', trimIn: 0, trimOut: 4 }],
      captionsEnabled: true,
      exportOptions: { format: 'mp4', aspect: '16:9', resolution: 720 },
    };
    const response = await act(() => result.current.submitJob(input));

    expect(response).toMatchObject({ success: true, jobId: 'j9' });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-cut/orchestrator/submit');
    expect(JSON.parse(init.body)).toEqual({
      projectId: 'p1',
      runId: 'run1',
      directionId: 'dir1',
      storyboardId: 'sb1',
      planId: 'plan1',
      ...input,
    });

    emit([cut('j9', 'running')]);
    expect(onCutUpdate).toHaveBeenCalledTimes(1);
  });

  it('submitJob and cancelJob return the proxy error', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, json: async () => ({ error: 'not found' }) })
      .mockResolvedValueOnce({ ok: false, json: async () => ({ error: 'nope' }) });
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() => useRc3CutOrchestrator(scope));

    expect(await result.current.submitJob({ clips: [] })).toEqual({ success: false, error: 'not found' });
    expect(await result.current.cancelJob('j1')).toEqual({ success: false, error: 'nope' });
  });

  it('cancelJob posts the job id to the cancel proxy', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ jobId: 'j1' }) });
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() => useRc3CutOrchestrator(scope));

    expect(await result.current.cancelJob('j1')).toEqual({ success: true });
    expect(fetchMock.mock.calls[0][0]).toBe('/api/rc3-cut/orchestrator/cancel');
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ jobId: 'j1' });
  });
});
