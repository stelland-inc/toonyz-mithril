// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { PropDocument, Rc3Run } from '../../services/firestore/types';

const m = vi.hoisted(() => ({
  getProps: vi.fn(),
  getBackgrounds: vi.fn(),
  getIdConverter: vi.fn(),
  subscribe: vi.fn(),
  translate: vi.fn(),
  markPropSheetDrawPending: vi.fn(),
}));

const project = vi.hoisted(() => ({ currentProject: { styleId: null, guidedSettings: null } }));
vi.mock('@/contexts/ProjectContext', () => ({ useProject: () => project }));
vi.mock('../../MithrilContext', () => ({
  useMithril: () => ({ customApiKey: 'key-1', pipelineSettings: { genreHint: 'romance_fantasy' } }),
}));
const rc3Config = vi.hoisted(() => ({ value: null as Record<string, unknown> | null }));
vi.mock('@/lib/rc3/useRc3Config', () => ({ useRc3Config: () => rc3Config.value }));
vi.mock('../../services/firestore/jobQueue', () => ({ subscribeToProjectPropDesignJobs: m.subscribe }));
vi.mock('../../services/firestore/propDesigner', () => ({
  getProps: m.getProps,
  saveProp: vi.fn(),
  updatePropDesignSheetImage: vi.fn(),
  updateProp: vi.fn(),
  updatePropDesignSheetPrompt: vi.fn(),
}));
vi.mock('../../hooks/useTranslateOnSave', () => ({ useTranslateOnSave: () => ({ save: m.translate }) }));
vi.mock('../../services/firestore/bgSheet', () => ({
  getBackgrounds: m.getBackgrounds,
  saveBackground: vi.fn(),
  updateBackgroundAngleImage: vi.fn(),
  updateBackgroundReferenceData: vi.fn(),
  updateBackground: vi.fn(),
  updateBackgroundAnglePrompts: vi.fn(),
}));
vi.mock('../../services/firestore/rc3Sheets', () => ({
  applyPropSheetDraw: vi.fn(),
  applyBackgroundSheetDraw: vi.fn(),
  markPropSheetDrawPending: m.markPropSheetDrawPending,
  restorePropSheet: vi.fn(),
  restoreBackgroundSheet: vi.fn(),
  Rc3SheetRestoreError: class extends Error {},
}));
vi.mock('../../services/firestore/idConverter', () => ({ getIdConverter: m.getIdConverter }));
vi.mock('../../services/firestore', () => ({ recordPromptProvenance: vi.fn() }));
const upload = vi.hoisted(() => ({ prop: vi.fn() }));
vi.mock('../../services/s3', () => ({ uploadBackgroundImage: vi.fn(), uploadPropReferenceImage: upload.prop }));

import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import { useRc3Sheets, type UseRc3Sheets } from '../hooks/useRc3Sheets';
import { SheetEditArea } from './SheetEditArea';


/**
 * C-12 (S3-202), review C12-R-M3 (activation condition C12-A7): with sheets from records on, a character card whose
 * script ID has an approved look shows, in its prompt box, exactly the prompt the draw sends (the record's), cannot be
 * edited, and says in plain words that the PD's own edit is not used. With the switch off the card is as before.
 */
const run = {
  id: 'run1',
  brief: { style: 'webtoon style' },
  storyPack: { locations: [] },
  script: { scenes: [{ beats: [{ actor_refs: ['C_MINA'] }] }] },
} as unknown as Rc3Run;
const SUBMIT = '/api/prop-design/orchestrator/submit';
const LOOKS = '/api/rc4-sheet-looks?projectId=proj1&runId=run1';
const LOOK_TEXT = 'age seventeen; hair silver, cropped short; eyes grey; wearing a long red coat.';
const MY_EDIT = 'My own prompt: Mina with short red hair.';
const answer = {
  schema: 'rc4.sheet_from_record.v1', language: 'en', refused: null, fallback: [],
  looks: { C_MINA: { text: LOOK_TEXT, source: { recordKey: 'rec_1', stateKey: 'st_age', version: 2, digest: 'd', faceHiddenBy: [] } } },
};

const fetchMock = vi.fn();
const rc3ConfigOn = { identityAssets: true, sheetEditRedraw: true, sheetFromRecord: true };

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  vi.stubGlobal('fetch', fetchMock);
  fetchMock.mockImplementation(async (url: string) => ({
    ok: true, status: 200, json: async () => (url === LOOKS ? answer : String(url).startsWith('/api/rc3-identity') ? { rows: [], records: {}, findings: [] } : {}),
  }));
  m.getProps.mockResolvedValue([
    { id: 'p1', name: 'C_MINA', category: 'character', designSheetImageRef: '', description: 'Mina. Long black hair.',
      designSheetPrompt: MY_EDIT, designSheetPromptBasis: 'Mina. Long black hair.' } as PropDocument,
  ]);
  m.getBackgrounds.mockResolvedValue([]);
  m.getIdConverter.mockResolvedValue(null);
  m.subscribe.mockImplementation(() => () => {});
  m.markPropSheetDrawPending.mockResolvedValue(undefined);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderCard(savePrompt?: UseRc3Sheets['savePrompt']) {
  const sheets: { current: UseRc3Sheets | null } = { current: null };
  function Card() {
    const hook = useRc3Sheets('proj1', run);
    sheets.current = hook;
    const row = hook.rows.find((r) => r.id === 'C_MINA');
    const actions = savePrompt ? { ...hook, savePrompt } : hook;
    return row ? <SheetEditArea row={row} actions={actions} identityList={null} /> : null;
  }
  render(
    <LanguageProvider>
      <Card />
    </LanguageProvider>
  );
  return sheets;
}

