// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { JobQueueDocument } from '../../services/firestore/jobQueue';

type Snapshot = (jobs: JobQueueDocument[]) => void;

const subscribers: Snapshot[] = [];
const unsubscribe = vi.fn();
const subscribe = vi.fn((_projectId: string, _runId: string, _directionId: string, callback: Snapshot) => {
  subscribers.push(callback);
  return unsubscribe;
});

vi.mock('../../services/firestore/jobQueue', async () => {
  const actual = await vi.importActual<typeof import('../../services/firestore/jobQueue')>(
    '../../services/firestore/jobQueue'
  );
  return {
    ...actual,
    subscribeToRc3StoryboardJobs: (projectId: string, runId: string, directionId: string, callback: Snapshot) =>
      subscribe(projectId, runId, directionId, callback),
  };
});

import { useRc3StoryboardOrchestrator } from './useRc3StoryboardOrchestrator';

const job = (id: string, status: string, createdAt = '2026-10-29T10:00:00Z', extra = {}) =>
  ({
    id,
    status,
    progress: 0,
    created_at: createdAt,
    rc3_run_id: 'run1',
    rc3_direction_id: 'dir1',
    ...extra,
  }) as unknown as JobQueueDocument;

const emit = (jobs: JobQueueDocument[], index = subscribers.length - 1) =>
  act(() => subscribers[index](jobs));

afterEach(() => cleanup());

beforeEach(() => {
  subscribers.length = 0;
  subscribe.mockClear();
  unsubscribe.mockClear();
  vi.stubGlobal('fetch', vi.fn());
});

