// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { JobQueueDocument } from '../../services/firestore/jobQueue';

type Snapshot = (jobs: JobQueueDocument[]) => void;

const subscribers: Snapshot[] = [];
const unsubscribe = vi.fn();
const subscribe = vi.fn(
  (_p: string, _r: string, _d: string, _s: string, _pl: string, callback: Snapshot) => {
    subscribers.push(callback);
    return unsubscribe;
  }
);

vi.mock('../../services/firestore/jobQueue', async () => {
  const actual = await vi.importActual<typeof import('../../services/firestore/jobQueue')>(
    '../../services/firestore/jobQueue'
  );
  return {
    ...actual,
    subscribeToRc3ClipJobs: (
      p: string,
      r: string,
      d: string,
      s: string,
      pl: string,
      callback: Snapshot
    ) => subscribe(p, r, d, s, pl, callback),
  };
});

import { useRc3ClipOrchestrator } from './useRc3ClipOrchestrator';

const job = (id: string, shotId: string, status: string, createdAt = '2026-10-29T10:00:00Z', extra = {}) =>
  ({
    id,
    status,
    progress: 0,
    created_at: createdAt,
    rc3_run_id: 'run1',
    rc3_direction_id: 'dir1',
    rc3_storyboard_id: 'sb1',
    rc3_plan_id: 'plan1',
    rc3_shot_id: shotId,
    ...extra,
  }) as unknown as JobQueueDocument;

const emit = (jobs: JobQueueDocument[], index = subscribers.length - 1) =>
  act(() => subscribers[index](jobs));

const scope = { projectId: 'p1', runId: 'run1', directionId: 'dir1', storyboardId: 'sb1', planId: 'plan1' };

afterEach(() => cleanup());

beforeEach(() => {
  subscribers.length = 0;
  subscribe.mockClear();
  unsubscribe.mockClear();
  vi.stubGlobal('fetch', vi.fn());
});

