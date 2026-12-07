// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { JobQueueDocument } from '../../services/firestore/jobQueue';

type Snapshot = (jobs: JobQueueDocument[]) => void;

const subscribers: Snapshot[] = [];
const unsubscribe = vi.fn();
const subscribe = vi.fn((_projectId: string, _runId: string, callback: Snapshot) => {
  subscribers.push(callback);
  return unsubscribe;
});

vi.mock('../../services/firestore/jobQueue', async () => {
  const actual = await vi.importActual<typeof import('../../services/firestore/jobQueue')>(
    '../../services/firestore/jobQueue'
  );
  return {
    ...actual,
    subscribeToRc3DirectionJobs: (projectId: string, runId: string, callback: Snapshot) =>
      subscribe(projectId, runId, callback),
  };
});

import { useRc3DirectionOrchestrator } from './useRc3DirectionOrchestrator';

const job = (id: string, status: string, createdAt = '2026-10-29T10:00:00Z', extra = {}) =>
  ({
    id,
    status,
    progress: 0,
    created_at: createdAt,
    rc3_run_id: 'run1',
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

describe('useRc3DirectionOrchestrator', () => {
  it('queues a finished job from the initial snapshot instead of forwarding it', () => {
    const onJobUpdate = vi.fn();
    const { result } = renderHook(() =>
      useRc3DirectionOrchestrator({ projectId: 'p1', runId: 'run1', onJobUpdate })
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
      useRc3DirectionOrchestrator({ projectId: 'p1', runId: 'run1', onJobUpdate })
    );
    first.unmount();
    expect(unsubscribe).toHaveBeenCalled();

    const second = renderHook(() =>
      useRc3DirectionOrchestrator({ projectId: 'p1', runId: 'run1', onJobUpdate })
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
    renderHook(() => useRc3DirectionOrchestrator({ projectId: 'p1', runId: 'run1', onJobUpdate }));
    emit([]);
    emit([job('stranger', 'generating')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
  });

  it('resets tracking when runId changes and subscribes to the new run', () => {
    const onJobUpdate = vi.fn();
    const { rerender } = renderHook(
      ({ runId }) => useRc3DirectionOrchestrator({ projectId: 'p1', runId, onJobUpdate }),
      { initialProps: { runId: 'run1' } }
    );
    emit([job('j1', 'generating')]);

    rerender({ runId: 'run2' });
    expect(subscribe).toHaveBeenLastCalledWith('p1', 'run2', expect.any(Function));
    // New run: its first snapshot is initial again, and run1's job is no longer tracked.
    emit([job('j2', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
    emit([job('j1', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
  });

  it('resets tracking when projectId changes', () => {
    const onJobUpdate = vi.fn();
    const { rerender } = renderHook(
      ({ projectId }) => useRc3DirectionOrchestrator({ projectId, runId: 'run1', onJobUpdate }),
      { initialProps: { projectId: 'p1' } }
    );
    emit([job('j1', 'generating')]);

    rerender({ projectId: 'p2' });
    expect(subscribe).toHaveBeenLastCalledWith('p2', 'run1', expect.any(Function));
    emit([job('j1', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
  });

  it('does not subscribe when disabled or without a project or run', () => {
    renderHook(() => useRc3DirectionOrchestrator({ projectId: 'p1', runId: 'run1', enabled: false }));
    renderHook(() => useRc3DirectionOrchestrator({ projectId: null, runId: 'run1' }));
    renderHook(() => useRc3DirectionOrchestrator({ projectId: 'p1', runId: null }));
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
      useRc3DirectionOrchestrator({ projectId: 'p1', runId: 'run1', onJobUpdate })
    );
    emit([]);

    const response = await act(() => result.current.submitJob());

    expect(response).toMatchObject({ success: true, jobId: 'j9' });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-direction/orchestrator/submit');
    expect(JSON.parse(init.body)).toEqual({ projectId: 'p1', runId: 'run1' });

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
      useRc3DirectionOrchestrator({ projectId: 'p1', runId: 'run1' })
    );

    expect(await result.current.submitJob()).toEqual({ success: false, error: 'not approved' });
    expect(await result.current.cancelJob('j1')).toEqual({ success: false, error: 'nope' });
  });

  it('E-04b: submitJob sends a start-anyway reason only when given, and passes the check answer back', async () => {
    const step3 = { status: 'STOP', required: [{ ids: ['C_MIRA'], role: 'supporting' }], optional: [], failed: false };
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, json: async () => ({ error: 'stop', code: 'step3_not_ready', step3 }) })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ jobId: 'j2', status: 'pending', createdAt: 'now', step3Gate: { status: 'WARN' } }),
      });
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() => useRc3DirectionOrchestrator({ projectId: 'p1', runId: 'run1' }));

    expect(await result.current.submitJob()).toEqual({ success: false, error: 'stop', code: 'step3_not_ready', step3 });
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ projectId: 'p1', runId: 'run1' });
    const started = await act(() => result.current.submitJob({ reason: 'a long enough reason', ids: ['C_MIRA'] }));
    expect(started).toMatchObject({ success: true, jobId: 'j2', step3: { status: 'WARN' } });
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({
      projectId: 'p1', runId: 'run1', step3Override: { reason: 'a long enough reason', ids: ['C_MIRA'] },
    });
  });
});
