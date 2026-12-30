// @vitest-environment jsdom
/** #1209 part 3: places drawn from the comic's panels, and the webtoon's style. */
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { findPersonAssoc } from '@/lib/ai/personExclusion';
import { placeText } from '@/lib/ai/placeLines';
import { translate } from '@/lib/i18n';
import { setPaidConfirmer } from '@/lib/paid/paidGuard';
import cases from '../../../../../mithril-backend/tests/fixtures/place_text_comic_cases.json';
import { COMIC_STYLE_TEXT, stylePicks } from '../../Comic/comicPanels';
import type { Rc3Run } from '../../services/firestore/types';
import { ComicPanels } from '../components/ComicPanels';
import { useComicStyle } from './useComicStyle';
import { placeNextDrawing, type ComicPanelsState } from './useComicPanels';
import { useRc3Sheets } from './useRc3Sheets';

const m = vi.hoisted(() => ({
  getBackgrounds: vi.fn(), updateBackground: vi.fn(), upload: vi.fn(), propUpload: vi.fn(), crop: vi.fn(), pending: vi.fn(),
  profile: vi.fn(), styleState: vi.fn(), saveStyle: vi.fn(),
}));
const project = vi.hoisted(() => ({ currentProject: { styleId: null, guidedSettings: null } }));
vi.mock('@/contexts/LanguageContext', () => ({ useLanguage: () => ({ t: (key: string) => key }) }));
vi.mock('@/contexts/ProjectContext', () => ({ useProject: () => project }));
vi.mock('../../MithrilContext', () => ({ useMithril: () => ({ customApiKey: '', pipelineSettings: {} }) }));
vi.mock('@/lib/rc3/useRc3Config', () => ({ useRc3Config: () => null }));
vi.mock('../../services/firestore/jobQueue', () => ({
  subscribeToProjectPropDesignJobs: () => () => {}, subscribeToProjectBgJobs: () => () => {},
}));
vi.mock('../../services/firestore/propDesigner', () => ({
  getProps: async () => [], saveProp: vi.fn(), updateProp: vi.fn(), getStyleProfile: m.profile,
  getComicStyleState: m.styleState, saveComicStyle: m.saveStyle,
}));
vi.mock('../../services/firestore/bgSheet', () => ({
  getBackgrounds: m.getBackgrounds, updateBackground: m.updateBackground, saveBackground: vi.fn(),
  updateBackgroundAnglePrompts: vi.fn(),
}));
vi.mock('../../services/firestore/idConverter', () => ({ getIdConverter: async () => null }));
vi.mock('../../services/firestore/rc3Sheets', () => ({ markBackgroundSheetDrawPending: m.pending, writeDescriptionEn: vi.fn() }));
vi.mock('../../services/firestore', () => ({ recordPromptProvenance: vi.fn() }));
vi.mock('../../services/s3', () => ({ uploadPropReferenceImage: m.propUpload, uploadBackgroundImage: m.upload }));
vi.mock('../../ImageToVideo/CharacterDesigner/useCharacterRoster', () => ({ cropPanelFromSource: m.crop }));
vi.mock('../../hooks/useTranslateOnSave', () => ({ useTranslateOnSave: () => ({ save: vi.fn() }) }));

const run = {
  id: 'r',
  script: { scenes: [{ location_ref: 'L_HALL', beats: [{ actor_refs: [], source_refs: ['P0001', 'P0002'] }] }] },
} as unknown as Rc3Run;
const panel = (pageId: string, characterIds: string[] = [], words = 0) => ({
  pageId, pageImageUrl: `${pageId}.png`, box: [0, 0, 500, 500], characterIds, sfx: [], words,
});
const ready = (...panels: ReturnType<typeof panel>[]): ComicPanelsState => ({ status: 'ready', panels, roster: [] });
const comic = ready(panel('empty'), panel('people', ['R1']));
const hall = (extra: object = {}) => ({ id: 'b', name: 'Hall', matchedLocationId: 'L_HALL', description: 'a hall', angles: [], ...extra });
const submit = vi.fn();
const sent = (path: string) => JSON.parse(submit.mock.calls.find(([url]) => String(url).includes(path))![1].body);

