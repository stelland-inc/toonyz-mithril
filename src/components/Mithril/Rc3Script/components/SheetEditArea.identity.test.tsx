// @vitest-environment jsdom
/**
 * M0 CP1.2: the card shows what the next draw of a linked character uses: whose identity, which picture (a face crop,
 * or the whole sheet when there is none), and the sentence it adds. The real sheets hook and the real card render
 * together (in Korean and in English); the prompt box plus the sentence shown under it must be exactly the prompt Draw
 * sends, and the pictures are checked apart from the text.
 */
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
vi.mock('../../services/s3', () => ({ uploadBackgroundImage: vi.fn(), uploadPropReferenceImage: vi.fn() }));

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3IdentityList } from '@/lib/rc3/rc3Identity';
import { useRc3Sheets, type UseRc3Sheets } from '../hooks/useRc3Sheets';
import { SheetEditArea } from './SheetEditArea';

const run = {
  id: 'run1',
  brief: { style: 'webtoon style' },
  storyPack: { locations: [{ location_id: 'L_CAFE', facts: 'Small corner cafe.' }] },
  script: { scenes: [{ location_ref: 'L_CAFE', beats: [{ actor_refs: ['C_MINA', 'C_MINA_CHILD'] }] }] },
} as unknown as Rc3Run;
const prop = (extra: Partial<PropDocument>) =>
  ({ category: 'character', designSheetImageRef: '', ...extra }) as PropDocument;

const FACE = 'https://cdn/crops/mina-face.webp';
const SHEET = 'https://cdn/mina-sheet.webp';
const UPLOAD = 'https://cdn/uploads/child-pose.webp';
const SUBMIT = '/api/prop-design/orchestrator/submit';
const BASE_LABEL = 'Mina (adult)';
const withFace: Rc3IdentityList = {
  rows: [
    {
      entityId: 'C_MINA', name: 'Mina', sheetImageRef: SHEET, usable: true, record: null,
      crops: { key: 'k1', status: 'auto', crops: { face: FACE, body: 'https://cdn/crops/mina-body.webp' } },
    },
  ],
  records: { C_MINA_CHILD: { inheritsFrom: 'C_MINA', ageNote: '', constraints: [], version: 1 } },
  findings: [],
};
const sheetOnly: Rc3IdentityList = { ...withFace, rows: [{ ...withFace.rows[0], usable: false, crops: null }] };

const fetchMock = vi.fn();
let served: Rc3IdentityList = withFace;

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  served = withFace;
  rc3Config.value = { identityAssets: true };
  vi.stubGlobal('fetch', fetchMock);
  fetchMock.mockImplementation(async (url: string) => ({
    ok: true,
    status: 200,
    json: async () => (String(url).startsWith('/api/rc3-identity') ? served : {}),
  }));
  m.getProps.mockResolvedValue([prop({ id: 'p1', name: 'C_MINA' }), prop({ id: 'p2', name: 'C_MINA_CHILD' })]);
  m.getBackgrounds.mockResolvedValue([]);
  m.getIdConverter.mockResolvedValue(null);
  m.subscribe.mockImplementation(() => () => {});
  m.markPropSheetDrawPending.mockResolvedValue(undefined);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

/** The real hook and the real card of `C_MINA_CHILD`, given the identity list the page would hold. */
function renderCard(list: Rc3IdentityList | null) {
  const sheets: { current: UseRc3Sheets | null } = { current: null };
  function Card() {
    const hook = useRc3Sheets('proj1', run);
    sheets.current = hook;
    const row = hook.rows.find((r) => r.id === 'C_MINA_CHILD');
    return row ? (
      <SheetEditArea row={row} actions={hook} identityList={list} nameOf={(id) => (id === 'C_MINA' ? BASE_LABEL : undefined)} />
    ) : null;
  }
  render(
    <LanguageProvider>
      <Card />
    </LanguageProvider>
  );
  return sheets;
}

/** Opens the card's edit area and returns the prompt box and the added sentence (when shown). */
async function openEdit(lang: 'ko' | 'en') {
  fireEvent.click(await screen.findByRole('button', { name: new RegExp(translate('rc3_sheets_edit', lang)) }));
  const box = (await screen.findByLabelText(translate('rc3_sheets_prompt', lang))) as HTMLTextAreaElement;
  const sentence = screen.queryByTestId('sheet-identity-sentence-C_MINA_CHILD')?.textContent ?? null;
  return { box: box.value, sentence };
}

async function drawBody(sheets: { current: UseRc3Sheets | null }) {
  const row = sheets.current!.rows.find((r) => r.id === 'C_MINA_CHILD')!;
  await act(() => sheets.current!.draw(row));
  const calls = fetchMock.mock.calls.filter(([url]) => url === SUBMIT);
  expect(calls).toHaveLength(1);
  return JSON.parse(calls[0][1].body as string) as { prompt: string; identityAnchorImages?: string[] };
}

const INTERNAL_TERMS = /identityAnchorImages|inheritsFrom|variantAnchor|sheetImageRef|entityId/;