describe('useRc3StoryboardOrchestrator', () => {
  it('queues a finished job from the initial snapshot instead of forwarding it', () => {
    const onJobUpdate = vi.fn();
    const { result } = renderHook(() =>
      useRc3StoryboardOrchestrator({ projectId: 'p1', runId: 'run1', directionId: 'dir1', onJobUpdate })
    );

    emit([
      job('old', 'completed', '2026-10-28T10:00:00Z'),
      job('new', 'failed', '2026-10-29T10:00:00Z', { error_message: 'boom' }),
    ]);

    expect(onJobUpdate).not.toHaveBeenCalled();
    expect(result.current.pendingCompletedUpdates).toHaveLength(1);
    expect(result.current.pendingCompletedUpdates[0]).toMatchObject({
      jobId: 'new',
      runId: 'run1',
      status: 'failed',
      error: 'boom',
    });

    act(() => result.current.clearPendingUpdates());
    expect(result.current.pendingCompletedUpdates).toEqual([]);
  });

  it('re-tracks an in-flight job after a remount and forwards its later updates', () => {
    const onJobUpdate = vi.fn();
    const first = renderHook(() =>
      useRc3StoryboardOrchestrator({ projectId: 'p1', runId: 'run1', directionId: 'dir1', onJobUpdate })
    );
    first.unmount();
    expect(unsubscribe).toHaveBeenCalled();

    const second = renderHook(() =>
      useRc3StoryboardOrchestrator({ projectId: 'p1', runId: 'run1', directionId: 'dir1', onJobUpdate })
    );
    emit([job('j1', 'generating')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
    expect(second.result.current.pendingCompletedUpdates).toEqual([]);

    emit([job('j1', 'completed')]);
    expect(onJobUpdate).toHaveBeenCalledTimes(1);
    expect(onJobUpdate.mock.calls[0][0]).toMatchObject({ jobId: 'j1', status: 'completed' });

    // Terminal means untracked: a repeat snapshot of the finished job is not forwarded again.
    emit([job('j1', 'completed')]);
    expect(onJobUpdate).toHaveBeenCalledTimes(1);
  });

  it('ignores jobs it is not tracking', () => {
    const onJobUpdate = vi.fn();
    renderHook(() => useRc3StoryboardOrchestrator({ projectId: 'p1', runId: 'run1', directionId: 'dir1', onJobUpdate }));
    emit([]);
    emit([job('stranger', 'generating')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
  });

  it('resets tracking when runId changes and subscribes to the new run', () => {
    const onJobUpdate = vi.fn();
    const { rerender } = renderHook(
      ({ runId }) => useRc3StoryboardOrchestrator({ projectId: 'p1', runId, directionId: 'dir1', onJobUpdate }),
      { initialProps: { runId: 'run1' } }
    );
    emit([job('j1', 'generating')]);

    rerender({ runId: 'run2' });
    expect(subscribe).toHaveBeenLastCalledWith('p1', 'run2', 'dir1', expect.any(Function));
    // New run: its first snapshot is initial again, and run1's job is no longer tracked.
    emit([job('j2', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
    emit([job('j1', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
  });

  it('resets tracking when projectId changes', () => {
    const onJobUpdate = vi.fn();
    const { rerender } = renderHook(
      ({ projectId }) => useRc3StoryboardOrchestrator({ projectId, runId: 'run1', directionId: 'dir1', onJobUpdate }),
      { initialProps: { projectId: 'p1' } }
    );
    emit([job('j1', 'generating')]);

    rerender({ projectId: 'p2' });
    expect(subscribe).toHaveBeenLastCalledWith('p2', 'run1', 'dir1', expect.any(Function));
    emit([job('j1', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
  });

  it('resets tracking when directionId changes and subscribes to the new direction', () => {
    const onJobUpdate = vi.fn();
    const { rerender } = renderHook(
      ({ directionId }) =>
        useRc3StoryboardOrchestrator({ projectId: 'p1', runId: 'run1', directionId, onJobUpdate }),
      { initialProps: { directionId: 'dir1' } }
    );
    emit([job('j1', 'generating')]);

    rerender({ directionId: 'dir2' });
    expect(subscribe).toHaveBeenLastCalledWith('p1', 'run1', 'dir2', expect.any(Function));
    emit([job('j2', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
    emit([job('j1', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
  });

  it('does not subscribe when disabled or without a project, run or direction', () => {
    renderHook(() => useRc3StoryboardOrchestrator({ projectId: 'p1', runId: 'run1', directionId: 'dir1', enabled: false }));
    renderHook(() => useRc3StoryboardOrchestrator({ projectId: null, runId: 'run1', directionId: 'dir1' }));
    renderHook(() => useRc3StoryboardOrchestrator({ projectId: 'p1', runId: 'run1', directionId: null }));
    expect(subscribe).not.toHaveBeenCalled();
  });

  it('submitJob posts project and run to the proxy and tracks the new job', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ jobId: 'j9', status: 'pending', createdAt: 'now' }),
    });
    vi.stubGlobal('fetch', fetchMock);
    const onJobUpdate = vi.fn();
    const { result } = renderHook(() =>
      useRc3StoryboardOrchestrator({ projectId: 'p1', runId: 'run1', directionId: 'dir1', onJobUpdate })
    );
    emit([]);

    const response = await act(() => result.current.submitJob());

    expect(response).toMatchObject({ success: true, jobId: 'j9' });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-storyboard/orchestrator/submit');
    expect(JSON.parse(init.body)).toEqual({ projectId: 'p1', runId: 'run1', directionId: 'dir1' });

    emit([job('j9', 'generating')]);
    expect(onJobUpdate).toHaveBeenCalledTimes(1);
  });

  it('submitJob and cancelJob return the proxy error without tracking', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, json: async () => ({ error: 'not approved' }) })
      .mockResolvedValueOnce({ ok: false, json: async () => ({ error: 'nope' }) });
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() =>
      useRc3StoryboardOrchestrator({ projectId: 'p1', runId: 'run1', directionId: 'dir1' })
    );

    expect(await result.current.submitJob()).toEqual({ success: false, error: 'not approved' });
    expect(await result.current.cancelJob('j1')).toEqual({ success: false, error: 'nope' });
  });
});
