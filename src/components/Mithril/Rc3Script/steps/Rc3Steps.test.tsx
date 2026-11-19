// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { FakeIntersectionObserver, installFakeIntersectionObserver } from '../components/fakeIntersectionObserver';
import type { Rc3Direction, Rc3Run, Rc3Storyboard } from '../../services/firestore/types';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const upstream = vi.hoisted(() => ({ value: {} as Record<string, unknown> }));
const enabled = vi.hoisted(() => ({ value: true }));
const goToStage = vi.hoisted(() => vi.fn());
const sheetsMock = vi.hoisted(() => ({
  states: {} as Record<string, unknown>,
  removeAndDraw: vi.fn(),
  saveDescription: vi.fn(),
  savePrompt: vi.fn(),
  rebuildPrompt: vi.fn(),
  addReferences: vi.fn(),
  removeReference: vi.fn(),
}));

vi.mock('./useRc3Step', () => ({
  useRc3Step: () => ({
    projectId: 'proj1',
    enabled: enabled.value,
    approver: { id: 'u1', name: 'PD' },
    stageIdOf: (key: string) => ({ 'rc3-script': 40, 'rc3-sheets': 41, 'rc3-direction': 42, 'rc3-storyboard': 43 })[key],
    goToStage,
    rc3Selection: { partIndex: null, runId: null, directionId: null, storyboardId: null },
    setRc3Selection: vi.fn(),
  }),
}));
vi.mock('../hooks/useRc3Upstream', () => ({ useRc3Upstream: () => upstream.value }));
const sheetRow = {
  description: 'a description',
  glossaryDescription: null,
  prompt: null,
  promptSourceKo: null,
  promptBasis: null,
  referenceImageRefs: [] as string[],
  sheetDrawnAt: null,
  imageRef: null,
  inGlossary: true,
};

vi.mock('../hooks/useRc3Sheets', () => ({
  MAX_REFERENCES: 4,
  rowKey: (r: { kind: string; id: string }) => `${r.kind}:${r.id}`,
  useRc3Sheets: () => ({
    rows: [
      { ...sheetRow, kind: 'character', id: 'C_MINA', label: 'Mina', docId: 'p1', referenceImageRefs: ['https://cdn/r1.webp'] },
      { ...sheetRow, kind: 'background', id: 'L_CAFE', label: 'Cafe', docId: null, inGlossary: false },
      { ...sheetRow, kind: 'item', id: 'I_SWORD', label: 'Moon Sword', docId: 'p2', reached: true },
      { ...sheetRow, kind: 'item', id: 'I_CAKE', label: 'Homemade Cake', docId: null, reached: false },
    ],
    loading: false,
    creating: false,
    error: null,
    styleText: 'webtoon style',
    refresh: vi.fn(),
    createEntries: vi.fn(),
    draw: vi.fn(),
    defaultPrompt: () => 'default prompt',
    ...sheetsMock,
  }),
}));
vi.mock('../hooks/useRc3StyleProfile', () => ({
  useRc3StyleProfile: () => ({ profile: null, save: vi.fn() }),
}));
vi.mock('../components/DirectionSection', () => ({
  DirectionSection: (p: { nested?: boolean; onGoToSheets?: () => void }) => (
    <div data-testid="direction" data-nested={String(p.nested)}>
      <button onClick={p.onGoToSheets}>go-sheets</button>
    </div>
  ),
}));
vi.mock('../components/StoryboardSection', () => ({
  StoryboardSection: (p: { nested?: boolean }) => <div data-testid="storyboard" data-nested={String(p.nested)} />,
}));
vi.mock('../components/VideoSection', () => ({ VideoSection: () => <div data-testid="video" /> }));
vi.mock('../components/VoiceCastPanel', () => ({ VoiceCastPanel: () => <div data-testid="voice-cast" /> }));
// RC4 E2-3: the room review panel fetches its own data; here only where it is mounted matters.
vi.mock('../components/RoomReviewPanel', () => ({
  RoomReviewPanel: (p: { projectId: string; backgroundId: string }) => (
    <div data-testid={`room-review-mock-${p.backgroundId}`} data-project={p.projectId} />
  ),
}));

import Rc3DirectionStep from './Rc3DirectionStep';
import Rc3SheetsStep from './Rc3SheetsStep';
import Rc3StoryboardStep from './Rc3StoryboardStep';
import Rc3VideoStep from './Rc3VideoStep';