describe('M0 CP1.2: a linked card shows the identity the next drawing follows', () => {
  for (const lang of ['ko', 'en'] as const) {
    it(`${lang}: with a face crop, names the base and the face, before Edit is opened; the box plus the sentence is what Draw sends`, async () => {
      if (lang === 'en') localStorage.setItem('language_override', 'en');
      const sheets = renderCard(withFace);
      const summary = await screen.findByTestId('sheet-identity-C_MINA_CHILD');
      expect(summary.getAttribute('data-source')).toBe('face');
      expect(screen.getByTestId('sheet-identity-image-C_MINA_CHILD').getAttribute('src')).toBe(FACE);
      expect(screen.getByTestId('sheet-identity-image-C_MINA_CHILD').getAttribute('alt')).toBe(
        interpolate(translate('rc3_sheets_identity_image_alt', lang), { base: BASE_LABEL })
      );
      expect(summary.textContent).toContain(interpolate(translate('rc3_sheets_identity_next', lang), { base: BASE_LABEL }));
      expect(screen.getByTestId('sheet-identity-source-C_MINA_CHILD').textContent).toBe(
        interpolate(translate('rc3_sheets_identity_face', lang), { base: BASE_LABEL })
      );
      expect(summary.textContent).toContain(interpolate(translate('rc3_sheets_identity_keeps', lang), { base: BASE_LABEL }));
      expect(summary.textContent).not.toMatch(INTERNAL_TERMS);

      const { box, sentence } = await openEdit(lang);
      expect(sentence).toMatch(/^This is the same person as /);
      expect(box).toContain('Use the supplied identity anchor image as the PRIMARY reference');
      expect(screen.getByTestId('sheet-identity-first-C_MINA_CHILD').textContent).toBe(
        interpolate(translate('rc3_sheets_identity_first', lang), { base: BASE_LABEL })
      );
      const body = await drawBody(sheets);
      expect(body.prompt).toBe(`${box} ${sentence}`);
      expect(body.identityAnchorImages).toEqual([FACE]);
    });
  }

  it('en: without a usable face crop, says the whole sheet is sent instead (never a face)', async () => {
    localStorage.setItem('language_override', 'en');
    served = sheetOnly;
    const sheets = renderCard(sheetOnly);
    const summary = await screen.findByTestId('sheet-identity-C_MINA_CHILD');
    expect(summary.getAttribute('data-source')).toBe('sheet');
    expect(screen.getByTestId('sheet-identity-image-C_MINA_CHILD').getAttribute('src')).toBe(SHEET);
    const source = screen.getByTestId('sheet-identity-source-C_MINA_CHILD').textContent;
    expect(source).toBe(interpolate(translate('rc3_sheets_identity_sheet', 'en'), { base: BASE_LABEL }));
    expect(source).not.toBe(interpolate(translate('rc3_sheets_identity_face', 'en'), { base: BASE_LABEL }));
    const { box, sentence } = await openEdit('en');
    const body = await drawBody(sheets);
    expect(body.prompt).toBe(`${box} ${sentence}`);
    expect(body.identityAnchorImages).toEqual([SHEET]);
  });

  it('ko: without a usable face crop, the whole-sheet wording', async () => {
    served = sheetOnly;
    renderCard(sheetOnly);
    await screen.findByTestId('sheet-identity-C_MINA_CHILD');
    expect(screen.getByTestId('sheet-identity-source-C_MINA_CHILD').textContent).toBe(
      interpolate(translate('rc3_sheets_identity_sheet', 'ko'), { base: BASE_LABEL })
    );
  });

  it('an unlinked card shows no identity reference, and its box is exactly what Draw sends', async () => {
    const unlinked = { ...withFace, records: {} };
    served = unlinked;
    const sheets = renderCard(unlinked);
    await waitFor(() => expect(sheets.current?.rows.length).toBeGreaterThan(0));
    expect(screen.queryByTestId('sheet-identity-C_MINA_CHILD')).toBeNull();
    const { box, sentence } = await openEdit('ko');
    expect(sentence).toBeNull();
    const body = await drawBody(sheets);
    expect(body.prompt).toBe(box);
    expect(body.identityAnchorImages).toBeUndefined();
  });

  it('a prompt the PD edited is shown as written, the sentence under it, and the upload after the face', async () => {
    localStorage.setItem('language_override', 'en');
    const typed = 'A small girl with black hair, red dress, full body turnaround.';
    m.getProps.mockResolvedValue([
      prop({ id: 'p1', name: 'C_MINA' }),
      prop({
        id: 'p2', name: 'C_MINA_CHILD', designSheetPrompt: typed, designSheetPromptBasis: 'basis', referenceImageRefs: [UPLOAD],
      } as Partial<PropDocument>),
    ]);
    const sheets = renderCard(withFace);
    await screen.findByTestId('sheet-identity-C_MINA_CHILD');
    const { box, sentence } = await openEdit('en');
    expect(box).toBe(typed);
    const body = await drawBody(sheets);
    expect(body.prompt).toBe(`${typed} ${sentence}`);
    expect(body.identityAnchorImages).toEqual([FACE, UPLOAD]);
  });

  it('with identity assets off, the card is as before: no identity reference, the box is what Draw sends', async () => {
    rc3Config.value = { identityAssets: false };
    const sheets = renderCard(withFace);
    await waitFor(() => expect(sheets.current?.rows.length).toBeGreaterThan(0));
    expect(screen.queryByTestId('sheet-identity-C_MINA_CHILD')).toBeNull();
    const { box } = await openEdit('ko');
    const body = await drawBody(sheets);
    expect(body.prompt).toBe(box);
    expect(fetchMock.mock.calls.filter(([url]) => String(url).startsWith('/api/rc3-identity'))).toHaveLength(0);
  });
});
