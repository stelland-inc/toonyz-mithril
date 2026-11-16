// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { useRc3PromptEdit } from './useRc3PromptEdit';

const translateMock = vi.fn();
vi.mock('../../hooks/useTranslateOnSave', () => ({
  useTranslateOnSave: () => ({ save: translateMock, isTranslating: false }),
}));

const fetchMock = vi.fn();
const reply = (ok: boolean, status: number, data: unknown) =>
  fetchMock.mockResolvedValue({ ok, status, json: async () => data });

const setup = (baseRevision: number | null = 0) =>
  renderHook(() =>
    useRc3PromptEdit({
      projectId: 'p1',
      runId: 'r1',
      directionId: 'd1',
      storyboardId: 's1',
      planId: 'plan1',
      baseRevision,
    })
  );

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
  translateMock.mockReset();
  // English in, English out: what the real hook does without a network call.
  translateMock.mockImplementation(async (value: string) => ({ finalValue: value, sourceKo: null, translated: false }));
});
afterEach(() => cleanup());

describe('useRc3PromptEdit', () => {
  it('save posts the shot, base revision, prompt and reason, and returns the new revision', async () => {
    reply(true, 200, { promptRevision: 1, editsAppended: 1 });
    const { result } = setup();

    const out = await act(() => result.current.save('SH1', 'New prompt.', 'tone'));

    expect(out).toEqual({ success: true, promptRevision: 1 });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-video-request/orchestrator/edit');
    expect(JSON.parse(init.body)).toEqual({
      projectId: 'p1',
      runId: 'r1',
      directionId: 'd1',
      storyboardId: 's1',
      planId: 'plan1',
      baseRevision: 0,
      shotId: 'SH1',
      prompt: 'New prompt.',
      reason: 'tone',
    });
    expect(result.current.errorCodes).toEqual([]);
    expect(result.current.pending).toBe(false);
  });

  it('keeps the check codes and the shot they belong to on a 422', async () => {
    reply(false, 422, { error: 'x', code: 'check_failed', errors: ['SCHEMA_INVALID'] });
    const { result } = setup();

    const out = await act(() => result.current.save('SH2', ''));

    expect(out).toEqual({ success: false, code: 'check_failed', errors: ['SCHEMA_INVALID'] });
    expect(result.current.errorCodes).toEqual(['SCHEMA_INVALID']);
    expect(result.current.errorShotId).toBe('SH2');
    expect(result.current.conflict).toBe(false);
  });

  it('falls back to the error code when there are no check codes', async () => {
    reply(false, 422, { error: 'x', code: 'empty_text', errors: [] });
    const { result } = setup();
    await act(() => result.current.save('SH1', ' '));
    expect(result.current.errorCodes).toEqual(['empty_text']);
  });

  it('flags a stale plan, storyboard, direction or script 409 as a conflict; clearError resets', async () => {
    const { result } = setup();
    for (const code of ['plan_changed', 'storyboard_changed', 'direction_changed', 'script_changed']) {
      reply(false, 409, { error: 'x', code, errors: [] });
      await act(() => result.current.save('SH1', 'a'));
      expect(result.current.conflict).toBe(true);
    }

    act(() => result.current.clearError());
    expect(result.current.conflict).toBe(false);
    expect(result.current.errorCodes).toEqual([]);
  });

  it('does not flag plan_not_editable or plan_busy as a conflict', async () => {
    for (const code of ['plan_not_editable', 'plan_busy']) {
      reply(false, 409, { error: 'x', code, errors: [] });
      const { result } = setup();
      await act(() => result.current.save('SH1', 'a'));
      expect(result.current.conflict).toBe(false);
      expect(result.current.errorCodes).toEqual([code]);
    }
  });

  it('reports a network error', async () => {
    fetchMock.mockRejectedValue(new Error('offline'));
    const { result } = setup();

    const out = await act(() => result.current.save('SH1', 'a'));

    expect(out).toMatchObject({ success: false, code: 'network_error' });
    expect(result.current.pending).toBe(false);
  });

  it('reset sends reset=shot with the shot id, and reset=all without one', async () => {
    reply(true, 200, { promptRevision: 2 });
    const { result } = setup();

    await act(() => result.current.reset('SH1'));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toMatchObject({ shotId: 'SH1', reset: 'shot' });

    await act(() => result.current.reset());
    const all = JSON.parse(fetchMock.mock.calls[1][1].body);
    expect(all).toMatchObject({ reset: 'all' });
    expect(all).not.toHaveProperty('shotId');
  });

  it('keep sends reset=keep with the shot id and no prompt or translation (#1026 S5)', async () => {
    reply(true, 200, { promptRevision: 3 });
    const { result } = setup();

    const out = await act(() => result.current.keep('SH2'));

    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body).toMatchObject({ shotId: 'SH2', reset: 'keep', baseRevision: expect.any(Number) });
    expect(body).not.toHaveProperty('prompt');
    expect(body).not.toHaveProperty('sourceKo');
    expect(out).toMatchObject({ success: true, promptRevision: 3 });
  });

  it('does not call the proxy without a revision', async () => {
    const { result } = setup(null);
    const out = await act(() => result.current.save('SH1', 'a'));
    expect(out).toMatchObject({ success: false, code: 'plan_not_editable' });
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe('useRc3PromptEdit: translate on save (#1010 D6, D7)', () => {
  it('translates a Korean prompt, saves the English and sends the Korean as sourceKo', async () => {
    reply(true, 200, { promptRevision: 1, editsAppended: 1 });
    translateMock.mockResolvedValue({ finalValue: 'A knight draws a sword.', sourceKo: '기사가 검을 뽑는다.', translated: true });
    const { result } = setup();

    await act(() => result.current.save('SH1', '기사가 검을 뽑는다.', 'tone'));

    expect(translateMock).toHaveBeenCalledWith('기사가 검을 뽑는다.', 'video', 'p1');
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.prompt).toBe('A knight draws a sword.');
    expect(body.sourceKo).toBe('기사가 검을 뽑는다.');
    expect(body.reason).toBe('tone');
  });

  it('English input sends no sourceKo', async () => {
    reply(true, 200, { promptRevision: 1, editsAppended: 1 });
    const { result } = setup();

    await act(() => result.current.save('SH1', 'A knight draws a sword.'));

    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.prompt).toBe('A knight draws a sword.');
    expect('sourceKo' in body).toBe(false);
  });

  it('a failed translation keeps the Korean as typed with no sourceKo', async () => {
    reply(true, 200, { promptRevision: 1, editsAppended: 1 });
    translateMock.mockResolvedValue({ finalValue: '기사가 검을 뽑는다.', sourceKo: null, translated: false });
    const { result } = setup();

    const out = await act(() => result.current.save('SH1', '기사가 검을 뽑는다.'));

    expect(out.success).toBe(true);
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.prompt).toBe('기사가 검을 뽑는다.');
    expect('sourceKo' in body).toBe(false);
  });

  it('reset translates nothing and sends no sourceKo', async () => {
    reply(true, 200, { promptRevision: 2 });
    const { result } = setup();

    await act(() => result.current.reset('SH1'));
    await act(() => result.current.reset());

    expect(translateMock).not.toHaveBeenCalled();
    for (const call of fetchMock.mock.calls) {
      expect('sourceKo' in JSON.parse(call[1].body)).toBe(false);
    }
  });
});