const run = { id: 'run00001' } as Rc3Run;
const direction = { id: 'dir00001' } as Rc3Direction;
const storyboard = { id: 'sb000001' } as Rc3Storyboard;
const empty = { runs: [], run: null, runTags: {}, directions: [], direction: null, storyboards: [], storyboard: null, frames: [] };

const wrap = (node: React.ReactNode) => render(<LanguageProvider>{node}</LanguageProvider>);

beforeEach(() => {
  installFakeIntersectionObserver();
  enabled.value = true;
  upstream.value = empty;
});
afterEach(cleanup);

describe('RC3 stepper steps', () => {
  it('direction step: nothing approved shows the script prompt, no section', () => {
    wrap(<Rc3DirectionStep />);
    expect(screen.getByText(t('rc3_step_approve_script_first'))).toBeTruthy();
    expect(screen.queryByTestId('direction')).toBeNull();
  });

  it('direction step: one approved run hosts the section un-nested', () => {
    upstream.value = { ...empty, runs: [run], run };
    wrap(<Rc3DirectionStep />);
    expect(screen.getByTestId('direction').getAttribute('data-nested')).toBe('false');
  });

  it('direction step: the sheets link goes to the rc3-sheets stage (#1025 R7)', () => {
    upstream.value = { ...empty, runs: [run], run };
    wrap(<Rc3DirectionStep />);
    fireEvent.click(screen.getByText('go-sheets'));
    expect(goToStage).toHaveBeenCalledWith(41);
  });

  it('storyboard step: run but no approved direction asks for a direction', () => {
    upstream.value = { ...empty, runs: [run], run };
    wrap(<Rc3StoryboardStep />);
    expect(screen.getByText(t('rc3_step_approve_direction_first'))).toBeTruthy();
    expect(screen.queryByTestId('storyboard')).toBeNull();
  });

  it('storyboard step: approved direction hosts the section un-nested', () => {
    upstream.value = { ...empty, runs: [run], run, directions: [direction], direction };
    wrap(<Rc3StoryboardStep />);
    expect(screen.getByTestId('storyboard').getAttribute('data-nested')).toBe('false');
  });

  it('video step: no approved storyboard asks for one', () => {
    upstream.value = { ...empty, runs: [run], run, directions: [direction], direction };
    wrap(<Rc3VideoStep />);
    expect(screen.getByText(t('rc3_step_approve_storyboard_first'))).toBeTruthy();
    expect(screen.queryByTestId('video')).toBeNull();
  });

  it('video step: approved storyboard shows the video section', () => {
    upstream.value = {
      ...empty,
      runs: [run],
      run,
      directions: [direction],
      direction,
      storyboards: [storyboard],
      storyboard,
    };
    wrap(<Rc3VideoStep />);
    expect(screen.getByTestId('video')).toBeTruthy();
  });

  it('sheets step: nothing approved shows the script prompt only', () => {
    wrap(<Rc3SheetsStep />);
    expect(screen.getByText(t('rc3_step_approve_script_first'))).toBeTruthy();
    expect(screen.queryByText(t('rc3_sheets_create'))).toBeNull();
    expect(screen.queryByText(t('propdesigner_style_profile'))).toBeNull();
  });

  it('sheets step: shows the style profile panel once a run is picked (#1002)', () => {
    upstream.value = { ...empty, runs: [run], run };
    wrap(<Rc3SheetsStep />);
    expect(screen.getByText(t('propdesigner_style_profile'))).toBeTruthy();
  });

  it('sheets step: badges only the rows the glossary has no entry for (#1013)', () => {
    upstream.value = { ...empty, runs: [run], run };
    wrap(<Rc3SheetsStep />);
    const badge = screen.getByTestId('row-glossary-flag-L_CAFE');
    expect(badge.textContent).toBe(t('rc3_sheets_not_in_glossary'));
    expect(badge.getAttribute('title')).toBe(t('rc3_sheets_not_in_glossary_hint'));
    expect(screen.queryByTestId('row-glossary-flag-C_MINA')).toBeNull();
    expect(screen.queryByTestId('row-glossary-flag-I_SWORD')).toBeNull();
  });

  it('sheets step: lists rows and the drawn count, and enables Draw only with an entry', () => {
    upstream.value = { ...empty, runs: [run], run };
    wrap(<Rc3SheetsStep />);
    expect(screen.getByText('Mina')).toBeTruthy();
    expect(screen.getByText('Cafe')).toBeTruthy();
    expect(screen.getAllByText(t('rc3_sheets_no_entry'))).toHaveLength(2);
    expect(screen.getByText(interpolate(t('rc3_sheets_drawn_count'), { drawn: 0, total: 4 }))).toBeTruthy();
    const draws = screen.getAllByText(t('rc3_sheets_draw')).map((el) => el.closest('button') as HTMLButtonElement);
    expect(draws.map((b) => b.disabled)).toEqual([false, true, false, true]);
    expect(screen.getByText(t('rc3_sheets_items'))).toBeTruthy();
    expect(screen.getByText('Moon Sword')).toBeTruthy();
    // an item no paragraph tags is listed like any other, with no badge
    expect(screen.getByText('Homemade Cake')).toBeTruthy();
  });

  describe('sheets step room review (RC4 E2-3)', () => {
    const rowsMock = sheetsMock as Record<string, unknown>;
    afterEach(() => {
      delete rowsMock.rows;
    });

    it('mounts no room review on a background row without a sheet entry', () => {
      upstream.value = { ...empty, runs: [run], run };
      wrap(<Rc3SheetsStep />);
      expect(screen.queryAllByTestId(/^room-review-mock-/)).toHaveLength(0);
    });

    it('mounts one room review on each background row with an entry, and none on character or item rows', () => {
      upstream.value = { ...empty, runs: [run], run };
      rowsMock.rows = [
        { ...sheetRow, kind: 'character', id: 'C_MINA', label: 'Mina', docId: 'charDoc' },
        { ...sheetRow, kind: 'background', id: 'L_CAFE', label: 'Cafe', docId: 'bgDoc1', imageRef: 'https://cdn/cafe.png' },
        { ...sheetRow, kind: 'background', id: 'L_PARK', label: 'Park', docId: 'bgDoc2' },
        { ...sheetRow, kind: 'item', id: 'I_SWORD', label: 'Moon Sword', docId: 'itemDoc' },
      ];
      wrap(<Rc3SheetsStep />);
      const mounted = screen.queryAllByTestId(/^room-review-mock-/).map((el) => el.getAttribute('data-testid'));
      expect(mounted).toEqual(['room-review-mock-bgDoc1', 'room-review-mock-bgDoc2']);
      expect(screen.getByTestId('room-review-mock-bgDoc1').getAttribute('data-project')).toBe('proj1');
      // the rest of the rows is unchanged: names, Draw buttons and the drawn count
      expect(screen.getByText('Cafe')).toBeTruthy();
      expect(screen.getByText('Park')).toBeTruthy();
      expect(screen.getByText(interpolate(t('rc3_sheets_drawn_count'), { drawn: 1, total: 4 }))).toBeTruthy();
    });
  });

  describe('sheets step edit area', () => {
    const open = (n: number) => fireEvent.click(screen.getAllByText(t('rc3_sheets_edit'))[n]);

    beforeEach(() => {
      upstream.value = { ...empty, runs: [run], run };
      sheetsMock.states = {};
      vi.clearAllMocks();
    });

    it('offers references on character and item rows but not on a background row', () => {
      wrap(<Rc3SheetsStep />);
      open(0); // character
      expect(screen.getByText(t('rc3_sheets_references'))).toBeTruthy();
      fireEvent.click(screen.getByText(t('rc3_sheets_edit_close')));
      expect(screen.queryByText(t('rc3_sheets_references'))).toBeNull();
      open(1); // background
      expect(screen.getByLabelText(t('rc3_sheets_description'))).toBeTruthy();
      expect(screen.getByLabelText(t('rc3_sheets_prompt'))).toBeTruthy();
      expect(screen.queryByText(t('rc3_sheets_references'))).toBeNull();
      fireEvent.click(screen.getByText(t('rc3_sheets_edit_close')));
      open(2); // item
      expect(screen.getByText(t('rc3_sheets_references'))).toBeTruthy();
    });

    it('shows the default prompt, saves a description on blur, and only when it changed', () => {
      wrap(<Rc3SheetsStep />);
      open(0);
      const prompt = screen.getByLabelText(t('rc3_sheets_prompt')) as HTMLTextAreaElement;
      expect(prompt.value).toBe('default prompt');
      const description = screen.getByLabelText(t('rc3_sheets_description')) as HTMLTextAreaElement;
      fireEvent.blur(description);
      expect(sheetsMock.saveDescription).not.toHaveBeenCalled();
      fireEvent.change(description, { target: { value: 'new text' } });
      fireEvent.blur(description);
      expect(sheetsMock.saveDescription).toHaveBeenCalledWith(expect.objectContaining({ id: 'C_MINA' }), 'new text');
      fireEvent.change(prompt, { target: { value: 'my prompt' } });
      fireEvent.blur(prompt);
      expect(sheetsMock.savePrompt).toHaveBeenCalledWith(expect.objectContaining({ id: 'C_MINA' }), 'my prompt');
    });

    it('lists a character reference with its count and removes it', () => {
      wrap(<Rc3SheetsStep />);
      open(0);
      expect(screen.getByText(interpolate(t('rc3_sheets_references_count'), { n: 1, max: 4 }))).toBeTruthy();
      fireEvent.click(screen.getByLabelText(t('rc3_sheets_references_remove')));
      expect(sheetsMock.removeReference).toHaveBeenCalledWith(expect.objectContaining({ id: 'C_MINA' }), 'https://cdn/r1.webp');
    });

    it('uploads chosen files through addReferences', () => {
      wrap(<Rc3SheetsStep />);
      open(0);
      const file = new File(['x'], 'a.png', { type: 'image/png' });
      fireEvent.change(screen.getByTestId('rc3-ref-input-C_MINA'), { target: { files: [file] } });
      expect(sheetsMock.addReferences).toHaveBeenCalledWith(expect.objectContaining({ id: 'C_MINA' }), [file]);
    });

    it('disables editing for a row with no entry yet', () => {
      wrap(<Rc3SheetsStep />);
      open(1);
      expect((screen.getByLabelText(t('rc3_sheets_description')) as HTMLTextAreaElement).disabled).toBe(true);
    });

    it('shows the person sentences with Remove and draw', () => {
      sheetsMock.states = {
        'background:L_CAFE': { status: 'failed', error: 'has a person', personSentences: ['A man sits there.'] },
      };
      wrap(<Rc3SheetsStep />);
      expect(screen.getByText('A man sits there.')).toBeTruthy();
      fireEvent.click(screen.getByText(t('rc3_sheets_person_remove_draw')));
      expect(sheetsMock.removeAndDraw).toHaveBeenCalledWith(expect.objectContaining({ id: 'L_CAFE' }));
    });
  });

  it('every step shows the disabled note when the kill-switch is off', () => {
    enabled.value = false;
    for (const Step of [Rc3SheetsStep, Rc3DirectionStep, Rc3StoryboardStep, Rc3VideoStep]) {
      const { unmount } = wrap(<Step />);
      expect(screen.getByText(t('rc3_script_disabled'))).toBeTruthy();
      unmount();
    }
  });
});

