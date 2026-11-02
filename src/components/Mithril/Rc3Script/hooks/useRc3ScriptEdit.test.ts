// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { useRc3ScriptEdit } from './useRc3ScriptEdit';

const fetchMock = vi.fn();
const reply = (ok: boolean, status: number, data: unknown) =>
  fetchMock.mockResolvedValue({ ok, status, json: async () => data });

const setup = () =>
  renderHook(() => useRc3ScriptEdit({ projectId: 'p1', runId: 'r1', baseDigest: 'd1' }));

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => cleanup());

describe('useRc3ScriptEdit', () => {
  it('save posts the beat, base digest and fields, and returns the new digest', async () => {
    reply(true, 200, { scriptDigest: 'd2', views: {}, editsAppended: 1 });
    const { result } = setup();

    const out = await act(() => result.current.save('B1', { text: 'new', reason: 'typo' }));

    expect(out).toEqual({ success: true, scriptDigest: 'd2' });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-script/orchestrator/edit');
    expect(JSON.parse(init.body)).toEqual({
      projectId: 'p1',
      runId: 'r1',
      baseDigest: 'd1',
      beatId: 'B1',
      text: 'new',
      reason: 'typo',
    });
    expect(result.current.errorCodes).toEqual([]);
    expect(result.current.pending).toBe(false);
  });

  it('keeps the check codes and the beat they belong to on a 422', async () => {
    reply(false, 422, { error: 'x', code: 'check_failed', errors: ['DIALOGUE_SPEAKER_COUNT'] });
    const { result } = setup();

    const out = await act(() => result.current.save('B2', { speaker: 'C1' }));

    expect(out).toEqual({ success: false, code: 'check_failed', errors: ['DIALOGUE_SPEAKER_COUNT'] });
    expect(result.current.errorCodes).toEqual(['DIALOGUE_SPEAKER_COUNT']);
    expect(result.current.errorBeatId).toBe('B2');
    expect(result.current.conflict).toBe(false);
  });

  it('falls back to the error code when there are no check codes', async () => {
    reply(false, 422, { error: 'x', code: 'empty_text', errors: [] });
    const { result } = setup();
    await act(() => result.current.save('B1', { text: ' ' }));
    expect(result.current.errorCodes).toEqual(['empty_text']);
  });

  it('flags a script_changed 409 as a conflict, and clearError resets it', async () => {
    reply(false, 409, { error: 'x', code: 'script_changed', errors: [] });
    const { result } = setup();

    await act(() => result.current.save('B1', { text: 'a' }));
    expect(result.current.conflict).toBe(true);

    act(() => result.current.clearError());
    expect(result.current.conflict).toBe(false);
    expect(result.current.errorCodes).toEqual([]);
  });

  it('does not flag run_not_editable as a conflict', async () => {
    reply(false, 409, { error: 'x', code: 'run_not_editable', errors: [] });
    const { result } = setup();
    await act(() => result.current.save('B1', { text: 'a' }));
    expect(result.current.conflict).toBe(false);
    expect(result.current.errorCodes).toEqual(['run_not_editable']);
  });

  it('reports a network error', async () => {
    fetchMock.mockRejectedValue(new Error('offline'));
    const { result } = setup();

    const out = await act(() => result.current.save('B1', { text: 'a' }));

    expect(out).toMatchObject({ success: false, code: 'network_error' });
    expect(result.current.errorCodes).toEqual(['network_error']);
    expect(result.current.pending).toBe(false);
  });

  it('reset sends reset=beat with the beat id, and reset=all without one', async () => {
    reply(true, 200, { scriptDigest: 'd3' });
    const { result } = setup();

    await act(() => result.current.reset('B1'));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toMatchObject({ beatId: 'B1', reset: 'beat' });

    await act(() => result.current.reset());
    const all = JSON.parse(fetchMock.mock.calls[1][1].body);
    expect(all).toMatchObject({ reset: 'all' });
    expect(all).not.toHaveProperty('beatId');
  });

  it('does not call the proxy without a run or digest', async () => {
    const { result } = renderHook(() =>
      useRc3ScriptEdit({ projectId: 'p1', runId: 'r1', baseDigest: null })
    );
    const out = await act(() => result.current.save('B1', { text: 'a' }));
    expect(out).toMatchObject({ success: false, code: 'run_not_editable' });
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
