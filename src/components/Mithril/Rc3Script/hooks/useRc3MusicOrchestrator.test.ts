// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { Rc3MusicTrack } from '../../services/firestore/types';

type Snapshot = (tracks: Rc3MusicTrack[]) => void;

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
    subscribeToRc3MusicTracks: (p: string, r: string, d: string, s: string, pl: string, callback: Snapshot) =>
      subscribe(p, r, d, s, pl, callback),
  };
});

import { toRc3MusicTrack } from '../../services/firestore/rc3Runs';
import { useRc3MusicOrchestrator } from './useRc3MusicOrchestrator';

const track = (id: string, status: Rc3MusicTrack['status'], extra: Partial<Rc3MusicTrack> = {}) =>
  toRc3MusicTrack(id, { status, ...extra });

const emit = (tracks: Rc3MusicTrack[], index = subscribers.length - 1) => act(() => subscribers[index](tracks));

const scope = { projectId: 'p1', runId: 'run1', directionId: 'dir1', storyboardId: 'sb1', planId: 'plan1' };

afterEach(() => cleanup());

beforeEach(() => {
  subscribers.length = 0;
  subscribe.mockClear();
  unsubscribe.mockClear();
  vi.stubGlobal('fetch', vi.fn());
});

describe('useRc3MusicOrchestrator', () => {
  it('lists the tracks of the plan', () => {
    const { result } = renderHook(() => useRc3MusicOrchestrator(scope));
    emit([track('c2', 'completed'), track('c1', 'completed')]);
    expect(result.current.tracks.map((c) => c.id)).toEqual(['c2', 'c1']);
  });

  it('queues tracks that finished before the page opened and never reports them as new completions', () => {
    const onTrackUpdate = vi.fn();
    const { result } = renderHook(() => useRc3MusicOrchestrator({ ...scope, onTrackUpdate }));

    emit([track('done', 'completed', { audioUrl: 'https://cdn/a.mp3' }), track('bad', 'failed')]);

    expect(onTrackUpdate).not.toHaveBeenCalled();
    expect(result.current.pendingCompletedUpdates.map((c) => c.id).sort()).toEqual(['bad', 'done']);

    act(() => result.current.clearPendingUpdates());
    expect(result.current.pendingCompletedUpdates).toEqual([]);

    // Seeing the same finished track again does not replay it.
    emit([track('done', 'completed'), track('bad', 'failed')]);
    expect(onTrackUpdate).not.toHaveBeenCalled();
  });

  it('returning to an track that finished meanwhile shows it finished in the list (D8)', () => {
    const first = renderHook(() => useRc3MusicOrchestrator(scope));
    first.unmount();
    expect(unsubscribe).toHaveBeenCalled();

    const onTrackUpdate = vi.fn();
    const second = renderHook(() => useRc3MusicOrchestrator({ ...scope, onTrackUpdate }));
    emit([track('c1', 'completed', { audioUrl: 'https://cdn/c1.mp3' })]);

    expect(second.result.current.tracks[0]).toMatchObject({ id: 'c1', status: 'completed' });
    expect(second.result.current.pendingCompletedUpdates.map((c) => c.id)).toEqual(['c1']);
    expect(onTrackUpdate).not.toHaveBeenCalled();
  });

  it('re-tracks a track still being made after a remount and reports its change and its end once', () => {
    const onTrackUpdate = vi.fn();
    const first = renderHook(() => useRc3MusicOrchestrator({ ...scope, onTrackUpdate }));
    first.unmount();

    const second = renderHook(() => useRc3MusicOrchestrator({ ...scope, onTrackUpdate }));
    emit([track('c1', 'pending')]);
    expect(onTrackUpdate).not.toHaveBeenCalled();
    expect(second.result.current.running).toBe(true);
    expect(second.result.current.pendingCompletedUpdates).toEqual([]);

    emit([track('c1', 'running')]);
    expect(onTrackUpdate).toHaveBeenCalledTimes(1);
    expect(onTrackUpdate.mock.calls[0][0]).toMatchObject({ id: 'c1', status: 'running' });

    emit([track('c1', 'completed', { audioUrl: 'https://cdn/c1.mp3' })]);
    expect(onTrackUpdate).toHaveBeenCalledTimes(2);
    expect(onTrackUpdate.mock.calls[1][0]).toMatchObject({ id: 'c1', status: 'completed' });
    expect(second.result.current.running).toBe(false);

    emit([track('c1', 'completed')]);
    expect(onTrackUpdate).toHaveBeenCalledTimes(2);
  });

  it('adopts a track started elsewhere, and ignores a finished one it never saw', () => {
    const onTrackUpdate = vi.fn();
    renderHook(() => useRc3MusicOrchestrator({ ...scope, onTrackUpdate }));
    emit([]);

    emit([track('other-tab', 'pending')]);
    expect(onTrackUpdate).toHaveBeenCalledTimes(1);

    emit([track('missed', 'completed')]);
    expect(onTrackUpdate).toHaveBeenCalledTimes(1);
  });

  it('running is true only while a track is pending or being made', () => {
    const { result } = renderHook(() => useRc3MusicOrchestrator(scope));
    emit([track('a', 'completed')]);
    expect(result.current.running).toBe(false);
    emit([track('a', 'completed'), track('b', 'pending')]);
    expect(result.current.running).toBe(true);
    emit([track('a', 'completed'), track('b', 'cancelled')]);
    expect(result.current.running).toBe(false);
  });

  it.each([
    ['directionId', { directionId: 'dir2' }, ['p1', 'run1', 'dir2', 'sb1', 'plan1']],
    ['storyboardId', { storyboardId: 'sb2' }, ['p1', 'run1', 'dir1', 'sb2', 'plan1']],
    ['planId', { planId: 'plan2' }, ['p1', 'run1', 'dir1', 'sb1', 'plan2']],
    ['runId', { runId: 'run2' }, ['p1', 'run2', 'dir1', 'sb1', 'plan1']],
    ['projectId', { projectId: 'p2' }, ['p2', 'run1', 'dir1', 'sb1', 'plan1']],
  ])('resets tracking and resubscribes when %s changes', (_name, change, args) => {
    const onTrackUpdate = vi.fn();
    const { result, rerender } = renderHook(
      (props: typeof scope) => useRc3MusicOrchestrator({ ...props, onTrackUpdate }),
      { initialProps: scope }
    );
    emit([track('c1', 'running')]);

    rerender({ ...scope, ...change });
    expect(subscribe).toHaveBeenLastCalledWith(...args, expect.any(Function));
    expect(result.current.tracks).toEqual([]);

    // A fresh initial snapshot: queued, not forwarded, and the old track is no longer tracked.
    emit([track('c2', 'completed')]);
    expect(onTrackUpdate).not.toHaveBeenCalled();
    expect(result.current.pendingCompletedUpdates.map((c) => c.id)).toEqual(['c2']);
  });

  it('does not subscribe when disabled or without a full scope', () => {
    renderHook(() => useRc3MusicOrchestrator({ ...scope, enabled: false }));
    renderHook(() => useRc3MusicOrchestrator({ ...scope, projectId: null }));
    renderHook(() => useRc3MusicOrchestrator({ ...scope, runId: null }));
    renderHook(() => useRc3MusicOrchestrator({ ...scope, directionId: null }));
    renderHook(() => useRc3MusicOrchestrator({ ...scope, storyboardId: null }));
    renderHook(() => useRc3MusicOrchestrator({ ...scope, planId: null }));
    expect(subscribe).not.toHaveBeenCalled();
  });

  it('submitJob posts the scope and the length to the proxy and tracks the new track', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ jobId: 'j9', status: 'pending', createdAt: 'now' }),
    });
    vi.stubGlobal('fetch', fetchMock);
    const onTrackUpdate = vi.fn();
    const { result } = renderHook(() => useRc3MusicOrchestrator({ ...scope, onTrackUpdate }));
    emit([]);

    const input = { lengthSec: 33.6 };
    const response = await act(() => result.current.submitJob(input));

    expect(response).toMatchObject({ success: true, jobId: 'j9' });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-music/orchestrator/submit');
    expect(JSON.parse(init.body)).toEqual({
      projectId: 'p1',
      runId: 'run1',
      directionId: 'dir1',
      storyboardId: 'sb1',
      planId: 'plan1',
      ...input,
    });

    emit([track('j9', 'running')]);
    expect(onTrackUpdate).toHaveBeenCalledTimes(1);
  });

  it('submitJob and cancelJob return the proxy error', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, json: async () => ({ error: 'not found' }) })
      .mockResolvedValueOnce({ ok: false, json: async () => ({ error: 'nope' }) });
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() => useRc3MusicOrchestrator(scope));

    expect(await result.current.submitJob({ lengthSec: 30 })).toEqual({ success: false, error: 'not found' });
    expect(await result.current.cancelJob('j1')).toEqual({ success: false, error: 'nope' });
  });

  it('cancelJob posts the job id to the cancel proxy', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ jobId: 'j1' }) });
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() => useRc3MusicOrchestrator(scope));

    expect(await result.current.cancelJob('j1')).toEqual({ success: true });
    expect(fetchMock.mock.calls[0][0]).toBe('/api/rc3-music/orchestrator/cancel');
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ jobId: 'j1' });
  });
});