/* eslint-disable mithril/no-raw-hangul -- Korean fixtures standing in for PD input and model output, not UI copy */
describe('sheets step: reading layer (#1010 D8)', () => {
  const open = (n: number) => fireEvent.click(screen.getAllByText(t('rc3_sheets_edit'))[n]);
  const fetchMock = vi.fn();

  beforeEach(() => {
    upstream.value = { ...empty, runs: [run], run };
    sheetsMock.states = {};
    vi.clearAllMocks();
    fetchMock.mockReset().mockImplementation(async (_url: string, init: { body: string }) => {
      const { texts } = JSON.parse(init.body) as { texts: string[] };
      return {
        ok: true,
        json: async () => ({
          results: texts.map((text) => ({
            text: text === 'default prompt' ? '기본 프롬프트' : text,
            cached: false,
            translated: text === 'default prompt',
          })),
        }),
      };
    });
    vi.stubGlobal('fetch', fetchMock);
  });

  it('reads the English default prompt in Korean under the box, leaving the box itself as sent', async () => {
    wrap(<Rc3SheetsStep />);
    open(0);
    const prompt = screen.getByLabelText(t('rc3_sheets_prompt')) as HTMLTextAreaElement;
    expect(prompt.value).toBe('default prompt');

    act(() => FakeIntersectionObserver.fireAll());

    await waitFor(() => expect(screen.getByTestId('sheet-reading-C_MINA').textContent).toBe('기본 프롬프트'));
    expect(prompt.value).toBe('default prompt');
    expect(screen.getByText(t('rc3_language_reading'))).toBeTruthy();
  });

  it('Show original hides the reading', async () => {
    wrap(<Rc3SheetsStep />);
    open(0);
    expect(screen.getByTestId('sheet-reading-C_MINA')).toBeTruthy();

    fireEvent.click(screen.getByTestId('rc3-show-original'));

    expect(screen.queryByTestId('sheet-reading-C_MINA')).toBeNull();
  });
});

