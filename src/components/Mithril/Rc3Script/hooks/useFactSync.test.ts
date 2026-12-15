// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import { useFactSync } from './useFactSync';

/**
 * Slice 6: the fact-sync answer belongs to one episode and one refresh. Off, nothing is read; after a change (a new
 * `refresh`) the earlier answer is hidden until the new one is read; a failed read says so, never "up to date".
 */

const stale = { status: 'stale', frames: [{ layer: 'frame', id: 'S1', status: 'stale', causes: [{ kind: 'look' }], offers: [] }] };
const current = { status: 'current', direction: { layer: 'direction', id: 'direction', status: 'current', causes: [], offers: [] } };

let answers: Array<(value: unknown, status?: number) => void>;
let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  answers = [];
  fetchMock = vi.fn(
    () =>
      new Promise<Response>((resolve) => {
        answers.push((value, status = 200) => resolve(new Response(JSON.stringify(value), { status })));
      })
  );
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

type Props = { enabled: boolean; refresh: number; planId: string | null };
const hook = (initialProps: Props) =>
  renderHook(({ enabled, refresh, planId }: Props) => useFactSync('proj1', 'run1', 'dir1', 'sb1', planId, enabled, refresh), {
    initialProps,
  });

describe('useFactSync', () => {
  it('off, reads nothing and says nothing', () => {
    const { result } = hook({ enabled: false, refresh: 0, planId: null });
    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.current.report).toBeNull();
    expect(result.current.failed).toBe(false);
  });

  it('reads the episode with its plan, and hides an earlier answer after a refresh until the new one is read', async () => {
    const { result, rerender } = hook({ enabled: true, refresh: 0, planId: 'job1' });
    expect(String(fetchMock.mock.calls[0][0])).toBe(
      '/api/rc4-fact-sync?projectId=proj1&runId=run1&directionId=dir1&storyboardId=sb1&planId=job1');
    await act(async () => answers[0](current));
    await waitFor(() => expect(result.current.report?.status).toBe('current'));

    rerender({ enabled: true, refresh: 1, planId: 'job1' });
    expect(result.current.report).toBeNull();
    await act(async () => answers[1](stale));
    await waitFor(() => expect(result.current.report?.status).toBe('stale'));
  });

  it('a failed read says it failed, never up to date; "again" reads again', async () => {
    const { result } = hook({ enabled: true, refresh: 0, planId: null });
    await act(async () => answers[0]({ error: 'x' }, 500));
    await waitFor(() => expect(result.current.failed).toBe(true));
    expect(result.current.report).toBeNull();
    act(() => result.current.again());
    expect(result.current.failed).toBe(false);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    await act(async () => answers[1](current));
    await waitFor(() => expect(result.current.report?.status).toBe('current'));
  });

  it('an answer that comes after the switch went off is never shown', async () => {
    const { result, rerender } = hook({ enabled: true, refresh: 0, planId: null });
    rerender({ enabled: false, refresh: 0, planId: null });
    await act(async () => answers[0](stale));
    expect(result.current.report).toBeNull();
  });
});