describe('useRc3ClipOrchestrator', () => {
  it('queues the latest finished job of each shot from the initial snapshot', () => {
    const onJobUpdate = vi.fn();
    const { result } = renderHook(() => useRc3ClipOrchestrator({ ...scope, onJobUpdate }));

    emit([
      job('a-old', 'SH1', 'completed', '2026-10-28T10:00:00Z'),
      job('a-new', 'SH1', 'failed', '2026-10-29T10:00:00Z', { error_message: 'boom' }),
      job('b', 'SH2', 'completed'),
    ]);

    expect(onJobUpdate).not.toHaveBeenCalled();
    const queued = result.current.pendingCompletedUpdates;
    expect(queued.map((u) => u.jobId).sort()).toEqual(['a-new', 'b']);
    expect(queued.find((u) => u.jobId === 'a-new')).toMatchObject({
      planId: 'plan1',
      shotId: 'SH1',
      status: 'failed',
      error: 'boom',
    });

    act(() => result.current.clearPendingUpdates());
    expect(result.current.pendingCompletedUpdates).toEqual([]);
  });

  it('re-tracks in-flight jobs after a remount and forwards their later updates once', () => {
    const onJobUpdate = vi.fn();
    const first = renderHook(() => useRc3ClipOrchestrator({ ...scope, onJobUpdate }));
    first.unmount();
    expect(unsubscribe).toHaveBeenCalled();

    const second = renderHook(() => useRc3ClipOrchestrator({ ...scope, onJobUpdate }));
    emit([job('j1', 'SH1', 'generating'), job('j2', 'SH2', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
    expect(second.result.current.pendingCompletedUpdates.map((u) => u.jobId)).toEqual(['j2']);

    emit([job('j1', 'SH1', 'completed'), job('j2', 'SH2', 'completed')]);
    expect(onJobUpdate).toHaveBeenCalledTimes(1);
    expect(onJobUpdate.mock.calls[0][0]).toMatchObject({ jobId: 'j1', shotId: 'SH1', status: 'completed' });

    emit([job('j1', 'SH1', 'completed')]);
    expect(onJobUpdate).toHaveBeenCalledTimes(1);
  });

  it('adopts a chained job the backend created, once, and ignores a finished job it never saw', () => {
    const onJobUpdate = vi.fn();
    renderHook(() => useRc3ClipOrchestrator({ ...scope, onJobUpdate }));
    emit([]);

    // The chain starts shot 2 on its own: not submitted by this tab.
    emit([job('chained', 'SH2', 'generating')]);
    expect(onJobUpdate).toHaveBeenCalledTimes(1);
    emit([job('chained', 'SH2', 'completed')]);
    expect(onJobUpdate).toHaveBeenCalledTimes(2);
    emit([job('chained', 'SH2', 'completed')]);
    expect(onJobUpdate).toHaveBeenCalledTimes(2);

    // A job that shows up already finished was missed; its clip doc carries the result.
    emit([job('missed', 'SH3', 'completed')]);
    expect(onJobUpdate).toHaveBeenCalledTimes(2);
  });

  it.each([
    ['directionId', { directionId: 'dir2' }, ['p1', 'run1', 'dir2', 'sb1', 'plan1']],
    ['storyboardId', { storyboardId: 'sb2' }, ['p1', 'run1', 'dir1', 'sb2', 'plan1']],
    ['planId', { planId: 'plan2' }, ['p1', 'run1', 'dir1', 'sb1', 'plan2']],
    ['runId', { runId: 'run2' }, ['p1', 'run2', 'dir1', 'sb1', 'plan1']],
    ['projectId', { projectId: 'p2' }, ['p2', 'run1', 'dir1', 'sb1', 'plan1']],
  ])('resets tracking and resubscribes when %s changes', (_name, change, args) => {
    const onJobUpdate = vi.fn();
    const { rerender } = renderHook(
      (props: typeof scope) => useRc3ClipOrchestrator({ ...props, onJobUpdate }),
      { initialProps: scope }
    );
    emit([job('j1', 'SH1', 'generating')]);

    rerender({ ...scope, ...change });
    expect(subscribe).toHaveBeenLastCalledWith(...args, expect.any(Function));

    // A fresh initial snapshot: queued, not forwarded, and the old job is no longer tracked.
    emit([job('j2', 'SH1', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
    emit([job('j2', 'SH1', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
  });

  it('does not subscribe when disabled or without a full scope', () => {
    renderHook(() => useRc3ClipOrchestrator({ ...scope, enabled: false }));
    renderHook(() => useRc3ClipOrchestrator({ ...scope, projectId: null }));
    renderHook(() => useRc3ClipOrchestrator({ ...scope, runId: null }));
    renderHook(() => useRc3ClipOrchestrator({ ...scope, directionId: null }));
    renderHook(() => useRc3ClipOrchestrator({ ...scope, storyboardId: null }));
    renderHook(() => useRc3ClipOrchestrator({ ...scope, planId: null }));
    expect(subscribe).not.toHaveBeenCalled();
  });

  it('submitJob posts the scope, shot and chain flag to the proxy and tracks the new job', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ jobId: 'j9', status: 'pending', createdAt: 'now' }),
    });
    vi.stubGlobal('fetch', fetchMock);
    const onJobUpdate = vi.fn();
    const { result } = renderHook(() => useRc3ClipOrchestrator({ ...scope, onJobUpdate }));
    emit([]);

    const generate = await act(() => result.current.submitJob('SH1', true));
    expect(generate).toMatchObject({ success: true, jobId: 'j9' });
    await act(() => result.current.submitJob('SH3'));

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-clip/orchestrator/submit');
    expect(JSON.parse(init.body)).toEqual({
      projectId: 'p1',
      runId: 'run1',
      directionId: 'dir1',
      storyboardId: 'sb1',
      planId: 'plan1',
      shotId: 'SH1',
      chain: true,
    });
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toMatchObject({ shotId: 'SH3', chain: false });
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).not.toHaveProperty('revoice');

    // Audio V5: a re-voice of one finished clip.
    await act(() => result.current.submitJob('SH3', false, { reason: 'new voice' }));
    expect(JSON.parse(fetchMock.mock.calls[2][1].body)).toMatchObject({
      shotId: 'SH3', chain: false, revoice: true, revoiceReason: 'new voice',
    });

    emit([job('j9', 'SH1', 'generating')]);
    expect(onJobUpdate).toHaveBeenCalledTimes(1);
  });

  it('submitJob and cancelJob return the proxy error without tracking', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, json: async () => ({ error: 'already being generated' }) })
      .mockResolvedValueOnce({ ok: false, json: async () => ({ error: 'nope' }) });
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() => useRc3ClipOrchestrator(scope));

    expect(await result.current.submitJob('SH1')).toEqual({
      success: false,
      error: 'already being generated',
    });
    expect(await result.current.cancelJob('j1')).toEqual({ success: false, error: 'nope' });
  });

  it('cancelJob posts the job id to the cancel proxy', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ jobId: 'j1' }) });
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() => useRc3ClipOrchestrator(scope));

    expect(await result.current.cancelJob('j1')).toEqual({ success: true });
    expect(fetchMock.mock.calls[0][0]).toBe('/api/rc3-clip/orchestrator/cancel');
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ jobId: 'j1' });
  });
});
