// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { JobQueueDocument } from '../../services/firestore/jobQueue';

type Snapshot = (jobs: JobQueueDocument[]) => void;

const subscribers: Snapshot[] = [];
const unsubscribe = vi.fn();
const subscribe = vi.fn(
  (_p: string, _r: string, _d: string, _s: string, callback: Snapshot) => {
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
    subscribeToRc3VideoRequestJobs: (p: string, r: string, d: string, s: string, callback: Snapshot) =>
      subscribe(p, r, d, s, callback),
  };
});

import { useRc3VideoRequestOrchestrator } from './useRc3VideoRequestOrchestrator';

const job = (id: string, status: string, createdAt = '2026-10-29T10:00:00Z', extra = {}) =>
  ({
    id,
    status,
    progress: 0,
    created_at: createdAt,
    rc3_run_id: 'run1',
    rc3_direction_id: 'dir1',
    rc3_storyboard_id: 'sb1',
    ...extra,
  }) as unknown as JobQueueDocument;

const emit = (jobs: JobQueueDocument[], index = subscribers.length - 1) =>
  act(() => subscribers[index](jobs));

const scope = { projectId: 'p1', runId: 'run1', directionId: 'dir1', storyboardId: 'sb1' };

afterEach(() => cleanup());

beforeEach(() => {
  subscribers.length = 0;
  subscribe.mockClear();
  unsubscribe.mockClear();
  vi.stubGlobal('fetch', vi.fn());
});

describe('useRc3VideoRequestOrchestrator', () => {
  it('queues only the latest finished job from the initial snapshot', () => {
    const onJobUpdate = vi.fn();
    const { result } = renderHook(() => useRc3VideoRequestOrchestrator({ ...scope, onJobUpdate }));

    emit([
      job('old', 'completed', '2026-10-28T10:00:00Z'),
      job('new', 'failed', '2026-10-29T10:00:00Z', { error_message: 'boom' }),
    ]);

    expect(onJobUpdate).not.toHaveBeenCalled();
    expect(result.current.pendingCompletedUpdates).toHaveLength(1);
    expect(result.current.pendingCompletedUpdates[0]).toMatchObject({
      jobId: 'new',
      storyboardId: 'sb1',
      status: 'failed',
      error: 'boom',
    });

    act(() => result.current.clearPendingUpdates());
    expect(result.current.pendingCompletedUpdates).toEqual([]);
  });

  it('re-tracks an in-flight job after a remount and forwards its later updates once', () => {
    const onJobUpdate = vi.fn();
    const first = renderHook(() => useRc3VideoRequestOrchestrator({ ...scope, onJobUpdate }));
    first.unmount();
    expect(unsubscribe).toHaveBeenCalled();

    renderHook(() => useRc3VideoRequestOrchestrator({ ...scope, onJobUpdate }));
    emit([job('j1', 'generating')]);
    expect(onJobUpdate).not.toHaveBeenCalled();

    emit([job('j1', 'completed')]);
    expect(onJobUpdate).toHaveBeenCalledTimes(1);
    expect(onJobUpdate.mock.calls[0][0]).toMatchObject({ jobId: 'j1', status: 'completed' });

    emit([job('j1', 'completed')]);
    expect(onJobUpdate).toHaveBeenCalledTimes(1);
  });

  it('ignores jobs it is not tracking', () => {
    const onJobUpdate = vi.fn();
    renderHook(() => useRc3VideoRequestOrchestrator({ ...scope, onJobUpdate }));
    emit([]);
    emit([job('stranger', 'generating')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
  });

  it.each([
    ['directionId', { directionId: 'dir2' }, ['p1', 'run1', 'dir2', 'sb1']],
    ['storyboardId', { storyboardId: 'sb2' }, ['p1', 'run1', 'dir1', 'sb2']],
    ['runId', { runId: 'run2' }, ['p1', 'run2', 'dir1', 'sb1']],
    ['projectId', { projectId: 'p2' }, ['p2', 'run1', 'dir1', 'sb1']],
  ])('resets tracking and resubscribes when %s changes', (_name, change, args) => {
    const onJobUpdate = vi.fn();
    const { rerender } = renderHook(
      (props: typeof scope) => useRc3VideoRequestOrchestrator({ ...props, onJobUpdate }),
      { initialProps: scope }
    );
    emit([job('j1', 'generating')]);

    rerender({ ...scope, ...change });
    expect(subscribe).toHaveBeenLastCalledWith(...args, expect.any(Function));
    emit([job('j2', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
    emit([job('j1', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
  });

  it('does not subscribe when disabled or without a full scope', () => {
    renderHook(() => useRc3VideoRequestOrchestrator({ ...scope, enabled: false }));
    renderHook(() => useRc3VideoRequestOrchestrator({ ...scope, projectId: null }));
    renderHook(() => useRc3VideoRequestOrchestrator({ ...scope, runId: null }));
    renderHook(() => useRc3VideoRequestOrchestrator({ ...scope, directionId: null }));
    renderHook(() => useRc3VideoRequestOrchestrator({ ...scope, storyboardId: null }));
    expect(subscribe).not.toHaveBeenCalled();
  });

  it('submitJob posts the scope and the cap to the proxy and tracks the new job', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ jobId: 'j9', status: 'pending', createdAt: 'now' }),
    });
    vi.stubGlobal('fetch', fetchMock);
    const onJobUpdate = vi.fn();
    const { result } = renderHook(() => useRc3VideoRequestOrchestrator({ ...scope, onJobUpdate }));
    emit([]);

    const response = await act(() => result.current.submitJob(12.5));

    expect(response).toMatchObject({ success: true, jobId: 'j9' });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-video-request/orchestrator/submit');
    expect(JSON.parse(init.body)).toEqual({
      projectId: 'p1',
      runId: 'run1',
      directionId: 'dir1',
      storyboardId: 'sb1',
      budgetUsd: 12.5,
    });

    emit([job('j9', 'generating')]);
    expect(onJobUpdate).toHaveBeenCalledTimes(1);
  });

  it('submitJob and cancelJob return the proxy error without tracking', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, json: async () => ({ error: 'must be approved' }) })
      .mockResolvedValueOnce({ ok: false, json: async () => ({ error: 'nope' }) });
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() => useRc3VideoRequestOrchestrator(scope));

    expect(await result.current.submitJob(5)).toEqual({ success: false, error: 'must be approved' });
    expect(await result.current.cancelJob('j1')).toEqual({ success: false, error: 'nope' });
  });
});
