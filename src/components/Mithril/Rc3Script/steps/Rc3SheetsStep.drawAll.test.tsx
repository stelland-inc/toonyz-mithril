// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3SeriesSheetOffer, Rc3SeriesSheetReference } from '@/lib/rc3/rc3SeriesAssets';
import { installFakeIntersectionObserver } from '../components/fakeIntersectionObserver';
import type { Rc3SheetRow } from '../utils/sheets';

/**
 * #1182: the Draw all button, its confirmation and the line beside it (spec D11–D13, R12, R13, R15); the outside badge
 * and count; and the card's failure message over a picture.
 */

const page = vi.hoisted(() => ({
  config: { shotSpec: true } as Record<string, unknown>,
  rows: [] as unknown[],
  states: {} as Record<string, unknown>,
  offers: {} as Record<string, unknown>,
  references: {} as Record<string, unknown>,
  draw: vi.fn(async () => {}),
  apply: vi.fn(async () => true),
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
    states: page.states,
    styleText: 'western cartoon',
    draw: page.draw,
    refresh: async () => {},
    defaultPrompt: () => 'default prompt',
    nextDrawing: () => ({
      promptText: 'default prompt', edited: false, prompt: 'default prompt', styleSentence: null, edit: null,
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
vi.mock('../hooks/useRc3StyleProfile', () => ({ useRc3StyleProfile: () => ({ profile: null, save: async () => {} }) }));
vi.mock('../hooks/useRc3SeriesAssets', () => ({
  useRc3SeriesAssets: () => {
    const offerFor = (id: string) => page.offers[id] ?? null;
    return {
      assets: null,
      busy: null,
      error: null,
      offerFor,
      reuseFor: (id: string) => {
        const offer = offerFor(id) as { source?: string } | null;
        return offer && offer.source !== 'canon' ? offer : null;
      },
      referenceFor: (id: string) => page.references[id] ?? null,
      apply: page.apply,
    };
  },
}));
vi.mock('../hooks/useRc3VoiceProfiles', () => ({ useRc3VoiceProfiles: () => [] }));
vi.mock('../components/VoiceCastPanel', () => ({ VoiceCastPanel: () => null }));

import Rc3SheetsStep from './Rc3SheetsStep';

const row = (kind: Rc3SheetRow['kind'], id: string, label: string, extra: Partial<Rc3SheetRow> = {}) =>
  ({
    kind, id, label, description: '', glossaryDescription: '', docId: `doc-${id}`, imageRef: null, prompt: null,
    promptBasis: null, promptSourceKo: null, referenceImageRefs: [], sheetDrawnAt: null, currentDraw: null, history: [],
    ...extra,
  }) as unknown as Rc3SheetRow;

const offer = (entityId: string, kind: Rc3SeriesSheetOffer['kind'], approved = true): Rc3SeriesSheetOffer => ({
  entityId, entityKey: entityId, kind, fromProjectId: 'ep2', fromEpisode: 2, fromIds: [entityId], docId: `s-${entityId}`,
  imageRef: `https://cdn/series/${entityId}.webp`, approved,
});

const reference = (entityId: string): Rc3SeriesSheetReference => ({
  entityId, fromProjectId: 'ep2', fromEpisode: 2, fromId: `${entityId}_OLD`, docId: `s-${entityId}`,
  imageRef: `https://cdn/series/${entityId}_OLD.webp`, approved: true,
});

/** The sandbox project of the intent (spec R15), its Korean names spelled out: two reuses, one unapproved reuse, one story-pack-only character. */
function sandbox() {
  page.rows = [
    row('character', 'C_ELISA_PRESENT', 'Elisa'),
    row('character', 'C_LEON_PRESENT', 'Leon'),
    row('character', 'C_WILLIAM', 'William', { inScript: false }),
    row('background', 'L_PALACE_2', 'Second Consort Palace'),
  ];
  page.offers = {
    C_ELISA_PRESENT: offer('C_ELISA_PRESENT', 'character'),
    C_LEON_PRESENT: offer('C_LEON_PRESENT', 'character'),
    C_WILLIAM: offer('C_WILLIAM', 'character'),
    L_PALACE_2: offer('L_PALACE_2', 'place', false),
  };
}

const wrap = (lang: 'ko' | 'en') => {
  window.localStorage.setItem('language_override', lang);
  return render(<LanguageProvider><Rc3SheetsStep /></LanguageProvider>);
};

beforeEach(() => {
  installFakeIntersectionObserver();
  window.localStorage.clear();
  page.config = { shotSpec: true };
  page.rows = [];
  page.states = {};
  page.offers = {};
  page.references = {};
  page.draw.mockClear();
  page.apply.mockClear();
});
afterEach(cleanup);

describe.each(['ko', 'en'] as const)('Draw all on the sheets page (#1182, %s)', (lang) => {
  const button = (count: number) =>
    screen.queryByRole('button', { name: interpolate(translate('rc3_sheets_draw_all', lang), { count }) });
  const anyButton = () =>
    screen.queryByRole('button', { name: new RegExp(translate('rc3_sheets_draw_all', lang).split('(')[0].trim()) });
  const line = (key: Parameters<typeof translate>[0], vars: Record<string, string | number>) =>
    interpolate(translate(key, lang), vars);
  const beside = () => screen.getByTestId('draw-all-left-out');

  it('counts reuse + reference + draw on the button, and leaves out what the script does not reach (R12, R15)', () => {
    sandbox();
    wrap(lang);
    expect(button(3)).not.toBeNull();
  });

  it('lists the reuses, the unapproved reuse by episode and the left-out groups, and costs nothing (R15, D12)', async () => {
    sandbox();
    wrap(lang);
    fireEvent.click(button(3)!);
    const details = await screen.findByTestId('draw-all-details');
    const lines = [...details.querySelectorAll(':scope > span')].map((el) => el.textContent);
    expect(lines).toEqual([
      line('rc3_sheets_draw_all_reuse', { names: 'Elisa, Leon' }),
      line('rc3_sheets_draw_all_reuse_unapproved', { episode: '2', names: 'Second Consort Palace' }),
      line('rc3_sheets_draw_all_outside', { names: 'William' }),
    ]);
    expect(within(details).queryByText(translate('rc3_sheets_draw_all_cost', lang))).toBeNull();
    expect(screen.getByText(line('rc3_sheets_draw_all_title', { count: 3 }))).not.toBeNull();
  });

  it('names the reference draws and shows the paid split and cost for them and the plain draws (D12)', async () => {
    page.rows = [row('character', 'C_MINA_CHILD', 'Mina'), row('item', 'I_SWORD', 'Moon Sword')];
    page.references = { C_MINA_CHILD: reference('C_MINA_CHILD') };
    wrap(lang);
    fireEvent.click(button(2)!);
    const details = await screen.findByTestId('draw-all-details');
    expect(details.textContent).toContain(line('rc3_sheets_draw_all_reference', { names: 'Mina' }));
    expect(details.textContent).toContain(line('rc3_sheets_draw_all_split', { characters: 1, places: 0, props: 1 }));
    expect(details.textContent).toContain(translate('rc3_sheets_draw_all_cost', lang));
    expect(details.textContent).not.toContain(line('rc3_sheets_draw_all_reuse', { names: '' }).replace(/:\s*$/, ''));
  });

  it('counts a canon offer as a reference draw, never as a reuse (D4)', async () => {
    page.rows = [row('character', 'C_MINA', 'Mina')];
    page.offers = { C_MINA: { ...offer('C_MINA', 'character'), source: 'canon' } };
    page.references = { C_MINA: reference('C_MINA') };
    wrap(lang);
    fireEvent.click(button(1)!);
    const details = await screen.findByTestId('draw-all-details');
    expect(details.textContent).toContain(line('rc3_sheets_draw_all_reference', { names: 'Mina' }));
    expect(details.textContent).toContain(translate('rc3_sheets_draw_all_cost', lang));
  });

  it('shows the left-out line beside the button, and keeps it when the button is hidden (R12, R13)', () => {
    sandbox();
    wrap(lang);
    expect(beside().textContent).toBe(line('rc3_sheets_draw_all_outside', { names: 'William' }));
    cleanup();

    // Everything the script uses has its picture: no button, the line stays.
    page.rows = [
      row('character', 'C_ELISA_PRESENT', 'Elisa', { imageRef: 'https://cdn/e.webp' }),
      row('character', 'C_WILLIAM', 'William', { inScript: false }),
      row('item', 'I_IDLE', 'Idle cup', { reached: false }),
    ];
    wrap(lang);
    expect(anyButton()).toBeNull();
    expect(beside().textContent).toBe(line('rc3_sheets_draw_all_outside', { names: 'William, Idle cup' }));
  });

  it('shows no button and no line when nothing is left to fill or left out (R12)', () => {
    page.rows = [row('item', 'I_SWORD', 'Moon Sword', { imageRef: 'https://cdn/s.webp' })];
    wrap(lang);
    expect(anyButton()).toBeNull();
    expect(beside().textContent).toBe('');
  });

  it('marks a card outside the script with a badge, and only that card (D7)', () => {
    sandbox();
    wrap(lang);
    expect(screen.getByTestId('row-outside-script-C_WILLIAM').textContent).toBe(translate('rc3_sheets_outside_script', lang));
    expect(screen.getByTestId('row-outside-script-C_WILLIAM').getAttribute('title')).toBe(translate('rc3_sheets_outside_script_hint', lang));
    expect(screen.queryByTestId('row-outside-script-C_ELISA_PRESENT')).toBeNull();
  });

  it('counts only what the script uses as drawn, and the rest apart (D7)', () => {
    sandbox();
    wrap(lang);
    const outside = (n: number) => ` · ${line('rc3_sheets_drawn_outside', { n })}`;
    expect(screen.getByTestId('sheets-drawn-count').textContent).toBe(line('rc3_sheets_drawn_count', { drawn: 0, total: 3 }) + outside(1));
    cleanup();

    // Every entry the script uses is drawn: the count is complete, though the story-pack and idle entries are not.
    page.rows = [
      row('character', 'C_ELISA_PRESENT', 'Elisa', { imageRef: 'https://cdn/e.webp' }),
      row('character', 'C_WILLIAM', 'William', { inScript: false }),
      row('item', 'I_IDLE', 'Idle cup', { reached: false }),
    ];
    wrap(lang);
    expect(screen.getByTestId('sheets-drawn-count').textContent).toBe(line('rc3_sheets_drawn_count', { drawn: 1, total: 1 }) + outside(2));
    cleanup();

    page.rows = [row('item', 'I_SWORD', 'Moon Sword', { imageRef: 'https://cdn/s.webp' })];
    wrap(lang);
    expect(screen.getByTestId('sheets-drawn-count').textContent).toBe(line('rc3_sheets_drawn_count', { drawn: 1, total: 1 }));
  });

  it('starts nothing until confirmed, and cancel applies and draws nothing (R8)', async () => {
    sandbox();
    wrap(lang);
    fireEvent.click(button(3)!);
    await screen.findByTestId('draw-all-details');
    fireEvent.click(screen.getByRole('button', { name: translate('cancel', lang) }));
    expect(page.apply).not.toHaveBeenCalled();
    expect(page.draw).not.toHaveBeenCalled();
  });
});

describe.each(['ko', 'en'] as const)('the card failure message (#1182, %s)', (lang) => {
  const reason = (l: typeof lang) => translate('error_provider_quota', l);
  const message = () => screen.getByTestId('sheet-failed-I_SWORD');

  it('says Failed on a card with no picture, as before', () => {
    page.rows = [row('item', 'I_SWORD', 'Moon Sword')];
    page.states = { 'item:I_SWORD': { status: 'failed', error: 'provider_quota' } };
    wrap(lang);
    const text = message().textContent!;
    expect(text.startsWith(`${translate('rc3_sheets_failed', lang)}: `)).toBe(true);
    expect(text).toContain(reason(lang));
    expect(text).not.toContain(translate('rc3_sheets_earlier_picture_kept', lang));
  });

  it('says the last attempt failed and the picture is the earlier one, after a picture', () => {
    page.rows = [row('item', 'I_SWORD', 'Moon Sword', { imageRef: 'https://cdn/s.webp' })];
    page.states = { 'item:I_SWORD': { status: 'failed', error: 'provider_quota', overPicture: true } };
    wrap(lang);
    const text = message().textContent!;
    expect(text.startsWith(`${translate('rc3_sheets_last_attempt_failed', lang)}: `)).toBe(true);
    expect(text).toContain(reason(lang));
    expect(text.endsWith(` ${translate('rc3_sheets_earlier_picture_kept', lang)}`)).toBe(true);
  });
});

it('keeps one drawing style box when something above it opens and closes (#1200)', async () => {
  sandbox();
  page.config = { shotSpec: true, imageModels: { default: 'seedream', seedream: true, frameUsd: {} } };
  wrap('en');
  for (let i = 0; i < 2; i += 1) {
    fireEvent.click(screen.getByRole('button', { name: interpolate(translate('rc3_sheets_draw_all', 'en'), { count: 3 }) }));
    fireEvent.click(await screen.findByRole('button', { name: translate('cancel', 'en') }));
  }
  expect(screen.getAllByLabelText(translate('rc3_sheets_art_style', 'en'))).toHaveLength(1);
  expect(screen.getAllByLabelText(translate('rc3_image_model', 'en'))).toHaveLength(1);
});