beforeEach(() => {
  vi.clearAllMocks();
  setPaidConfirmer(async () => true);
  m.getBackgrounds.mockResolvedValue([hall()]);
  m.updateBackground.mockResolvedValue(undefined);
  m.upload.mockResolvedValue('https://s3/panel.jpg');
  m.propUpload.mockResolvedValue('https://cdn/style.jpg');
  m.crop.mockResolvedValue('data:image/jpeg;base64,AA');
  m.profile.mockResolvedValue({ anchors: ['https://s3/style.png', 'https://s3/other.png'] });
  submit.mockResolvedValue({ ok: true, json: async () => ({ jobId: 'j' }) });
  vi.stubGlobal('fetch', submit);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const draw = async (state: ComicPanelsState) => {
  const view = renderHook(() => useRc3Sheets('p', run, state));
  await waitFor(() => expect(view.result.current.rows).toHaveLength(1));
  await act(() => view.result.current.draw(view.result.current.rows[0]));
  return view.result.current.states['background:L_HALL'];
};

describe('drawing a place', () => {
  it('cuts, stores and saves the empty panel under its own name, then draws from it without a style image', async () => {
    await draw(comic);
    const url = 'https://s3/panel.jpg';
    expect(m.upload.mock.calls[0][2]).toMatch(/^panel-/);
    expect(m.updateBackground).toHaveBeenCalledWith('p', 'b', { comicPanels: [{ pageId: 'empty', box: [0, 0, 500, 500], url }] });
    expect(sent('/api/bg/')).toMatchObject({ panelUrls: [url] });
    expect(sent('/api/bg/')).not.toHaveProperty('styleUrl');
    expect(m.pending.mock.calls[0][2]).toMatchObject({ panels: [url] });
  });

  it('sends the first style image when the place has no empty panel', async () => {
    await draw(ready(panel('people', ['R1'])));
    expect(sent('/api/bg/')).toMatchObject({ styleUrl: 'https://s3/style.png' });
    expect(sent('/api/bg/')).not.toHaveProperty('panelUrls');
    expect(m.pending.mock.calls[0][2]).toMatchObject({ styleImage: 'https://s3/style.png' });
  });

  it('draws nothing when a panel cannot be cut', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    m.crop.mockRejectedValue(new Error('cors'));
    expect(await draw(comic)).toMatchObject({ status: 'failed', error: translate('rc3_comic_panels_save_failed', 'ko') });
    expect(submit).not.toHaveBeenCalled();
  });

  it('leaves a novel as before', async () => {
    await draw({ status: 'off' });
    expect(sent('/api/bg/')).not.toHaveProperty('panelUrls');
    expect(sent('/api/bg/')).not.toHaveProperty('styleUrl');
    expect(m.profile).not.toHaveBeenCalled();
  });
});

describe('the place card', () => {
  const row = { kind: 'background', id: 'L_HALL', label: 'Hall', docId: 'b', imageRef: null, referenceImageRefs: [], currentDraw: null } as never;
  const scenes = run.script!.scenes as never;
  const actions = { saveComicPicks: vi.fn(), saveComicMatch: vi.fn() };
  const show = (state: ComicPanelsState) =>
    render(<ComicPanels row={row} comic={state} scenes={scenes} next={placeNextDrawing(row, state, scenes)} fromRecord={false} disabled={false} actions={actions} />);

  it('asks for no match, and says when a panel has people', () => {
    show(comic);
    expect(screen.queryByText('rc3_comic_panels_who')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'rc3_comic_panels_change' }));
    expect(screen.getAllByText('rc3_comic_panels_people')).toHaveLength(1);
    fireEvent.click(screen.getAllByRole('checkbox')[2]);
    fireEvent.click(screen.getByRole('button', { name: 'rc3_comic_panels_use' }));
    expect(actions.saveComicPicks.mock.calls[0][1].map((p: { pageId: string }) => p.pageId)).toEqual(['empty', 'people']);
  });

  it.each([['only panels with people', ready(panel('people', ['R1']))], ['no panel', ready()]])(
    'says it is drawn from the text with %s',
    (_what, state) => {
      show(state);
      expect(screen.getByText('rc3_comic_panels_none')).toBeTruthy();
    },
  );
});

