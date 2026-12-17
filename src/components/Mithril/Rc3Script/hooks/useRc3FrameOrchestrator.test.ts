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
    subscribeToRc3FrameJobs: (p: string, r: string, d: string, s: string, callback: Snapshot) =>
      subscribe(p, r, d, s, callback),
  };
});

import { useRc3FrameOrchestrator } from './useRc3FrameOrchestrator';

const job = (id: string, shotId: string, status: string, createdAt = '2026-10-29T10:00:00Z', extra = {}) =>
  ({
    id,
    status,
    progress: 0,
    created_at: createdAt,
    rc3_run_id: 'run1',
    rc3_direction_id: 'dir1',
    rc3_storyboard_id: 'sb1',
    rc3_shot_id: shotId,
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

describe('useRc3FrameOrchestrator', () => {
  it('queues the latest finished job of each shot from the initial snapshot', () => {
    const onJobUpdate = vi.fn();
    const { result } = renderHook(() => useRc3FrameOrchestrator({ ...scope, onJobUpdate }));

    emit([
      job('a-old', 'SH1', 'completed', '2026-10-28T10:00:00Z'),
      job('a-new', 'SH1', 'failed', '2026-10-29T10:00:00Z', { error_message: 'boom' }),
      job('b', 'SH2', 'completed'),
    ]);

    expect(onJobUpdate).not.toHaveBeenCalled();
    const queued = result.current.pendingCompletedUpdates;
    expect(queued.map((u) => u.jobId).sort()).toEqual(['a-new', 'b']);
    expect(queued.find((u) => u.jobId === 'a-new')).toMatchObject({ shotId: 'SH1', status: 'failed', error: 'boom' });

    act(() => result.current.clearPendingUpdates());
    expect(result.current.pendingCompletedUpdates).toEqual([]);
  });

  it('re-tracks in-flight jobs after a remount and forwards their later updates once', () => {
    const onJobUpdate = vi.fn();
    const first = renderHook(() => useRc3FrameOrchestrator({ ...scope, onJobUpdate }));
    first.unmount();
    expect(unsubscribe).toHaveBeenCalled();

    const second = renderHook(() => useRc3FrameOrchestrator({ ...scope, onJobUpdate }));
    emit([job('j1', 'SH1', 'generating'), job('j2', 'SH2', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
    expect(second.result.current.pendingCompletedUpdates.map((u) => u.jobId)).toEqual(['j2']);

    emit([job('j1', 'SH1', 'completed'), job('j2', 'SH2', 'completed')]);
    expect(onJobUpdate).toHaveBeenCalledTimes(1);
    expect(onJobUpdate.mock.calls[0][0]).toMatchObject({ jobId: 'j1', shotId: 'SH1', status: 'completed' });

    emit([job('j1', 'SH1', 'completed')]);
    expect(onJobUpdate).toHaveBeenCalledTimes(1);
  });

  it('ignores jobs it is not tracking', () => {
    const onJobUpdate = vi.fn();
    renderHook(() => useRc3FrameOrchestrator({ ...scope, onJobUpdate }));
    emit([]);
    emit([job('stranger', 'SH1', 'generating')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
  });

  it('resets tracking when directionId changes and subscribes to the new direction', () => {
    const onJobUpdate = vi.fn();
    const { rerender } = renderHook(
      ({ directionId }) => useRc3FrameOrchestrator({ ...scope, directionId, onJobUpdate }),
      { initialProps: { directionId: 'dir1' } }
    );
    emit([job('j1', 'SH1', 'generating')]);

    rerender({ directionId: 'dir2' });
    expect(subscribe).toHaveBeenLastCalledWith('p1', 'run1', 'dir2', 'sb1', expect.any(Function));
    emit([job('j2', 'SH1', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
    emit([job('j1', 'SH1', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
  });

  it('resets tracking when storyboardId changes', () => {
    const onJobUpdate = vi.fn();
    const { rerender } = renderHook(
      ({ storyboardId }) => useRc3FrameOrchestrator({ ...scope, storyboardId, onJobUpdate }),
      { initialProps: { storyboardId: 'sb1' } }
    );
    emit([job('j1', 'SH1', 'generating')]);

    rerender({ storyboardId: 'sb2' });
    expect(subscribe).toHaveBeenLastCalledWith('p1', 'run1', 'dir1', 'sb2', expect.any(Function));
    emit([job('j1', 'SH1', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
  });

  it('resets tracking when runId or projectId changes', () => {
    const onJobUpdate = vi.fn();
    const { rerender } = renderHook(
      (props: { projectId: string; runId: string }) =>
        useRc3FrameOrchestrator({ ...scope, ...props, onJobUpdate }),
      { initialProps: { projectId: 'p1', runId: 'run1' } }
    );
    emit([job('j1', 'SH1', 'generating')]);

    rerender({ projectId: 'p1', runId: 'run2' });
    expect(subscribe).toHaveBeenLastCalledWith('p1', 'run2', 'dir1', 'sb1', expect.any(Function));
    emit([]);
    emit([job('j1', 'SH1', 'completed')]);

    rerender({ projectId: 'p2', runId: 'run2' });
    expect(subscribe).toHaveBeenLastCalledWith('p2', 'run2', 'dir1', 'sb1', expect.any(Function));
    emit([job('j1', 'SH1', 'completed')]);
    expect(onJobUpdate).not.toHaveBeenCalled();
  });

  it('does not subscribe when disabled or without a full scope', () => {
    renderHook(() => useRc3FrameOrchestrator({ ...scope, enabled: false }));
    renderHook(() => useRc3FrameOrchestrator({ ...scope, projectId: null }));
    renderHook(() => useRc3FrameOrchestrator({ ...scope, runId: null }));
    renderHook(() => useRc3FrameOrchestrator({ ...scope, directionId: null }));
    renderHook(() => useRc3FrameOrchestrator({ ...scope, storyboardId: null }));
    expect(subscribe).not.toHaveBeenCalled();
  });

  it('submitJob posts the scope and shot to the proxy and tracks the new job', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ jobId: 'j9', status: 'pending', createdAt: 'now' }),
    });
    vi.stubGlobal('fetch', fetchMock);
    const onJobUpdate = vi.fn();
    const { result } = renderHook(() => useRc3FrameOrchestrator({ ...scope, onJobUpdate }));
    emit([]);

    const response = await act(() => result.current.submitJob('SH3'));

    expect(response).toMatchObject({ success: true, jobId: 'j9' });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-frame/orchestrator/submit');
    expect(JSON.parse(init.body)).toEqual({
      projectId: 'p1',
      runId: 'run1',
      directionId: 'dir1',
      storyboardId: 'sb1',
      shotId: 'SH3',
    });

    emit([job('j9', 'SH3', 'generating')]);
    expect(onJobUpdate).toHaveBeenCalledTimes(1);
  });

  it('submitJob and cancelJob return the proxy error without tracking', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, json: async () => ({ error: 'already being drawn' }) })
      .mockResolvedValueOnce({ ok: false, json: async () => ({ error: 'nope' }) });
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() => useRc3FrameOrchestrator(scope));

    expect(await result.current.submitJob('SH1')).toEqual({ success: false, error: 'already being drawn' });
    expect(await result.current.cancelJob('j1')).toEqual({ success: false, error: 'nope' });
  });
});

describe('useRc3FrameOrchestrator.acceptFacts (Slice 5)', () => {
  it('posts the ids, the picture and the reason, and returns null or the error to show', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce({ ok: true, json: async () => ({ ownerAccepted: {} }) })
      .mockResolvedValueOnce({ ok: false, json: async () => ({ error: 'Say why this picture is accepted as it is' }) })
      .mockRejectedValueOnce(new Error('offline'));
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() => useRc3FrameOrchestrator(scope));
    expect(await result.current.acceptFacts('SH1', 'k1', 'fine')).toBeNull();
    expect(fetchMock.mock.calls[0][0]).toBe('/api/rc3-frame/orchestrator/accept-facts');
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ ...scope, shotId: 'SH1', imageKey: 'k1', reason: 'fine' });
    expect(await result.current.acceptFacts('SH1', 'k1', 'fine')).toBe('Say why this picture is accepted as it is');
    expect(await result.current.acceptFacts('SH1', 'k1', 'fine')).toBe('offline');
  });
});
