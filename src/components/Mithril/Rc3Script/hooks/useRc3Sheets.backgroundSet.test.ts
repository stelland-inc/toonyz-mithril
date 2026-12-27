// @vitest-environment jsdom
/** #1121 R6-R12a: a background's English copy is a set rewrite while `backgroundSetText` is on. */
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { BackgroundDocument, PropDocument, Rc3Run } from '../../services/firestore/types';

const m = vi.hoisted(() => ({
  getProps: vi.fn(),
  getBackgrounds: vi.fn(),
  getIdConverter: vi.fn(),
  translate: vi.fn(),
  writeDescriptionEn: vi.fn(),
  applyBackgroundSheetDraw: vi.fn(),
  any: vi.fn(),
}));
const project = vi.hoisted(() => ({ currentProject: { styleId: null, guidedSettings: null } }));
vi.mock('@/contexts/ProjectContext', () => ({ useProject: () => project }));
const mithril = vi.hoisted(() => ({ value: { customApiKey: 'key-1', pipelineSettings: { genreHint: 'romance_fantasy' } } }));
vi.mock('../../MithrilContext', () => ({ useMithril: () => mithril.value }));
vi.mock('../../services/firestore/jobQueue', () => ({ subscribeToProjectPropDesignJobs: () => () => {}, subscribeToProjectBgJobs: () => () => {} }));
const rc3Config = vi.hoisted(() => ({ value: null as Record<string, unknown> | null }));
vi.mock('@/lib/rc3/useRc3Config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/rc3/useRc3Config')>();
  return { ...actual, useRc3Config: () => rc3Config.value };
});
vi.mock('../../services/firestore/propDesigner', () => ({
  getProps: m.getProps,
  saveProp: m.any,
  updatePropDesignSheetImage: m.any,
  updateProp: m.any,
}));
vi.mock('../../hooks/useTranslateOnSave', () => ({ useTranslateOnSave: () => ({ save: m.translate }) }));
vi.mock('../../services/firestore/bgSheet', () => ({
  getBackgrounds: m.getBackgrounds,
  saveBackground: m.any,
  updateBackgroundAngleImage: m.any,
  updateBackgroundReferenceData: m.any,
  updateBackground: m.any,
  updateBackgroundAnglePrompts: m.any,
}));
vi.mock('../../services/firestore/rc3Sheets', () => ({
  applyPropSheetDraw: m.any,
  applyBackgroundSheetDraw: m.applyBackgroundSheetDraw,
  markPropSheetDrawPending: m.any,
  markBackgroundSheetDrawPending: m.any,
  writeDescriptionEn: m.writeDescriptionEn,
  restorePropSheet: m.any,
  restoreBackgroundSheet: m.any,
  Rc3SheetRestoreError: class extends Error {},
}));
vi.mock('../../services/firestore/idConverter', () => ({ getIdConverter: m.getIdConverter }));
vi.mock('../../services/firestore', () => ({ recordPromptProvenance: m.any }));
vi.mock('../../services/s3', () => ({ uploadBackgroundImage: async () => 'https://cdn/bg.webp', uploadPropReferenceImage: m.any }));

import { useRc3Sheets } from './useRc3Sheets';

const run = {
  id: 'run1',
  brief: { style: 'webtoon style' },
  storyPack: { locations: [{ location_id: 'L_CAFE', facts: '' }] },
  script: { scenes: [{ location_ref: 'L_CAFE', beats: [{ actor_refs: ['C_MINA'] }] }] },
} as unknown as Rc3Run;

const KO = '다낭 시내의 담쟁이 카페. 수아가 커피를 마시던 곳.';
const SET = { en: 'A downtown cafe with ivy, empty tables, deserted.', ko: '담쟁이 카페, 빈 테이블.', mode: 'set', promptVersion: '1.0.0' };
const bg = (extra: Partial<BackgroundDocument> = {}) =>
  ({ id: 'b1', name: 'Cafe', matchedLocationId: 'L_CAFE', angles: [], description: KO, ...extra }) as BackgroundDocument;
const prop = (extra: Partial<PropDocument> = {}) =>
  ({ id: 'p1', name: 'C_MINA', category: 'character', designSheetImageRef: '', ...extra }) as PropDocument;

