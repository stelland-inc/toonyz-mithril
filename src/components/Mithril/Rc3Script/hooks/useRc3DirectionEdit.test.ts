// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { useRc3DirectionEdit } from './useRc3DirectionEdit';

const fetchMock = vi.fn();
const reply = (ok: boolean, status: number, data: unknown) =>
  fetchMock.mockResolvedValue({ ok, status, json: async () => data });

const setup = () =>
  renderHook(() =>
    useRc3DirectionEdit({ projectId: 'p1', runId: 'r1', directionId: 'd1', baseDigest: 'dg1' })
  );

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => cleanup());

describe('useRc3DirectionEdit', () => {
  it('save posts the shot, base digest, fields and reason, and returns the new digest', async () => {
    reply(true, 200, { directionDigest: 'dg2', editsAppended: 1 });
    const { result } = setup();

    const out = await act(() => result.current.save('SH1', { purpose: 'new' }, 'typo'));

    expect(out).toEqual({ success: true, directionDigest: 'dg2' });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-direction/orchestrator/edit');
    expect(JSON.parse(init.body)).toEqual({
      projectId: 'p1',
      runId: 'r1',
      directionId: 'd1',
      baseDigest: 'dg1',
      shotId: 'SH1',
      fields: { purpose: 'new' },
      reason: 'typo',
    });
    expect(result.current.errorCodes).toEqual([]);
    expect(result.current.pending).toBe(false);
  });

  it('keep sends reset=keep with the shot id (#1027 R5)', async () => {
    reply(true, 200, { directionDigest: 'dg1' });
    const { result } = setup();

    await act(() => result.current.keep('SH1'));

    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toMatchObject({ shotId: 'SH1', reset: 'keep' });
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).not.toHaveProperty('fields');
  });

  it('keeps the check codes and the shot they belong to on a 422', async () => {
    reply(false, 422, { error: 'x', code: 'check_failed', errors: ['UNKNOWN_ASSET'] });
    const { result } = setup();

    const out = await act(() => result.current.save('SH2', { asset_ids: ['A9'] }));

    expect(out).toEqual({ success: false, code: 'check_failed', errors: ['UNKNOWN_ASSET'] });
    expect(result.current.errorCodes).toEqual(['UNKNOWN_ASSET']);
    expect(result.current.errorShotId).toBe('SH2');
    expect(result.current.conflict).toBe(false);
  });

  it('falls back to the error code when there are no check codes', async () => {
    reply(false, 422, { error: 'x', code: 'empty_text', errors: [] });
    const { result } = setup();
    await act(() => result.current.save('SH1', { purpose: ' ' }));
    expect(result.current.errorCodes).toEqual(['empty_text']);
  });

  it('flags direction_changed and script_changed 409s as a conflict; clearError resets', async () => {
    reply(false, 409, { error: 'x', code: 'direction_changed', errors: [] });
    const { result } = setup();

    await act(() => result.current.save('SH1', { purpose: 'a' }));
    expect(result.current.conflict).toBe(true);

    act(() => result.current.clearError());
    expect(result.current.conflict).toBe(false);
    expect(result.current.errorCodes).toEqual([]);

    reply(false, 409, { error: 'x', code: 'script_changed', errors: [] });
    await act(() => result.current.save('SH1', { purpose: 'a' }));
    expect(result.current.conflict).toBe(true);
  });

  it('does not flag direction_not_editable or direction_busy as a conflict', async () => {
    for (const code of ['direction_not_editable', 'direction_busy']) {
      reply(false, 409, { error: 'x', code, errors: [] });
      const { result } = setup();
      await act(() => result.current.save('SH1', { purpose: 'a' }));
      expect(result.current.conflict).toBe(false);
      expect(result.current.errorCodes).toEqual([code]);
    }
  });

  it('reports a network error', async () => {
    fetchMock.mockRejectedValue(new Error('offline'));
    const { result } = setup();

    const out = await act(() => result.current.save('SH1', { purpose: 'a' }));

    expect(out).toMatchObject({ success: false, code: 'network_error' });
    expect(result.current.pending).toBe(false);
  });

  it('reset sends reset=shot with the shot id, and reset=all without one', async () => {
    reply(true, 200, { directionDigest: 'dg3' });
    const { result } = setup();

    await act(() => result.current.reset('SH1'));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toMatchObject({ shotId: 'SH1', reset: 'shot' });

    await act(() => result.current.reset());
    const all = JSON.parse(fetchMock.mock.calls[1][1].body);
    expect(all).toMatchObject({ reset: 'all' });
    expect(all).not.toHaveProperty('shotId');
  });

  it('does not call the proxy without a direction or digest', async () => {
    const { result } = renderHook(() =>
      useRc3DirectionEdit({ projectId: 'p1', runId: 'r1', directionId: 'd1', baseDigest: null })
    );
    const out = await act(() => result.current.save('SH1', { purpose: 'a' }));
    expect(out).toMatchObject({ success: false, code: 'direction_not_editable' });
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
