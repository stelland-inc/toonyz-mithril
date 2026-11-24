// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { useRc3AutoStart } from './useRc3AutoStart';

const fetchMock = vi.fn();
const reply = (ok: boolean, status: number, data: unknown) =>
  fetchMock.mockResolvedValue({ ok, status, json: async () => data });

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => cleanup());

const body = () => JSON.parse(fetchMock.mock.calls[0][1].body);

describe('useRc3AutoStart', () => {
  it('direction: posts run id and the script_approval trigger', async () => {
    reply(true, 200, { jobId: 'j1' });
    const onStarted = vi.fn();
    const { result } = renderHook(() => useRc3AutoStart({ projectId: 'p1', onStarted }));

    const out = await act(() => result.current.start('direction', { runId: 'r1' }));

    expect(out).toEqual({ started: true, jobId: 'j1' });
    expect(fetchMock.mock.calls[0][0]).toBe('/api/rc3-direction/orchestrator/submit');
    expect(body()).toEqual({ projectId: 'p1', runId: 'r1', auto: { trigger: 'script_approval' } });
    expect(onStarted).toHaveBeenCalledWith('direction', 'j1');
    expect(result.current.error).toBeNull();
  });

  it('storyboard: adds the direction id and direction_approval', async () => {
    reply(true, 200, { jobId: 'j2' });
    const { result } = renderHook(() => useRc3AutoStart({ projectId: 'p1' }));

    await act(() => result.current.start('storyboard', { runId: 'r1', directionId: 'd1' }));

    expect(fetchMock.mock.calls[0][0]).toBe('/api/rc3-storyboard/orchestrator/submit');
    expect(body()).toEqual({
      projectId: 'p1',
      runId: 'r1',
      directionId: 'd1',
      auto: { trigger: 'direction_approval' },
    });
  });

  it('plan: adds storyboard id and the cap', async () => {
    reply(true, 200, { jobId: 'j3' });
    const { result } = renderHook(() => useRc3AutoStart({ projectId: 'p1' }));

    await act(() =>
      result.current.start('plan', { runId: 'r1', directionId: 'd1', storyboardId: 's1' }, 7.5)
    );

    expect(fetchMock.mock.calls[0][0]).toBe('/api/rc3-video-request/orchestrator/submit');
    expect(body()).toEqual({
      projectId: 'p1',
      runId: 'r1',
      directionId: 'd1',
      storyboardId: 's1',
      budgetUsd: 7.5,
      auto: { trigger: 'storyboard_approval' },
    });
  });

  it('plan without a cap sends nothing', async () => {
    const { result } = renderHook(() => useRc3AutoStart({ projectId: 'p1' }));
    const ids = { runId: 'r1', directionId: 'd1', storyboardId: 's1' };

    const none = await act(() => result.current.start('plan', ids));
    const zero = await act(() => result.current.start('plan', ids, 0));

    expect(none).toEqual({ started: false, reason: 'skipped' });
    expect(zero).toEqual({ started: false, reason: 'skipped' });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('missing project or ids send nothing', async () => {
    const { result } = renderHook(() => useRc3AutoStart({ projectId: null }));
    await act(() => result.current.start('direction', { runId: 'r1' }));
    const { result: r2 } = renderHook(() => useRc3AutoStart({ projectId: 'p1' }));
    await act(() => r2.current.start('storyboard', { runId: 'r1' }));
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each(['already_started', 'already_exists'])('%s is silent: no error state', async (code) => {
    reply(false, 409, { error: 'x', code, jobId: 'j0' });
    const onStarted = vi.fn();
    const { result } = renderHook(() => useRc3AutoStart({ projectId: 'p1', onStarted }));

    const out = await act(() => result.current.start('direction', { runId: 'r1' }));

    expect(out).toEqual({ started: false, reason: 'silent', code });
    expect(result.current.error).toBeNull();
    expect(onStarted).not.toHaveBeenCalled();
  });

  it('keeps stage and code for any other refusal, and clears them on clearError', async () => {
    reply(false, 422, { error: 'x', code: 'storyboard_not_approved' });
    const { result } = renderHook(() => useRc3AutoStart({ projectId: 'p1' }));

    await act(() => result.current.start('storyboard', { runId: 'r1', directionId: 'd1' }));
    expect(result.current.error).toEqual({ stage: 'storyboard', code: 'storyboard_not_approved', message: 'x' });

    act(() => result.current.clearError());
    expect(result.current.error).toBeNull();
  });

  it('a plain-string refusal gets submit_failed; a network failure gets network_error', async () => {
    reply(false, 500, { error: 'boom' });
    const { result } = renderHook(() => useRc3AutoStart({ projectId: 'p1' }));
    await act(() => result.current.start('direction', { runId: 'r1' }));
    expect(result.current.error).toEqual({ stage: 'direction', code: 'submit_failed', message: 'boom' });

    fetchMock.mockRejectedValue(new Error('down'));
    await act(() => result.current.start('direction', { runId: 'r1' }));
    expect(result.current.error).toEqual({ stage: 'direction', code: 'network_error' });
  });

  it.each(['balance_too_low', 'no_credits'])('%s is a visible error carrying the balance and estimate (#1053 S16)', async (code) => {
    reply(false, 402, { error: 'x', code, balanceUsd: 0.5, estimateUsd: 1.2 });
    const { result } = renderHook(() => useRc3AutoStart({ projectId: 'p1' }));

    const out = await act(() => result.current.start('storyboard', { runId: 'r1', directionId: 'd1' }));

    expect(out).toEqual({ started: false, reason: 'error', code });
    expect(result.current.error).toEqual({ stage: 'storyboard', code, message: 'x', balanceUsd: 0.5, estimateUsd: 1.2 });
  });

  it('a new start clears the earlier error', async () => {
    reply(false, 500, { error: 'boom' });
    const { result } = renderHook(() => useRc3AutoStart({ projectId: 'p1' }));
    await act(() => result.current.start('direction', { runId: 'r1' }));
    expect(result.current.error).not.toBeNull();

    reply(true, 200, { jobId: 'j9' });
    await act(() => result.current.start('direction', { runId: 'r1' }));
    expect(result.current.error).toBeNull();
  });

  it('sheets_missing is a waiting result with the lists and sets no error (#1025 R6)', async () => {
    const missing = { characters: ['C_A'], locations: ['L_HALL', 7] };
    fetchMock.mockResolvedValue({
      ok: false,
      status: 409,
      json: async () => ({ error: 'wait', code: 'sheets_missing', jobId: null, missing }),
    });
    const { result } = renderHook(() => useRc3AutoStart({ projectId: 'p1' }));
    let out: unknown;
    await act(async () => {
      out = await result.current.start('direction', { runId: 'r1' });
    });
    expect(out).toEqual({
      started: false,
      reason: 'waiting',
      code: 'sheets_missing',
      missing: { characters: ['C_A'], locations: ['L_HALL'] },
    });
    expect(result.current.error).toBeNull();
  });
});