const fetchMock = vi.fn();
let setAnswers: Array<() => object> = [];
const setCalls = () => fetchMock.mock.calls.filter((c) => c[0] === '/api/rc3-background-set');
const imageCalls = () => fetchMock.mock.calls.filter((c) => c[0] === '/api/bg/orchestrator/submit');
const ok = (body: object) => ({ ok: true, status: 200, json: async () => body });

beforeEach(() => {
  vi.clearAllMocks();
  rc3Config.value = { backgroundSetText: true };
  setAnswers = [];
  vi.stubGlobal('fetch', fetchMock);
  fetchMock.mockImplementation(async (url: string) => {
    if (url === '/api/rc3-background-set') return ok((setAnswers.shift() ?? (() => SET))());
    return ok({ jobId: 'bj1' });
  });
  m.getProps.mockResolvedValue([]);
  m.getBackgrounds.mockResolvedValue([bg()]);
  m.getIdConverter.mockResolvedValue(null);
  m.translate.mockImplementation(async (value: string) => ({ finalValue: `EN(${value})`, sourceKo: value, translated: true }));
  m.applyBackgroundSheetDraw.mockImplementation(async (_p: string, _b: string, d: { imageRef: string; prompt: string; drawnAt: number }) => ({
    imageRef: d.imageRef, prompt: d.prompt, promptSourceKo: null, promptBasis: null, sheetDrawnAt: d.drawnAt,
    currentDraw: null, history: [],
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function mount() {
  const hook = renderHook(() => useRc3Sheets('proj1', run));
  await waitFor(() => expect(hook.result.current.rows.length).toBeGreaterThan(0));
  return hook;
}
const bgRow = (hook: Awaited<ReturnType<typeof mount>>) => hook.result.current.rows.find((r) => r.kind === 'background')!;
const sentPrompt = () => JSON.parse(imageCalls()[0][1].body as string).prompt as string;

describe('background set text (#1121)', () => {
  it('R6: a Korean description gets the set copy, written and patched with its mode and Korean; no translation', async () => {
    const hook = await mount();
    await act(() => hook.result.current.draw(bgRow(hook)));
    expect(setCalls()).toHaveLength(1);
    expect(JSON.parse(setCalls()[0][1].body as string)).toEqual({ projectId: 'proj1', description: KO });
    expect(m.writeDescriptionEn).toHaveBeenCalledWith('proj1', 'background', 'b1', {
      text: SET.en, basis: KO, mode: 'set:v1', setKo: SET.ko,
    });
    expect(m.translate).not.toHaveBeenCalled();
    expect(bgRow(hook)).toMatchObject({ descriptionEn: SET.en, descriptionEnBasis: KO, descriptionEnMode: 'set:v1', descriptionSetKo: SET.ko });
    expect(sentPrompt()).toContain(SET.en);
    expect(sentPrompt()).not.toContain('수아');
  });

  it('R7: an English description calls the set route too', async () => {
    m.getBackgrounds.mockResolvedValue([bg({ description: 'A cafe where Suah drank coffee.' })]);
    const hook = await mount();
    await act(() => hook.result.current.draw(bgRow(hook)));
    expect(setCalls()).toHaveLength(1);
    expect(sentPrompt()).toContain(SET.en);
  });

  it('R8: a fallback translates, writes mode literal, and the set route is tried again at every draw', async () => {
    setAnswers = [() => ({ fallback: 'character_name' }), () => ({ fallback: 'character_name' }), () => ({ fallback: 'character_name' })];
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    const hook = await mount();
    await act(() => hook.result.current.draw(bgRow(hook)));
    expect(m.translate).toHaveBeenCalledTimes(1);
    expect(m.writeDescriptionEn).toHaveBeenLastCalledWith('proj1', 'background', 'b1', { text: `EN(${KO})`, basis: KO, mode: 'literal' });
    expect(bgRow(hook)).toMatchObject({ descriptionEnMode: 'literal', descriptionSetKo: null });
    expect(sentPrompt()).toContain(`EN(${KO})`);
    await act(() => hook.result.current.draw(bgRow(hook)));
    await act(() => hook.result.current.draw(bgRow(hook)));
    expect(setCalls()).toHaveLength(3);
    expect(imageCalls()).toHaveLength(3);
  });

  it('R8: a network error and a non-OK answer fall back too, and the draw goes ahead', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    fetchMock.mockImplementation(async (url: string) => {
      if (url === '/api/rc3-background-set') throw new Error('offline');
      return ok({ jobId: 'bj1' });
    });
    const hook = await mount();
    await act(() => hook.result.current.draw(bgRow(hook)));
    expect(m.writeDescriptionEn).toHaveBeenLastCalledWith('proj1', 'background', 'b1', expect.objectContaining({ mode: 'literal' }));
    expect(imageCalls()).toHaveLength(1);
  });

  it('R9: a literal copy with a matching basis is rewritten as a set; a current set copy is left alone', async () => {
    m.getBackgrounds.mockResolvedValue([bg({ descriptionEn: 'old literal', descriptionEnBasis: KO, descriptionEnMode: 'literal' })]);
    const hook = await mount();
    await act(() => hook.result.current.draw(bgRow(hook)));
    expect(setCalls()).toHaveLength(1);
    await act(() => hook.result.current.draw(bgRow(hook)));
    expect(setCalls()).toHaveLength(1);
  });

  it('R9: a copy with no mode (made before the switch) is rewritten too', async () => {
    m.getBackgrounds.mockResolvedValue([bg({ descriptionEn: 'old literal', descriptionEnBasis: KO })]);
    const hook = await mount();
    await act(() => hook.result.current.draw(bgRow(hook)));
    expect(setCalls()).toHaveLength(1);
  });

  it('R10: characters keep today\'s path: translate, no set route, no mode in the write', async () => {
    m.getProps.mockResolvedValue([prop({ description: '붉은 머리 소녀' })]);
    const hook = await mount();
    const row = hook.result.current.rows.find((r) => r.kind === 'character')!;
    await act(() => hook.result.current.draw(row));
    expect(setCalls()).toHaveLength(0);
    expect(m.writeDescriptionEn).toHaveBeenCalledWith('proj1', 'character', 'p1', { text: 'EN(붉은 머리 소녀)', basis: '붉은 머리 소녀' });
  });

  it('R11: a hand-edited prompt is sent as written and never calls the set route at a draw', async () => {
    m.getBackgrounds.mockResolvedValue([
      bg({ angles: [{ angle: 'medium', imageRef: '', prompt: 'An empty rainy cafe.', promptBasis: KO }] as BackgroundDocument['angles'] }),
    ]);
    const hook = await mount();
    await act(() => hook.result.current.draw(bgRow(hook)));
    expect(setCalls()).toHaveLength(0);
    expect(sentPrompt()).toBe('An empty rainy cafe.');
  });

  it('a description save makes the set copy', async () => {
    const hook = await mount();
    await act(() => hook.result.current.saveDescription(bgRow(hook), 'A beach pub with ivy.'));
    await waitFor(() => expect(setCalls()).toHaveLength(1));
    await waitFor(() =>
      expect(m.writeDescriptionEn).toHaveBeenCalledWith('proj1', 'background', 'b1', { text: SET.en, basis: 'A beach pub with ivy.', mode: 'set:v1', setKo: SET.ko })
    );
  });

  it('R12a: with the switch off, a set copy is not drawn from and the next draw writes a literal copy', async () => {
    rc3Config.value = { backgroundSetText: false };
    m.getBackgrounds.mockResolvedValue([bg({ descriptionEn: SET.en, descriptionEnBasis: KO, descriptionEnMode: 'set:v1', descriptionSetKo: SET.ko })]);
    const hook = await mount();
    await act(() => hook.result.current.draw(bgRow(hook)));
    expect(setCalls()).toHaveLength(0);
    expect(m.writeDescriptionEn).toHaveBeenCalledWith('proj1', 'background', 'b1', { text: `EN(${KO})`, basis: KO, mode: 'literal' });
    expect(sentPrompt()).toContain(`EN(${KO})`);
    expect(sentPrompt()).not.toContain(SET.en);
  });

  it('R12a: with the switch off, a row with no mode is as today (no mode written)', async () => {
    rc3Config.value = null;
    const hook = await mount();
    await act(() => hook.result.current.draw(bgRow(hook)));
    expect(setCalls()).toHaveLength(0);
    expect(m.writeDescriptionEn).toHaveBeenCalledWith('proj1', 'background', 'b1', { text: `EN(${KO})`, basis: KO });
  });
});