describe('the webtoon style', () => {
  const save = vi.fn();
  const saved = vi.fn();
  const styled = ready(panel('a', ['R1']), panel('a', ['R1']), panel('b', ['R1']), panel('c', ['R1'], 5), panel('d'));
  const use = (extra: Partial<Parameters<typeof useComicStyle>[0]> = {}, id = 'p') =>
    renderHook(() => useComicStyle({
      projectId: id, comic: styled, settingsLoaded: true, chosen: '', brief: '', saveArtStyle: save, onSaved: saved, ...extra,
    }));

  beforeEach(() => {
    m.styleState.mockResolvedValue({ done: false, hasImages: false });
    m.saveStyle.mockImplementation(async (_p, anchors: string[]) => anchors.length > 0);
  });

  it('picks panels with a character and no words, one per page', () => {
    expect(styled.status === 'ready' && stylePicks(styled.panels).map((p) => p.pageId)).toEqual(['a', 'b']);
  });

  it('is saved on the first visit, images and text', async () => {
    use();
    await waitFor(() => expect(saved).toHaveBeenCalled());
    expect(m.saveStyle).toHaveBeenCalledWith('p', ['https://cdn/style.jpg', 'https://cdn/style.jpg'], COMIC_STYLE_TEXT, false);
    expect(save).toHaveBeenCalledWith(COMIC_STYLE_TEXT);
  });

  it('leaves a style chosen while the panels are stored', async () => {
    let stored = (_url: string) => {};
    m.propUpload.mockReturnValue(new Promise<string>((resolve) => { stored = resolve; }));
    const props = { projectId: 'p', comic: styled, settingsLoaded: true, chosen: '', brief: '', saveArtStyle: save, onSaved: saved };
    const view = renderHook((p: typeof props) => useComicStyle(p), { initialProps: props });
    await waitFor(() => expect(m.propUpload).toHaveBeenCalledTimes(2));
    view.rerender({ ...props, chosen: 'noir' });
    await act(async () => stored('https://cdn/style.jpg'));
    await waitFor(() => expect(m.saveStyle).toHaveBeenCalledWith('p', [], COMIC_STYLE_TEXT, false));
    expect(save).not.toHaveBeenCalled();
  });

  it("keeps the brief's text", async () => {
    use({ brief: 'soft watercolour' });
    await waitFor(() => expect(saved).toHaveBeenCalled());
    expect(save).not.toHaveBeenCalled();
  });

  it.each([['a chosen style', { chosen: 'noir' }, false], ['style images', {}, true]])(
    'adds nothing over %s',
    async (_what, extra, hasImages) => {
      m.styleState.mockResolvedValue({ done: false, hasImages });
      use(extra);
      await waitFor(() => expect(m.saveStyle).toHaveBeenCalledWith('p', [], COMIC_STYLE_TEXT, false));
      expect(m.crop).not.toHaveBeenCalled();
      expect(save).not.toHaveBeenCalled();
    },
  );

  it('does nothing a second time, or before the settings are read', async () => {
    m.styleState.mockResolvedValue({ done: true, hasImages: false });
    use();
    await waitFor(() => expect(m.styleState).toHaveBeenCalled());
    use({ settingsLoaded: false }, 'q');
    expect(m.styleState).toHaveBeenCalledTimes(1);
    expect(m.saveStyle).not.toHaveBeenCalled();
  });

  it("replaces another style when asked", async () => {
    m.styleState.mockResolvedValue({ done: true, hasImages: true });
    const view = use({ chosen: 'noir' });
    expect(view.result.current.notUsed).toBe(true);
    await act(() => view.result.current.use());
    expect(m.saveStyle).toHaveBeenCalledWith('p', expect.any(Array), COMIC_STYLE_TEXT, true);
    expect(save).toHaveBeenCalledWith(COMIC_STYLE_TEXT);
  });

  it('says when it could not be saved', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    m.crop.mockRejectedValue(new Error('cors'));
    const view = use();
    await waitFor(() => expect(view.result.current.failed).toBe(true));
    expect(m.saveStyle).not.toHaveBeenCalled();
  });
});

describe('the words sent', () => {
  it.each(cases)('are those of the backend: $name', ({ input, expected }) => {
    expect(placeText(input as Parameters<typeof placeText>[0])).toBe(expected);
  });

  it("have a style text that passes the check keeping people out", () => {
    expect(findPersonAssoc(COMIC_STYLE_TEXT)).toBeNull();
  });
});