describe('sheets step: edited prompts and the Korean check (#1010 D5, D8)', () => {
  const sheets = sheetsMock as unknown as Record<string, unknown>;
  const mina = (extra: Record<string, unknown> = {}) => ({
    ...sheetRow, kind: 'character', id: 'C_MINA', label: 'Mina', docId: 'p1', ...extra,
  });
  const open = () => fireEvent.click(screen.getAllByText(t('rc3_sheets_edit'))[0]);

  beforeEach(() => {
    upstream.value = { ...empty, runs: [run], run };
    sheetsMock.states = {};
    vi.clearAllMocks();
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ results: [] }) })));
  });
  afterEach(() => {
    delete sheets.rows;
    delete sheets.defaultPrompt;
  });

  it('a prompt the PD saved in English still gets a Korean reading under the box', () => {
    sheets.rows = [mina({ prompt: 'Edited English prompt.', promptBasis: 'a description', promptSourceKo: null })];
    wrap(<Rc3SheetsStep />);
    open();

    expect((screen.getByLabelText(t('rc3_sheets_prompt')) as HTMLTextAreaElement).value).toBe('Edited English prompt.');
    expect(screen.getByTestId('sheet-reading-C_MINA')).toBeTruthy();
  });

  it('a prompt saved with the Korean the PD wrote shows that Korean in the box and no extra reading', () => {
    sheets.rows = [
      mina({ prompt: 'English version.', promptBasis: 'a description', promptSourceKo: '내가 쓴 프롬프트' }),
    ];
    wrap(<Rc3SheetsStep />);
    open();

    expect((screen.getByLabelText(t('rc3_sheets_prompt')) as HTMLTextAreaElement).value).toBe('내가 쓴 프롬프트');
    expect(screen.queryByTestId('sheet-reading-C_MINA')).toBeNull();
  });

  it('flags a row whose next-draw prompt carries Korean, in the header and by the prompt box', () => {
    sheets.rows = [mina()];
    sheets.defaultPrompt = () => 'Character sheet. 은빛 머리카락과 푸른 눈을 가진 소녀.';
    wrap(<Rc3SheetsStep />);

    expect(screen.getByTestId('row-lang-flag-C_MINA').textContent).toMatch(/\d+%/);
    open();
    expect(screen.getByTestId('sheet-lang-flag-C_MINA')).toBeTruthy();
  });

  it('flags a prompt the PD saved with Korean because the translation failed', () => {
    sheets.rows = [mina({ prompt: '은빛 머리카락의 소녀', promptBasis: 'a description', promptSourceKo: null })];
    wrap(<Rc3SheetsStep />);
    expect(screen.getByTestId('row-lang-flag-C_MINA')).toBeTruthy();
  });

  it('shows no flag for an English prompt, or for Korean that is only the row name or quoted text', () => {
    sheets.rows = [mina({ label: '엘리사 오베른', id: 'C_ELISA' })];
    sheets.defaultPrompt = () => 'Reference sheet for 엘리사 오베른. The sign reads "출입금지".';
    wrap(<Rc3SheetsStep />);
    expect(screen.queryByTestId('row-lang-flag-C_ELISA')).toBeNull();
  });

  it('shows no flag on a row with no entry yet', () => {
    sheets.rows = [mina({ docId: null })];
    sheets.defaultPrompt = () => '은빛 머리카락';
    wrap(<Rc3SheetsStep />);
    expect(screen.queryByTestId('row-lang-flag-C_MINA')).toBeNull();
  });
});
/* eslint-enable mithril/no-raw-hangul */

