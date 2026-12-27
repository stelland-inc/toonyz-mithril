// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import { installFakeIntersectionObserver } from '../components/fakeIntersectionObserver';
import { SheetEditArea } from '../components/SheetEditArea';
import { rc3NextDrawing } from '../utils/nextDrawing';
import type { Rc3SheetRow } from '../utils/sheets';

/** #1071: Draw new, the no-style hint, and the box showing all of the prompt a draw sends. */

const page = vi.hoisted(() => ({
  rows: [] as unknown[],
  config: null as Record<string, unknown> | null,
  styleText: '',
  edit: null as unknown,
  styleImages: [] as string[],
  draw: vi.fn(async () => {}),
}));
vi.mock('@/lib/rc3/useRc3Config', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  useRc3Config: () => page.config,
  useRc3ProjectConfig: () => page.config,
}));
vi.mock('../hooks/useRc3Identity', () => ({ useRc3Identity: () => ({ list: null, busy: [], error: null }) }));
vi.mock('./useRc3Step', () => ({
  useRc3Step: () => ({
    projectId: 'proj1',
    enabled: true,
    approver: { id: 'u1', name: 'PD' },
    stageIdOf: () => 41,
    goToStage: () => {},
    rc3Selection: { partIndex: null, runId: null, directionId: null, storyboardId: null },
    setRc3Selection: () => {},
  }),
}));
vi.mock('../hooks/useRc3Upstream', () => ({
  useRc3Upstream: () => ({
    runs: [{ id: 'run1' }], run: { id: 'run1' }, runTags: {}, directions: [], direction: null, storyboards: [],
    storyboard: null, frames: [],
  }),
}));
vi.mock('../hooks/useRc3Sheets', () => ({
  MAX_REFERENCES: 4,
  rowKey: (r: { kind: string; id: string }) => `${r.kind}:${r.id}`,
  useRc3Sheets: () => ({
    rows: page.rows,
    loading: false,
    creating: false,
    error: null,
    states: {},
    styleText: page.styleText,
    draw: page.draw,
    defaultPrompt: () => 'default prompt',
    nextDrawing: () => ({
      promptText: 'default prompt', edited: false, prompt: 'default prompt', styleSentence: null, edit: page.edit,
      references: [], anchor: null, identity: { status: 'none' }, notSent: [],
    }),
    unsavedPrompt: () => null,
    restoring: null,
    restoreError: null,
  }),
}));
vi.mock('../hooks/useRc3Glossary', () => ({ useRc3Glossary: () => null }));
vi.mock('../hooks/useRc3Voices', () => ({
  useRc3Voices: () => ({ picks: {}, loaded: true, voiceFor: () => ({ voiceId: 'v', picked: false }), pick: () => {} }),
}));
vi.mock('../hooks/useRc3StyleProfile', () => ({ useRc3StyleProfile: () => ({
  profile: page.styleImages.length > 0 ? { anchors: page.styleImages, styleRules: '', styleKeyword: '', version: 1, updatedAt: { seconds: 1, nanoseconds: 0 } } : null,
  save: async () => {},
}) }));
vi.mock('../hooks/useRc3SeriesAssets', () => ({
  useRc3SeriesAssets: () => ({ assets: null, busy: null, error: null, offerFor: () => null, reuseFor: () => null, referenceFor: () => null, apply: async () => false }),
}));
vi.mock('../hooks/useRc3VoiceProfiles', () => ({ useRc3VoiceProfiles: () => [] }));
vi.mock('../components/VoiceCastPanel', () => ({ VoiceCastPanel: () => null }));

import Rc3SheetsStep from './Rc3SheetsStep';

const sheetRow = (extra: Partial<Rc3SheetRow> = {}) =>
  ({
    kind: 'item', id: 'I_SWORD', label: 'Moon Sword', description: 'a pale blade', glossaryDescription: '', docId: 'p1',
    imageRef: 'https://cdn/current.webp', prompt: null, promptBasis: null, promptSourceKo: null, referenceImageRefs: [],
    sheetDrawnAt: 1, currentDraw: null, history: [], ...extra,
  }) as unknown as Rc3SheetRow;

const wrap = (node: React.ReactNode, lang: 'ko' | 'en') => {
  window.localStorage.setItem('language_override', lang);
  return render(<LanguageProvider>{node}</LanguageProvider>);
};

beforeEach(() => {
  installFakeIntersectionObserver();
  window.localStorage.clear();
  page.rows = [sheetRow()];
  page.config = { sheetEditRedraw: true };
  page.styleText = 'western cartoon';
  page.edit = null;
  page.styleImages = [];
  page.draw.mockClear();
});
afterEach(cleanup);

