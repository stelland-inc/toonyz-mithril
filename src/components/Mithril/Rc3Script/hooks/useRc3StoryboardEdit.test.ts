// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { useRc3StoryboardEdit } from './useRc3StoryboardEdit';

const translateMock = vi.fn();
vi.mock('../../hooks/useTranslateOnSave', () => ({
  useTranslateOnSave: () => ({ save: translateMock, isTranslating: false }),
}));

const fetchMock = vi.fn();
const reply = (ok: boolean, status: number, data: unknown) =>
  fetchMock.mockResolvedValue({ ok, status, json: async () => data });

const setup = () =>
  renderHook(() =>
    useRc3StoryboardEdit({ projectId: 'p1', runId: 'r1', directionId: 'd1', storyboardId: 's1', baseDigest: 'sd1' })
  );

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
  translateMock.mockReset();
  // English in, English out: what the real hook does without a network call.
  translateMock.mockImplementation(async (value: string) => ({ finalValue: value, sourceKo: null, translated: false }));
});
afterEach(() => cleanup());

describe('useRc3StoryboardEdit', () => {
  it('save posts the frame, base digest, fields and reason, and returns the new digest', async () => {
    reply(true, 200, { storyboardDigest: 'sd2', editsAppended: 1 });
    const { result } = setup();

    const out = await act(() => result.current.save('SH1', { start_state: 'new' }, 'typo'));

    expect(out).toEqual({ success: true, storyboardDigest: 'sd2' });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-storyboard/orchestrator/edit');
    expect(JSON.parse(init.body)).toEqual({
      projectId: 'p1',
      runId: 'r1',
      directionId: 'd1',
      storyboardId: 's1',
      baseDigest: 'sd1',
      shotId: 'SH1',
      fields: { start_state: 'new' },
      reason: 'typo',
    });
    expect(result.current.errorCodes).toEqual([]);
    expect(result.current.pending).toBe(false);
  });

  it('sends what was typed, untranslated, when the frames carry the approved words themselves', async () => {
    translateMock.mockResolvedValue({ finalValue: 'The door stands open.', sourceKo: '문이 열려 있다.', translated: true });
    for (const [asTyped, sent] of [[true, '문이 열려 있다.'], [false, 'The door stands open.']] as const) {
      reply(true, 200, { storyboardDigest: 'sd2', editsAppended: 1 });
      const { result } = renderHook(() =>
        useRc3StoryboardEdit({ projectId: 'p1', runId: 'r1', directionId: 'd1', storyboardId: 's1', baseDigest: 'sd1', asTyped })
      );
      await act(() => result.current.save('SH1', { start_state: '문이 열려 있다.' }));
      const body = JSON.parse(fetchMock.mock.calls.at(-1)![1].body);
      expect(body.fields).toEqual({ start_state: sent });
      expect(body.sourceKo).toEqual(asTyped ? undefined : { start_state: '문이 열려 있다.' });
    }
    expect(translateMock).toHaveBeenCalledTimes(1);
  });

  it('keeps the check codes and the frame they belong to on a 422', async () => {
    reply(false, 422, { error: 'x', code: 'check_failed', errors: ['SCHEMA_INVALID'] });
    const { result } = setup();

    const out = await act(() => result.current.save('SH2', { visual_instruction: '' }));

    expect(out).toEqual({ success: false, code: 'check_failed', errors: ['SCHEMA_INVALID'] });
    expect(result.current.errorCodes).toEqual(['SCHEMA_INVALID']);
    expect(result.current.errorShotId).toBe('SH2');
    expect(result.current.conflict).toBe(false);
  });

  it('falls back to the error code when there are no check codes', async () => {
    reply(false, 422, { error: 'x', code: 'empty_text', errors: [] });
    const { result } = setup();
    await act(() => result.current.save('SH1', { start_state: ' ' }));
    expect(result.current.errorCodes).toEqual(['empty_text']);
  });

  it('flags a changed storyboard, direction or script 409 as a conflict; clearError resets', async () => {
    const { result } = setup();
    for (const code of ['storyboard_changed', 'direction_changed', 'script_changed']) {
      reply(false, 409, { error: 'x', code, errors: [] });
      await act(() => result.current.save('SH1', { start_state: 'a' }));
      expect(result.current.conflict).toBe(true);
    }

    act(() => result.current.clearError());
    expect(result.current.conflict).toBe(false);
    expect(result.current.errorCodes).toEqual([]);
  });

  it('does not flag storyboard_not_editable or storyboard_busy as a conflict', async () => {
    for (const code of ['storyboard_not_editable', 'storyboard_busy']) {
      reply(false, 409, { error: 'x', code, errors: [] });
      const { result } = setup();
      await act(() => result.current.save('SH1', { start_state: 'a' }));
      expect(result.current.conflict).toBe(false);
      expect(result.current.errorCodes).toEqual([code]);
    }
  });

  it('reports a network error', async () => {
    fetchMock.mockRejectedValue(new Error('offline'));
    const { result } = setup();

    const out = await act(() => result.current.save('SH1', { start_state: 'a' }));

    expect(out).toMatchObject({ success: false, code: 'network_error' });
    expect(result.current.pending).toBe(false);
  });

  it('reset sends reset=shot with the shot id, and reset=all without one', async () => {
    reply(true, 200, { storyboardDigest: 'sd3' });
    const { result } = setup();

    await act(() => result.current.reset('SH1'));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toMatchObject({ shotId: 'SH1', reset: 'shot' });

    await act(() => result.current.reset());
    const all = JSON.parse(fetchMock.mock.calls[1][1].body);
    expect(all).toMatchObject({ reset: 'all' });
    expect(all).not.toHaveProperty('shotId');
  });

  it('recompile sends reset=recompile with the shot id and no fields (Slice 4)', async () => {
    reply(true, 200, { storyboardDigest: 'sd1' });
    const { result } = setup();

    await act(() => result.current.recompile('SH1'));

    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body).toMatchObject({ shotId: 'SH1', reset: 'recompile' });
    expect(body).not.toHaveProperty('fields');
  });

  it('resync sends reset=resync with the shot id and no fields (Slice 6)', async () => {
    reply(true, 200, { storyboardDigest: 'sd1' });
    const { result } = setup();

    await act(() => result.current.resync('SH1'));

    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body).toMatchObject({ shotId: 'SH1', reset: 'resync' });
    expect(body).not.toHaveProperty('fields');
  });

  it('keep sends reset=keep with the shot id and no translation (#1027 R5)', async () => {
    reply(true, 200, { storyboardDigest: 'sd1' });
    const { result } = setup();

    await act(() => result.current.keep('SH1'));

    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body).toMatchObject({ shotId: 'SH1', reset: 'keep' });
    expect(body).not.toHaveProperty('fields');
    expect(body).not.toHaveProperty('sourceKo');
  });

  it('does not call the proxy without a storyboard or digest', async () => {
    const { result } = renderHook(() =>
      useRc3StoryboardEdit({ projectId: 'p1', runId: 'r1', directionId: 'd1', storyboardId: 's1', baseDigest: null })
    );
    const out = await act(() => result.current.save('SH1', { start_state: 'a' }));
    expect(out).toMatchObject({ success: false, code: 'storyboard_not_editable' });
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe('useRc3StoryboardEdit: translate on save (#1010 D6, D7)', () => {
  it('translates a Korean field, saves the English and sends the Korean as sourceKo', async () => {
    reply(true, 200, { storyboardDigest: 'sd2', editsAppended: 1 });
    translateMock.mockImplementation(async (value: string) =>
      value === '새 시작' ? { finalValue: 'New start', sourceKo: '새 시작', translated: true } : { finalValue: value, sourceKo: null, translated: false }
    );
    const { result } = setup();

    await act(() => result.current.save('SH1', { start_state: '새 시작', visual_instruction: 'Wide shot.' }));

    expect(translateMock).toHaveBeenCalledWith('새 시작', 'image', 'p1');
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.fields).toEqual({ start_state: 'New start', visual_instruction: 'Wide shot.' });
    expect(body.sourceKo).toEqual({ start_state: '새 시작' });
  });

  it('English input sends no sourceKo', async () => {
    reply(true, 200, { storyboardDigest: 'sd2', editsAppended: 1 });
    const { result } = setup();

    await act(() => result.current.save('SH1', { start_state: 'New start' }));

    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.fields).toEqual({ start_state: 'New start' });
    expect('sourceKo' in body).toBe(false);
  });

  it('a failed translation keeps the Korean as typed with no sourceKo', async () => {
    reply(true, 200, { storyboardDigest: 'sd2', editsAppended: 1 });
    translateMock.mockResolvedValue({ finalValue: '새 시작', sourceKo: null, translated: false });
    const { result } = setup();

    const out = await act(() => result.current.save('SH1', { start_state: '새 시작' }));

    expect(out.success).toBe(true);
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.fields).toEqual({ start_state: '새 시작' });
    expect('sourceKo' in body).toBe(false);
  });

  it('reset translates nothing and sends no sourceKo', async () => {
    reply(true, 200, { storyboardDigest: 'sd2', editsAppended: 1 });
    const { result } = setup();

    await act(() => result.current.reset('SH1'));
    await act(() => result.current.reset());

    expect(translateMock).not.toHaveBeenCalled();
    for (const call of fetchMock.mock.calls) {
      expect('sourceKo' in JSON.parse(call[1].body)).toBe(false);
    }
  });
});
