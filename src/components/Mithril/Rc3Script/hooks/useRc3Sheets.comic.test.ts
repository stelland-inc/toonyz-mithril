// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { translate } from '@/lib/i18n';
import { setPaidConfirmer } from '@/lib/paid/paidGuard';
import type { Rc3Run } from '../../services/firestore/types';
import type { ComicPanelsState } from './useComicPanels';
import { useRc3Sheets } from './useRc3Sheets';

const m = vi.hoisted(() => ({
  getProps: vi.fn(), updateProp: vi.fn(), upload: vi.fn(), crop: vi.fn(), pending: vi.fn(), glossary: vi.fn(),
}));
const project = vi.hoisted(() => ({ currentProject: { styleId: null, guidedSettings: null } }));
vi.mock('@/contexts/ProjectContext', () => ({ useProject: () => project }));
vi.mock('../../MithrilContext', () => ({ useMithril: () => ({ customApiKey: '', pipelineSettings: {} }) }));
vi.mock('@/lib/rc3/useRc3Config', () => ({ useRc3Config: () => null }));
vi.mock('../../services/firestore/jobQueue', () => ({
  subscribeToProjectPropDesignJobs: () => () => {}, subscribeToProjectBgJobs: () => () => {},
}));
vi.mock('../../services/firestore/propDesigner', () => ({ getProps: m.getProps, saveProp: vi.fn(), updateProp: m.updateProp }));
vi.mock('../../services/firestore/bgSheet', () => ({ getBackgrounds: async () => [] }));
vi.mock('../../services/firestore/idConverter', () => ({ getIdConverter: m.glossary }));
vi.mock('../../services/firestore/rc3Sheets', () => ({ markPropSheetDrawPending: m.pending, writeDescriptionEn: vi.fn() }));
vi.mock('../../services/firestore', () => ({ recordPromptProvenance: vi.fn() }));
vi.mock('../../services/s3', () => ({ uploadPropReferenceImage: m.upload, uploadBackgroundImage: vi.fn() }));
vi.mock('../../ImageToVideo/CharacterDesigner/useCharacterRoster', () => ({ cropPanelFromSource: m.crop }));
vi.mock('../../hooks/useTranslateOnSave', () => ({ useTranslateOnSave: () => ({ save: vi.fn() }) }));

const run = {
  id: 'r',
  script: { scenes: [{ beats: [{ actor_refs: ['C_A'], source_refs: ['P0001'] }] }] },
} as unknown as Rc3Run;
const panel = { pageId: 'pg', pageImageUrl: 'page.png', box: [0, 0, 500, 500], characterIds: ['R1'], sfx: [] };
const ready = (description = 'red jacket with white straps'): ComicPanelsState => ({
  status: 'ready', panels: [panel], roster: [{ id: 'R1', name: '아론', description, referencePageId: 'pg', referenceBox: [] }],
});
const prop = (extra: object = {}) => ({ id: 'd', name: 'C_A', category: 'character', description: 'black hair', ...extra });
const submit = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  setPaidConfirmer(async () => true);
  m.glossary.mockResolvedValue({ glossary: [{ name: '아론', variants: [{ id: 'C_A', description: 'black hair' }] }] });
  m.getProps.mockResolvedValue([prop()]);
  m.updateProp.mockResolvedValue(undefined);
  m.upload.mockResolvedValue('https://s3/panel.jpg');
  m.crop.mockResolvedValue('data:image/jpeg;base64,AA');
  submit.mockResolvedValue({ ok: true, json: async () => ({ jobId: 'j' }) });
  vi.stubGlobal('fetch', submit);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const mount = async (comic: ComicPanelsState) => {
  const view = renderHook(() => useRc3Sheets('p', run, comic));
  await waitFor(() => expect(view.result.current.rows).toHaveLength(1));
  return view;
};
const draw = async (view: Awaited<ReturnType<typeof mount>>) => {
  await act(() => view.result.current.draw(view.result.current.rows[0]));
  return view.result.current.states['character:C_A'];
};
const sent = () => JSON.parse(submit.mock.calls.find(([url]) => String(url).includes('prop-design'))![1].body);
const pickSaves = () => m.updateProp.mock.calls.filter(([, , patch]) => 'comicPanels' in patch);

describe('drawing from panels (E9, P2)', () => {
  const comic = ready();

  it('cuts, stores and saves the picks, then draws from them', async () => {
    const view = await mount(comic);
    await draw(view);
    const saved = [{ pageId: 'pg', box: panel.box, url: 'https://s3/panel.jpg' }];
    expect(pickSaves()).toEqual([['p', 'd', { comicPanels: saved }]]);
    expect(sent()).toMatchObject({ identityAnchorImages: ['https://s3/panel.jpg'], fromPanels: true });
    expect(sent().prompt).toContain('panels of the original webtoon showing 아론');
    expect(m.pending.mock.calls[0][2]).toMatchObject({ references: [], panels: ['https://s3/panel.jpg'] });
  });

  it.each([
    ['crop', () => m.crop.mockRejectedValue(new Error('cors'))],
    ['save', () => m.updateProp.mockImplementation(async (_p, _d, patch) => {
      if ('comicPanels' in patch) throw new Error('offline');
    })],
  ])('draws nothing when the %s fails', async (_what, breakIt) => {
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    breakIt();
    const view = await mount(comic);
    expect(await draw(view)).toMatchObject({ status: 'failed', error: translate('rc3_comic_panels_save_failed', 'ko') });
    expect(submit).not.toHaveBeenCalled();
  });

  it('draws nothing while the panels could not be read', async () => {
    const view = await mount({ status: 'failed' });
    expect(await draw(view)).toMatchObject({ error: translate('rc3_comic_panels_read_failed', 'ko') });
    expect(submit).not.toHaveBeenCalled();
  });

  it('sends saved picks as they are, and nothing for picks all removed', async () => {
    m.getProps.mockResolvedValue([prop({ comicPanels: [{ pageId: 'pg', box: panel.box, url: 'https://s3/kept.jpg' }] })]);
    await draw(await mount({ status: 'failed' }));
    expect(sent().identityAnchorImages).toEqual(['https://s3/kept.jpg']);
    expect(m.upload).not.toHaveBeenCalled();
    cleanup();
    submit.mockClear();
    m.getProps.mockResolvedValue([prop({ comicPanels: [] })]);
    await draw(await mount(comic));
    expect(sent()).not.toHaveProperty('fromPanels');
    expect(sent()).not.toHaveProperty('identityAnchorImages');
  });

  it('leaves a novel as before', async () => {
    await draw(await mount({ status: 'off' }));
    expect(sent()).not.toHaveProperty('fromPanels');
    expect(pickSaves()).toEqual([]);
  });
});

describe('the description (E13)', () => {
  const described = () => m.updateProp.mock.calls.filter(([, , patch]) => 'description' in patch).map(([, , p]) => p.description);

  it("starts an untouched one from the roster's", async () => {
    const comic = ready();
    const view = await mount(comic);
    await waitFor(() => expect(view.result.current.rows[0].description).toBe('red jacket with white straps'));
    expect(described()).toEqual(['red jacket with white straps']);
  });

  it.each([
    ['an edited one', prop({ description: 'my own words' })],
    ['an unmatched character', prop({ comicRosterId: '' })],
  ])('leaves %s', async (_what, doc) => {
    m.getProps.mockResolvedValue([doc]);
    const comic = ready();
    await mount(comic);
    expect(described()).toEqual([]);
  });
});
