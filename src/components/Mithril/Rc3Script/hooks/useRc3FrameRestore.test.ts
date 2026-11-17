// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { useRc3FrameRestore } from './useRc3FrameRestore';

const fetchMock = vi.fn();
const reply = (ok: boolean, status: number, data: unknown) =>
  fetchMock.mockResolvedValue({ ok, status, json: async () => data });

const setup = (overrides: Partial<Parameters<typeof useRc3FrameRestore>[0]> = {}) =>
  renderHook(() =>
    useRc3FrameRestore({ projectId: 'p1', runId: 'r1', directionId: 'd1', storyboardId: 's1', ...overrides })
  );

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => cleanup());

describe('useRc3FrameRestore', () => {
  it('posts the ids, the entry and the base image key, and returns the restored key', async () => {
    reply(true, 200, { imageKey: 'old' });
    const { result } = setup();

    const out = await act(() => result.current.restore('SH1', 'old', 'cur'));

    expect(out).toEqual({ success: true, imageKey: 'old' });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-frame/orchestrator/restore');
    expect(JSON.parse(init.body)).toEqual({
      projectId: 'p1',
      runId: 'r1',
      directionId: 'd1',
      storyboardId: 's1',
      shotId: 'SH1',
      imageKey: 'old',
      baseImageKey: 'cur',
    });
    expect(result.current.errorCode).toBeNull();
    expect(result.current.saving).toBe(false);
  });

  it('keeps the backend code and the shot it belongs to', async () => {
    reply(false, 409, { error: 'x', code: 'frame_busy' });
    const { result } = setup();

    const out = await act(() => result.current.restore('SH2', 'old', 'cur'));

    expect(out).toEqual({ success: false, code: 'frame_busy' });
    expect(result.current.errorCode).toBe('frame_busy');
    expect(result.current.errorShotId).toBe('SH2');
  });

  it('uses a generic code when the reply has none', async () => {
    reply(false, 500, { error: 'boom' });
    const { result } = setup();
    await act(() => result.current.restore('SH1', 'old', 'cur'));
    expect(result.current.errorCode).toBe('restore_failed');
  });

  it('reports a network failure', async () => {
    fetchMock.mockRejectedValue(new Error('offline'));
    const { result } = setup();
    const out = await act(() => result.current.restore('SH1', 'old', 'cur'));
    expect(out).toEqual({ success: false, code: 'network_error' });
    expect(result.current.saving).toBe(false);
  });

  it('clears an earlier error on the next try and with clearError', async () => {
    reply(false, 409, { code: 'frame_changed' });
    const { result } = setup();
    await act(() => result.current.restore('SH1', 'old', 'cur'));
    expect(result.current.errorCode).toBe('frame_changed');

    reply(true, 200, { imageKey: 'old' });
    await act(() => result.current.restore('SH1', 'old', 'cur'));
    expect(result.current.errorCode).toBeNull();

    reply(false, 409, { code: 'frame_changed' });
    await act(() => result.current.restore('SH1', 'old', 'cur'));
    act(() => result.current.clearError());
    expect(result.current.errorCode).toBeNull();
    expect(result.current.errorShotId).toBeNull();
  });

  it('does not call the network without the ids', async () => {
    const { result } = setup({ storyboardId: null });
    const out = await act(() => result.current.restore('SH1', 'old', 'cur'));
    expect(out).toEqual({ success: false, code: 'restore_failed' });
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