describe.each(['ko', 'en'] as const)('#1071 sheets step (%s)', (lang) => {
  const drawNew = () => screen.queryByRole('button', { name: translate('rc3_sheets_draw_new', lang) });
  const hint = () => screen.queryByTestId('sheet-no-style-I_SWORD');

  it('offers Draw new only when the next draw is an edit, and it draws fresh', () => {
    wrap(<Rc3SheetsStep />, lang);
    expect(drawNew()).toBeNull();
    cleanup();

    page.edit = { baseUrl: 'https://cdn/current.webp', before: 'a', after: 'b' };
    wrap(<Rc3SheetsStep />, lang);
    fireEvent.click(drawNew()!);
    expect(page.draw).toHaveBeenLastCalledWith(page.rows[0], undefined, { fresh: true });
    // The main button keeps its label and draws as before.
    fireEvent.click(screen.getByRole('button', { name: translate('rc3_sheets_redraw', lang) }));
    expect(page.draw).toHaveBeenLastCalledWith(page.rows[0], undefined);
  });

  it('hints at choosing a style only with no style and no picture, and never blocks Draw', () => {
    page.styleText = '';
    page.rows = [sheetRow({ imageRef: null } as Partial<Rc3SheetRow>)];
    wrap(<Rc3SheetsStep />, lang);
    expect(hint()!.textContent).toBe(translate('rc3_sheets_no_style_hint', lang));
    expect((screen.getByRole('button', { name: translate('rc3_sheets_draw', lang) }) as HTMLButtonElement).disabled).toBe(false);

    for (const change of [
      () => (page.styleText = 'western cartoon'),
      () => (page.rows = [sheetRow()]),
      () => (page.config = { sheetEditRedraw: false }),
      // Style images saved in the panel above set the style too.
      () => (page.styleImages = ['https://cdn/anchor1.webp']),
    ]) {
      cleanup();
      page.styleText = '';
      page.config = { sheetEditRedraw: true };
      page.styleImages = [];
      page.rows = [sheetRow({ imageRef: null } as Partial<Rc3SheetRow>)];
      change();
      wrap(<Rc3SheetsStep />, lang);
      expect(hint()).toBeNull();
    }
  });

  it.each([true, false])('the card has no prompt box; a style notice shows exactly when the style is added (switch %s)', (editRedraw) => {
    const row = sheetRow({ prompt: 'My own instructions.', promptBasis: 'basis' } as Partial<Rc3SheetRow>);
    const next = () =>
      rc3NextDrawing(row, {
        defaultPrompt: () => 'default prompt', identityAssets: false, identityList: null, baseNames: {},
        maxReferences: 4, editRedraw, style: 'western cartoon',
      });
    const actions = { defaultPrompt: () => 'default prompt', nextDrawing: next, styleText: 'western cartoon' };
    wrap(<SheetEditArea row={row} actions={actions as never} />, lang);
    fireEvent.click(screen.getByRole('button', { name: translate('rc3_sheets_edit', lang) }));

    expect(screen.queryByRole('textbox', { name: translate('rc3_sheets_description', lang) })).not.toBeNull();
    expect(screen.getAllByRole('textbox')).toHaveLength(1);
    expect(screen.queryByTestId('sheet-style-sentence-I_SWORD')).toBeNull();
    const notice = screen.queryByTestId('sheet-style-notice-I_SWORD');
    expect(Boolean(notice)).toBe(editRedraw);
    if (notice) expect(notice.textContent).toBe(translate('rc3_sheets_style_notice', lang));
    expect(Boolean(next().styleSentence)).toBe(editRedraw);
    // The edited prompt is still the one sent: the in-use note and the way back.
    expect(screen.getByTestId('sheet-prompt-in-use-I_SWORD').textContent).toContain(translate('rc3_sheets_prompt_in_use', lang).slice(0, 8));
  });

  // #1097 D7: the notice says the style is in what is sent. A default prompt ends with it already, so the draw adds no
  // sentence and the notice still shows; this is the ordinary row, which the case above doesn't cover.
  it.each([true, false])('an unedited row whose prompt already carries the style shows the style notice (switch %s)', (editRedraw) => {
    const row = sheetRow();
    const next = () =>
      rc3NextDrawing(row, {
        defaultPrompt: () => 'Sheet of a pale blade. Style: western cartoon', identityAssets: false, identityList: null,
        baseNames: {}, maxReferences: 4, editRedraw, style: 'western cartoon',
      });
    expect(next().styleSentence).toBeNull();
    const actions = { defaultPrompt: () => 'unused', nextDrawing: next, styleText: 'western cartoon' };
    wrap(<SheetEditArea row={row} actions={actions as never} />, lang);
    fireEvent.click(screen.getByRole('button', { name: translate('rc3_sheets_edit', lang) }));
    expect(screen.getByTestId('sheet-style-notice-I_SWORD').textContent).toBe(translate('rc3_sheets_style_notice', lang));
  });

  it('a place shows the style notice when its prompt carries the style, and none without a style', () => {
    const place = sheetRow({ kind: 'background', id: 'L_HALL', label: 'Hall' } as Partial<Rc3SheetRow>);
    const actions = (styleText: string) => ({
      defaultPrompt: () => `${styleText}. Background art. a pale hall. Art style: ${styleText}.`,
      nextDrawing: () => { throw new Error('a place has no next drawing'); },
      styleText,
    });
    wrap(<SheetEditArea row={place} actions={actions('western cartoon') as never} />, lang);
    fireEvent.click(screen.getByRole('button', { name: translate('rc3_sheets_edit', lang) }));
    expect(screen.getByTestId('sheet-style-notice-L_HALL').textContent).toBe(translate('rc3_sheets_style_notice', lang));

    cleanup();
    wrap(<SheetEditArea row={place} actions={actions('') as never} />, lang);
    fireEvent.click(screen.getByRole('button', { name: translate('rc3_sheets_edit', lang) }));
    expect(screen.queryByTestId('sheet-style-notice-L_HALL')).toBeNull();
  });
});