async function openBox(lang: 'ko' | 'en') {
  fireEvent.click(await screen.findByRole('button', { name: new RegExp(translate('rc3_sheets_edit', lang)) }));
  return (await screen.findByLabelText(translate('rc3_sheets_prompt', lang))) as HTMLTextAreaElement;
}

describe('C-12: the prompt box of a card drawn from its approved record', () => {
  for (const lang of ['ko', 'en'] as const) {
    it(`${lang}: shows the record's prompt the draw sends, read-only, and says the PD's edit is not used`, async () => {
      if (lang === 'en') localStorage.setItem('language_override', 'en');
      rc3Config.value = rc3ConfigOn;
      const sheets = renderCard();
      const box = await openBox(lang);
      await waitFor(() => expect(screen.queryByTestId('sheet-from-record-C_MINA')).not.toBeNull());
      expect(box.value).toContain(LOOK_TEXT);
      expect(box.value).not.toContain('My own prompt');
      expect(box.readOnly).toBe(true);
      expect(screen.getByTestId('sheet-from-record-C_MINA').textContent).toBe(translate('rc3_sheets_prompt_from_record', lang));
      expect(screen.queryByText(translate('rc3_sheets_prompt_edited', lang))).toBeNull();
      expect(screen.queryByRole('button', { name: new RegExp(translate('rc3_sheets_prompt_rebuild', lang)) })).toBeNull();
      // Typing changes nothing the draw sends.
      fireEvent.change(box, { target: { value: 'typed over' } });
      const row = sheets.current!.rows.find((r) => r.id === 'C_MINA')!;
      await act(() => sheets.current!.draw(row));
      const calls = fetchMock.mock.calls.filter(([url]) => url === SUBMIT);
      expect(calls).toHaveLength(1);
      const sent = JSON.parse(calls[0][1].body as string) as { prompt: string };
      const added = screen.queryByTestId('sheet-style-sentence-C_MINA')?.textContent;
      expect(sent.prompt).toBe(added ? `${box.value} ${added}` : box.value);
    });
  }

  it('review C12-R-L4: leaving the read-only box of a record row saves nothing, whatever was typed into it', async () => {
    localStorage.setItem('language_override', 'en');
    rc3Config.value = rc3ConfigOn;
    const savePrompt = vi.fn(async () => true);
    renderCard(savePrompt);
    const box = await openBox('en');
    await waitFor(() => expect(screen.queryByTestId('sheet-from-record-C_MINA')).not.toBeNull());
    fireEvent.focus(box);
    fireEvent.change(box, { target: { value: 'typed over' } });
    fireEvent.blur(box);
    await act(async () => { await new Promise((r) => setTimeout(r, 10)); });
    expect(savePrompt).not.toHaveBeenCalled();
  });

  it('the same blur on a card with no approved look saves what was typed, as before', async () => {
    localStorage.setItem('language_override', 'en');
    rc3Config.value = { identityAssets: true, sheetEditRedraw: true };
    const savePrompt = vi.fn(async () => true);
    renderCard(savePrompt);
    const box = await openBox('en');
    fireEvent.change(box, { target: { value: 'typed over' } });
    fireEvent.blur(box);
    await waitFor(() => expect(savePrompt).toHaveBeenCalledTimes(1));
    expect((savePrompt.mock.calls[0] as unknown[])[1]).toBe('typed over');
  });

  it('the notes are plain words in Korean and in English', () => {
    for (const lang of ['ko', 'en'] as const) {
      const note = translate('rc3_sheets_prompt_from_record', lang);
      expect(note.length).toBeGreaterThan(20);
      expect(note).not.toMatch(/fromRecord|sheet_from_record|rc4|recordKey|prompt box/);
    }
    expect(translate('rc3_sheets_prompt_from_record', 'ko')).not.toBe(translate('rc3_sheets_prompt_from_record', 'en'));
  });

  it('with the switch off the card is as before: the PD edit shown and editable, no note, no looks read', async () => {
    localStorage.setItem('language_override', 'en');
    rc3Config.value = { identityAssets: true, sheetEditRedraw: true };
    renderCard();
    const box = await openBox('en');
    expect(box.value).toBe(MY_EDIT);
    expect(box.readOnly).toBe(false);
    expect(screen.queryByTestId('sheet-from-record-C_MINA')).toBeNull();
    expect(screen.getByText(translate('rc3_sheets_prompt_edited', 'en'))).not.toBeNull();
    expect(fetchMock.mock.calls.filter(([url]) => String(url).startsWith('/api/rc4-sheet-looks'))).toHaveLength(0);
  });

  it('a card with no approved look, the switch on, is as before', async () => {
    localStorage.setItem('language_override', 'en');
    rc3Config.value = rc3ConfigOn;
    fetchMock.mockImplementation(async (url: string) => ({
      ok: true, status: 200, json: async () => (url === LOOKS ? { ...answer, looks: {}, fallback: [{ id: 'C_MINA', reason: 'not_approved' }] } : {}),
    }));
    renderCard();
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => url === LOOKS)).toBe(true));
    const box = await openBox('en');
    expect(box.value).toBe(MY_EDIT);
    expect(box.readOnly).toBe(false);
    expect(screen.queryByTestId('sheet-from-record-C_MINA')).toBeNull();
  });
});
