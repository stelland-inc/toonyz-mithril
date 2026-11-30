// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { JobQueueDocument } from '../../services/firestore/jobQueue';

type Snapshot = (jobs: JobQueueDocument[]) => void;

const subscribers: Snapshot[] = [];
const unsubscribe = vi.fn();
const subscribe = vi.fn((_projectId: string, callback: Snapshot) => {
  subscribers.push(callback);
  return unsubscribe;
});

vi.mock('../../services/firestore/jobQueue', async () => {
  const actual = await vi.importActual<typeof import('../../services/firestore/jobQueue')>(
    '../../services/firestore/jobQueue'
  );
  return {
    ...actual,
    subscribeToProjectRc3ScriptJobs: (projectId: string, callback: Snapshot) =>
      subscribe(projectId, callback),
  };
});

import { useRc3ScriptOrchestrator } from './useRc3ScriptOrchestrator';

const job = (id: string, status: string, createdAt = '2026-10-29T10:00:00Z', extra = {}) =>
  ({
    id,
    status,
    progress: 0,
    created_at: createdAt,
    part_index: 1,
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

describe('useRc3ScriptOrchestrator', () => {
  it('queues a finished job from the initial snapshot instead of forwarding it', () => {
    const onJobUpdate = vi.fn();
    const { result } = renderHook(() =>
      useRc3ScriptOrchestrator({ projectId: 'p1', onJobUpdate })
    );

    emit([job('old', 'completed', '2026-10-28T10:00:00Z'), job('new', 'failed', '2026-10-29T10:00:00Z', { error_message: 'boom' })]);

    expect(onJobUpdate).not.toHaveBeenCalled();
    expect(result.current.pendingCompletedUpdates).toHaveLength(1);
    expect(result.current.pendingCompletedUpdates[0]).toMatchObject({
      jobId: 'new',
      status: 'failed',
      error: 'boom',
    });

    act(() => result.current.clearPendingUpdates());
    expect(result.current.pendingCompletedUpdates).toEqual([]);
  });

  it('re-tracks an in-flight job after a remount and forwards its later updates', () => {
    const onJobUpdate = vi.fn();
    const first = renderHook(() => useRc3ScriptOrchestrator({ projectId: 'p1', onJobUpdate }));
    first.unmount();
    expect(unsubscribe).toHaveBeenCalled();

    const second = renderHook(() => useRc3ScriptOrchestrator({ projectId: 'p1', onJobUpdate }));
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
    renderHook(() => useRc3ScriptOrchestrator({ projectId: 'p1', onJobUpdate }));
    emit([]);
    emit([job('stranger', 'generating')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
  });

  it('resets tracking when projectId changes', () => {
    const onJobUpdate = vi.fn();
    const { rerender } = renderHook(
      ({ projectId }) => useRc3ScriptOrchestrator({ projectId, onJobUpdate }),
      { initialProps: { projectId: 'p1' } }
    );
    emit([job('j1', 'generating')]);

    rerender({ projectId: 'p2' });
    expect(subscribe).toHaveBeenLastCalledWith('p2', expect.any(Function));
    // New project: its first snapshot is initial again, and p1's job is no longer tracked.
    emit([job('j2', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
    emit([job('j1', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
  });

  it('does not subscribe when disabled or without a project', () => {
    renderHook(() => useRc3ScriptOrchestrator({ projectId: 'p1', enabled: false }));
    renderHook(() => useRc3ScriptOrchestrator({ projectId: null }));
    expect(subscribe).not.toHaveBeenCalled();
  });

  it('submitJob posts to the RC3 proxy and tracks the new job', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ jobId: 'j9', status: 'pending', createdAt: 'now' }),
    });
    vi.stubGlobal('fetch', fetchMock);
    const onJobUpdate = vi.fn();
    const { result } = renderHook(() => useRc3ScriptOrchestrator({ projectId: 'p1', onJobUpdate }));
    emit([]);

    const response = await act(() =>
      result.current.submitJob({ text: '본문', partIndex: 2, brief: { a: 1 }, llmProvider: 'anthropic' })
    );

    expect(response).toMatchObject({ success: true, jobId: 'j9' });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-script/orchestrator/submit');
    expect(JSON.parse(init.body)).toEqual({
      projectId: 'p1',
      text: '본문',
      partIndex: 2,
      brief: { a: 1 },
      llmProvider: 'anthropic',
      sourceRevision: null, // audit RC3-03: the page passes the applied story's revision when it has one
      conversionJobId: null, // H-1: none given is sent as null, as before H-1 nothing was sent: the run is never bound
    });

    emit([job('j9', 'generating')]);
    expect(onJobUpdate).toHaveBeenCalledTimes(1);
  });

  it('submitJob sends the conversion the page names as conversionJobId (H-1)', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ jobId: 'j8', status: 'pending' }) });
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() => useRc3ScriptOrchestrator({ projectId: 'p1' }));
    emit([]);

    await act(() =>
      result.current.submitJob({ text: '본문', brief: {}, sourceRevision: 'rev-1', conversionJobId: 'conv-7' })
    );

    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toMatchObject({
      text: '본문',
      sourceRevision: 'rev-1',
      conversionJobId: 'conv-7',
    });
  });

  it('submitJob and cancelJob return the proxy error without tracking', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, json: async () => ({ error: 'Admin access required' }) })
      .mockResolvedValueOnce({ ok: false, json: async () => ({ error: 'nope' }) });
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() => useRc3ScriptOrchestrator({ projectId: 'p1' }));

    expect(await result.current.submitJob({ text: 't', brief: {} })).toEqual({
      success: false,
      error: 'Admin access required',
    });
    expect(await result.current.cancelJob('j1')).toEqual({ success: false, error: 'nope' });
  });

  it('submitJob passes on why the server refused (audit N3)', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        json: async () => ({ error: 'The new story is still being prepared.', code: 'source_preparing' }),
      })
    );
    const { result } = renderHook(() => useRc3ScriptOrchestrator({ projectId: 'p1' }));
    expect(await result.current.submitJob({ text: 't', brief: {} })).toEqual({
      success: false,
      error: 'The new story is still being prepared.',
      code: 'source_preparing',
    });
  });
});