describe('sheets step: earlier sheets (#1020)', () => {
  const sheets = sheetsMock as unknown as Record<string, unknown>;
  const draw = (imageRef: string, description: string | null) => ({
    imageRef,
    prompt: null,
    promptSourceKo: null,
    promptBasis: null,
    drawnAt: 1000,
    references: [],
    description,
  });
  const mina = (extra: Record<string, unknown> = {}) => ({
    ...sheetRow,
    kind: 'character',
    id: 'C_MINA',
    label: 'Mina',
    docId: 'p1',
    imageRef: 'https://cdn/cur.webp',
    currentDraw: draw('https://cdn/cur.webp', 'a description'),
    history: [draw('https://cdn/old.webp', 'a description')],
    ...extra,
  });

  beforeEach(() => {
    upstream.value = { ...empty, runs: [run], run };
    sheetsMock.states = {};
    vi.clearAllMocks();
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ results: [] }) })));
  });
  afterEach(() => {
    delete sheets.rows;
    delete sheets.restore;
    delete sheets.restoring;
    delete sheets.restoreError;
  });

  it('shows the list under the sheet and restores the clicked entry', () => {
    const restore = vi.fn();
    const row = mina();
    sheets.rows = [row];
    sheets.restore = restore;
    sheets.restoring = null;
    sheets.restoreError = null;
    wrap(<Rc3SheetsStep />);
    expect(screen.getByTestId('sheet-history-C_MINA')).toBeTruthy();
    fireEvent.click(screen.getByTestId('sheet-use-C_MINA-https://cdn/old.webp'));
    expect(restore).toHaveBeenCalledWith(row, row.history[0]);
    expect(screen.queryByTestId('sheet-current-older-C_MINA')).toBeNull();
  });

  it('disables the list while any restore saves or the row draws', () => {
    sheets.rows = [mina()];
    sheets.restoring = 'background:L_CAFE';
    wrap(<Rc3SheetsStep />);
    expect((screen.getByTestId('sheet-use-C_MINA-https://cdn/old.webp') as HTMLButtonElement).disabled).toBe(true);
    cleanup();
    sheets.restoring = null;
    sheetsMock.states = { 'character:C_MINA': { status: 'generating' } };
    wrap(<Rc3SheetsStep />);
    expect((screen.getByTestId('sheet-use-C_MINA-https://cdn/old.webp') as HTMLButtonElement).disabled).toBe(true);
  });

  it('warns when the current sheet was drawn from an older description (S10)', () => {
    sheets.rows = [mina({ currentDraw: draw('https://cdn/cur.webp', 'older text') })];
    wrap(<Rc3SheetsStep />);
    expect(screen.getByTestId('sheet-current-older-C_MINA').textContent).toBe(
      t('rc3_sheets_history_current_older_text')
    );
  });

  it('shows the restore error on its own row only', () => {
    sheets.rows = [mina(), mina({ id: 'C_JUN', label: 'Jun', docId: 'p2' })];
    sheets.restoreError = { rowKey: 'character:C_JUN', code: 'sheet_changed' };
    wrap(<Rc3SheetsStep />);
    expect(screen.getByTestId('sheet-restore-error-C_JUN').textContent).toBe(
      t('rc3_sheets_restore_error_sheet_changed')
    );
    expect(screen.queryByTestId('sheet-restore-error-C_MINA')).toBeNull();
  });
});

describe('voices sit in the Character step (VS-7)', () => {
  it('the Character step holds the voice settings', () => {
    wrap(<Rc3SheetsStep />);
    expect(screen.getByTestId('rc3-voice-settings')).toBeTruthy();
    expect(screen.getByTestId('voice-cast')).toBeTruthy();
    expect(screen.queryByTestId('rc3-voice-pointer')).toBeNull();
  });

  it('the Video step keeps only a pointer to them', () => {
    upstream.value = { ...empty, runs: [run], run, directions: [direction], direction, storyboards: [storyboard], storyboard };
    wrap(<Rc3VideoStep />);
    expect(screen.getByTestId('video')).toBeTruthy();
    expect(screen.queryByTestId('rc3-voice-settings')).toBeNull();
    expect(screen.queryByTestId('voice-cast')).toBeNull();
    expect(screen.getByTestId('rc3-voice-pointer').textContent).toBe(t('rc3_voice_settings_moved'));
  });
});
