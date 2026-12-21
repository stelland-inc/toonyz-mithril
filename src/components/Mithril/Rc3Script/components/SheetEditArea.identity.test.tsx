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
vi.mock('../../services/firestore/jobQueue', () => ({ subscribeToProjectPropDesignJobs: m.subscribe, subscribeToProjectBgJobs: () => () => {} }));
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
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3IdentityList } from '@/lib/rc3/rc3Identity';
import type { Rc3DrawIdentity, Rc3IdentityListState } from '../hooks/useRc3Identity';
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
const TORSO = 'https://cdn/crops/mina-torso.webp';
// #1097 D14: the child's face is never shown; the base has a neck-down crop.
const faceHidden: Rc3IdentityList = {
  ...withFace,
  rows: [{ ...withFace.rows[0], crops: { key: 'k1', status: 'auto', crops: { face: FACE, body: 'https://cdn/crops/mina-body.webp', torso: TORSO } } }],
  records: { C_MINA_CHILD: { inheritsFrom: 'C_MINA', ageNote: '', constraints: [{ kind: 'face_hidden' }], version: 1 } },
};
const faceHiddenSheetOnly: Rc3IdentityList = { ...faceHidden, rows: [{ ...faceHidden.rows[0], usable: false, crops: null }] };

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

/**
 * The real hook and the real card of `C_MINA_CHILD`, given the identity list the page would hold. CP1.3: with where the
 * page's list stands (`state`, as the page passes it with identity assets on) and the hook's notice for the card.
 */
function renderCard(list: Rc3IdentityList | null, state?: Rc3IdentityListState) {
  const sheets: { current: UseRc3Sheets | null } = { current: null };
  function Card() {
    const hook = useRc3Sheets('proj1', run);
    sheets.current = hook;
    const row = hook.rows.find((r) => r.id === 'C_MINA_CHILD');
    return row ? (
      <SheetEditArea
        row={row}
        actions={hook}
        identityList={list}
        identityState={state}
        identityNotice={hook.identityNotices?.['character:C_MINA_CHILD']}
        nameOf={(id) => (id === 'C_MINA' ? BASE_LABEL : undefined)}
      />
    ) : null;
  }
  render(
    <LanguageProvider>
      <Card />
    </LanguageProvider>
  );
  return sheets;
}

/** Opens the card's edit area (#1097: it holds the description and the notices, no prompt box). */
async function openEdit(lang: 'ko' | 'en') {
  fireEvent.click(await screen.findByRole('button', { name: new RegExp(translate('rc3_sheets_edit', lang)) }));
  await screen.findByLabelText(translate('rc3_sheets_description', lang));
  expect(screen.queryAllByRole('textbox')).toHaveLength(1);
}
const SAME_PERSON = /This is the same person as /;
const ANCHOR_CLAUSE = 'Use the supplied identity anchor image as the PRIMARY reference';

// S3-005 final pass: what the page's `forDraw` hands a Draw (see useRc3Identity). `confirmed`: the list the card shows,
// confirmed at the press; `waited`: confirmed only after the press; `unchecked`: none could be confirmed.
const confirmed = (list: Rc3IdentityList): Rc3DrawIdentity => async () => ({ status: 'current', list, shown: true });
const waited = (list: Rc3IdentityList): Rc3DrawIdentity => async () => ({ status: 'current', list, shown: false });
const unchecked = (previous: Rc3IdentityList | null): Rc3DrawIdentity => async () => ({ status: 'unchecked', previous });

async function drawBody(sheets: { current: UseRc3Sheets | null }, identity?: Rc3DrawIdentity) {
  const row = sheets.current!.rows.find((r) => r.id === 'C_MINA_CHILD')!;
  await act(() => sheets.current!.draw(row, identity));
  const calls = fetchMock.mock.calls.filter(([url]) => url === SUBMIT);
  expect(calls).toHaveLength(1);
  return JSON.parse(calls[0][1].body as string) as { prompt: string; identityAnchorImages?: string[] };
}

const INTERNAL_TERMS = /identityAnchorImages|inheritsFrom|variantAnchor|sheetImageRef|entityId/;

describe('M0 CP1.2: a linked card shows the identity the next drawing follows', () => {
  for (const lang of ['ko', 'en'] as const) {
    it(`${lang}: with a face crop, names the base and the face, before Edit is opened; Draw adds the anchor clause and the sentence`, async () => {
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

      await openEdit(lang);
      // #1097 D7: the sentence is not shown; a notice says what it does, with the base's name.
      expect(screen.queryByTestId('sheet-identity-sentence-C_MINA_CHILD')).toBeNull();
      expect(screen.getByTestId('sheet-identity-added-notice-C_MINA_CHILD').textContent).toBe(
        interpolate(translate('rc3_sheets_identity_notice', lang), { name: BASE_LABEL })
      );
      // CP1.3: with no uploads the order hint is not shown (nothing is sent after the identity reference).
      expect(screen.queryByTestId('sheet-identity-first-C_MINA_CHILD')).toBeNull();
      const body = await drawBody(sheets);
      expect(body.prompt).toContain(ANCHOR_CLAUSE);
      expect(body.prompt).toMatch(SAME_PERSON);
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
    await openEdit('en');
    const body = await drawBody(sheets);
    expect(body.prompt).toMatch(SAME_PERSON);
    expect(body.identityAnchorImages).toEqual([SHEET]);
  });

  for (const lang of ['ko', 'en'] as const) {
    it(`#1097 D14 (${lang}): a face-hidden card names the neck-down picture, keeps no face, and Draw sends no face`, async () => {
      if (lang === 'en') localStorage.setItem('language_override', 'en');
      served = faceHidden;
      const sheets = renderCard(faceHidden);
      const summary = await screen.findByTestId('sheet-identity-C_MINA_CHILD');
      expect(summary.getAttribute('data-source')).toBe('torso');
      expect(screen.getByTestId('sheet-identity-image-C_MINA_CHILD').getAttribute('src')).toBe(TORSO);
      expect(screen.getByTestId('sheet-identity-source-C_MINA_CHILD').textContent).toBe(
        interpolate(translate('rc3_sheets_identity_torso', lang), { base: BASE_LABEL })
      );
      expect(summary.textContent).toContain(interpolate(translate('rc3_sheets_identity_keeps_face_hidden', lang), { base: BASE_LABEL }));
      expect(summary.textContent).not.toContain(interpolate(translate('rc3_sheets_identity_keeps', lang), { base: BASE_LABEL }));
      const body = await drawBody(sheets);
      expect(body.identityAnchorImages).toEqual([TORSO]);
      expect(body.prompt).toContain("This character's face is NEVER shown");
      expect(body.prompt).toContain('take nothing of its face');
      expect(body.prompt).not.toContain('eye colour and face shape');
    });
  }

  it('#1097 D14: a face-hidden card with no usable crops sends the sheet, worded as such', async () => {
    localStorage.setItem('language_override', 'en');
    served = faceHiddenSheetOnly;
    const sheets = renderCard(faceHiddenSheetOnly);
    const summary = await screen.findByTestId('sheet-identity-C_MINA_CHILD');
    expect(summary.getAttribute('data-source')).toBe('sheet');
    expect(screen.getByTestId('sheet-identity-source-C_MINA_CHILD').textContent).toBe(
      interpolate(translate('rc3_sheets_identity_sheet_face_hidden', 'en'), { base: BASE_LABEL })
    );
    const body = await drawBody(sheets);
    expect(body.identityAnchorImages).toEqual([SHEET]);
    expect(body.prompt).toContain('take nothing of its face');
  });

  it('ko: without a usable face crop, the whole-sheet wording', async () => {
    served = sheetOnly;
    renderCard(sheetOnly);
    await screen.findByTestId('sheet-identity-C_MINA_CHILD');
    expect(screen.getByTestId('sheet-identity-source-C_MINA_CHILD').textContent).toBe(
      interpolate(translate('rc3_sheets_identity_sheet', 'ko'), { base: BASE_LABEL })
    );
  });

  it('an unlinked card shows no identity reference or notice, and Draw adds nothing', async () => {
    const unlinked = { ...withFace, records: {} };
    served = unlinked;
    const sheets = renderCard(unlinked);
    await waitFor(() => expect(sheets.current?.rows.length).toBeGreaterThan(0));
    expect(screen.queryByTestId('sheet-identity-C_MINA_CHILD')).toBeNull();
    await openEdit('ko');
    expect(screen.queryByTestId('sheet-identity-added-notice-C_MINA_CHILD')).toBeNull();
    const body = await drawBody(sheets);
    expect(body.prompt).not.toMatch(SAME_PERSON);
    expect(body.prompt).not.toContain(ANCHOR_CLAUSE);
    expect(body.identityAnchorImages).toBeUndefined();
  });

  it('a prompt the PD edited earlier is still sent, with the sentence after it, the note says so, and the upload goes after the face', async () => {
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
    await openEdit('en');
    // The description changed after the edit (basis 'basis'), so the note says the edit is older.
    expect(screen.getByTestId('sheet-prompt-in-use-C_MINA_CHILD').textContent).toBe(translate('rc3_sheets_prompt_in_use_older', 'en'));
    // CP1.3: beside an upload, the order hint: the identity reference first, then the uploads from the left.
    expect(screen.getByTestId('sheet-identity-first-C_MINA_CHILD').textContent).toBe(
      interpolate(translate('rc3_sheets_identity_first', 'en'), { base: BASE_LABEL })
    );
    const body = await drawBody(sheets);
    expect(body.prompt.startsWith(`${typed} `)).toBe(true);
    expect(body.prompt).toMatch(SAME_PERSON);
    expect(body.identityAnchorImages).toEqual([FACE, UPLOAD]);
  });

  it('with identity assets off, the card is as before: no identity reference, and Draw adds no sentence', async () => {
    rc3Config.value = { identityAssets: false };
    const sheets = renderCard(withFace);
    await waitFor(() => expect(sheets.current?.rows.length).toBeGreaterThan(0));
    expect(screen.queryByTestId('sheet-identity-C_MINA_CHILD')).toBeNull();
    await openEdit('ko');
    expect(screen.queryByTestId('sheet-identity-added-notice-C_MINA_CHILD')).toBeNull();
    const body = await drawBody(sheets);
    expect(body.prompt).not.toMatch(SAME_PERSON);
    expect(fetchMock.mock.calls.filter(([url]) => String(url).startsWith('/api/rc3-identity'))).toHaveLength(0);
  });
});

describe('M0 CP1.3: the card says when the identity reference is not known, not used, or not all uploads are sent', () => {
  const U = [1, 2, 3, 4].map((n) => `https://cdn/uploads/child-${n}.webp`);
  const status = () => screen.queryByTestId('sheet-identity-status-C_MINA_CHILD');
  const notice = () => screen.queryByTestId('sheet-identity-notice-C_MINA_CHILD');
  const identityReads = () => fetchMock.mock.calls.filter(([url]) => String(url).startsWith('/api/rc3-identity'));
  const failIdentity = () =>
    fetchMock.mockImplementation(async (url: string) =>
      String(url).startsWith('/api/rc3-identity')
        ? { ok: false, status: 500, json: async () => ({ error: 'identity down' }) }
        : { ok: true, status: 200, json: async () => ({}) }
    );
  const withUploads = (refs: string[]) =>
    m.getProps.mockResolvedValue([
      prop({ id: 'p1', name: 'C_MINA' }),
      prop({ id: 'p2', name: 'C_MINA_CHILD', referenceImageRefs: refs } as Partial<PropDocument>),
    ]);

  for (const lang of ['ko', 'en'] as const) {
    it(`${lang}: while the page's list is being read, the card says it is checking; no reference is shown`, async () => {
      if (lang === 'en') localStorage.setItem('language_override', 'en');
      const sheets = renderCard(null, 'loading');
      await waitFor(() => expect(status()).not.toBeNull());
      expect(status()!.getAttribute('data-state')).toBe('loading');
      expect(status()!.textContent).toBe(translate('rc3_sheets_identity_checking', lang));
      expect(screen.queryByTestId('sheet-identity-C_MINA_CHILD')).toBeNull();
      // S3-005 final pass: Draw waits for that read and goes by what it brings; the card (which then shows the same
      // list, see the page tests) says what the last drawing sent, as it could not show it before the press.
      const body = await drawBody(sheets, waited(withFace));
      expect(body.identityAnchorImages).toEqual([FACE]);
      await waitFor(() => expect(notice()?.getAttribute('data-kind')).toBe('used'));
      expect(notice()!.textContent).toBe(interpolate(translate('rc3_sheets_identity_notice_used', lang), { base: BASE_LABEL }));
    });

    it(`${lang}: the page's read failed; Draw's read fails too: the ordinary drawing goes, and the card says so`, async () => {
      if (lang === 'en') localStorage.setItem('language_override', 'en');
      withUploads([UPLOAD]);
      failIdentity();
      const sheets = renderCard(null, 'failed');
      await waitFor(() => expect(status()).not.toBeNull());
      expect(status()!.getAttribute('data-state')).toBe('failed');
      // C: neutral, never "the link failed": whether there is a link is not known. B: names the button as it reads.
      expect(status()!.textContent).toBe(
        interpolate(translate('rc3_sheets_identity_list_failed', lang), { action: translate('rc3_sheets_draw', lang) })
      );
      await openEdit(lang);
      const body = await drawBody(sheets);
      expect(identityReads()).toHaveLength(1);
      expect(body.prompt).not.toMatch(SAME_PERSON);
      expect(body.identityAnchorImages).toEqual([UPLOAD]);
      await waitFor(() => expect(notice()).not.toBeNull());
      expect(notice()!.getAttribute('data-kind')).toBe('unreadable');
      expect(notice()!.textContent).toBe(translate('rc3_sheets_identity_notice_unreadable', lang));
      expect(notice()!.textContent).not.toMatch(INTERNAL_TERMS);
      // Draw could not check either: the "could not check" line stays, as it is still true (fix pass).
      expect(status()?.getAttribute('data-state')).toBe('failed');
    });

    it(`${lang}: an unlinked card whose list cannot be read: no wording says a link exists or failed`, async () => {
      if (lang === 'en') localStorage.setItem('language_override', 'en');
      failIdentity();
      const sheets = renderCard(null, 'failed');
      await waitFor(() => expect(status()).not.toBeNull());
      await drawBody(sheets);
      await waitFor(() => expect(notice()).not.toBeNull());
      const said = `${status()!.textContent} ${notice()!.textContent}`;
      // "whether ... is linked", never "its link", "the link", "linked to".
      const claimsLink = lang === 'en' ? /\b(its|this card's|the) link\b|linked to/i : /연결 정보|에 연결되어/;
      expect(said).not.toMatch(claimsLink);
      expect(status()!.textContent).toMatch(lang === 'en' ? /whether this character is linked/ : /연결 여부/);
      expect(notice()!.textContent).toMatch(lang === 'en' ? /whether this character is linked/ : /연결 여부/);
    });

    it(`${lang}: linked to a base with no sheet to send: said before Draw and after, with the base's name`, async () => {
      if (lang === 'en') localStorage.setItem('language_override', 'en');
      const noBase = { ...withFace, rows: [] };
      served = noBase;
      const sheets = renderCard(noBase, 'ready');
      await waitFor(() => expect(status()).not.toBeNull());
      expect(status()!.getAttribute('data-state')).toBe('unavailable');
      expect(status()!.textContent).toBe(interpolate(translate('rc3_sheets_identity_unavailable', lang), { base: BASE_LABEL }));
      expect(screen.queryByTestId('sheet-identity-C_MINA_CHILD')).toBeNull();
      const body = await drawBody(sheets, confirmed(noBase));
      expect(identityReads()).toHaveLength(0);
      expect(body.prompt).not.toContain('This is the same person as');
      // S3-005 final pass: the card's own line said so before the press and still does; no second, same message.
      expect(notice()).toBeNull();
      expect(status()!.getAttribute('data-state')).toBe('unavailable');
    });

    it(`${lang}: linked to a base that is not a card on this page: no "draw it first", and never its raw ID`, async () => {
      if (lang === 'en') localStorage.setItem('language_override', 'en');
      const elsewhere: Rc3IdentityList = {
        ...withFace,
        rows: [],
        records: { C_MINA_CHILD: { inheritsFrom: 'C_MINA_OLD', ageNote: '', constraints: [], version: 1 } },
      };
      served = elsewhere;
      renderCard(elsewhere, 'ready');
      await waitFor(() => expect(status()).not.toBeNull());
      expect(status()!.getAttribute('data-state')).toBe('unavailable');
      expect(status()!.textContent).toBe(
        interpolate(translate('rc3_sheets_identity_unavailable_elsewhere', lang), { base: 'Mina Old' })
      );
      expect(status()!.textContent).not.toContain('C_MINA_OLD');
    });

    it(`${lang}: four uploads and the anchor: the identity reference first, the upload not sent marked and explained`, async () => {
      if (lang === 'en') localStorage.setItem('language_override', 'en');
      withUploads(U);
      const sheets = renderCard(withFace, 'ready');
      const summary = await screen.findByTestId('sheet-identity-C_MINA_CHILD');
      expect(screen.getByTestId('sheet-identity-not-sent-C_MINA_CHILD').textContent).toBe(
        interpolate(translate('rc3_sheets_identity_not_sent', lang), { n: 1, max: 4 })
      );
      expect(summary.textContent).not.toMatch(INTERNAL_TERMS);
      await openEdit(lang);
      const tile = screen.getByTestId('sheet-ref-identity-C_MINA_CHILD');
      expect(tile.querySelector('img')!.getAttribute('src')).toBe(FACE);
      expect(tile.textContent).toBe(translate('rc3_sheets_identity_tile', lang));
      const uploads = screen.getAllByTestId('sheet-ref-C_MINA_CHILD');
      expect(uploads.map((li) => li.querySelector('img')!.getAttribute('src'))).toEqual(U);
      expect(uploads.map((li) => li.getAttribute('data-sent'))).toEqual(['true', 'true', 'true', 'false']);
      expect(uploads[3].textContent).toContain(translate('rc3_sheets_reference_not_sent', lang));
      expect(uploads.slice(0, 3).every((li) => !li.textContent!.includes(translate('rc3_sheets_reference_not_sent', lang)))).toBe(true);
      // The identity tile is first in the list, as it is sent first.
      expect(tile.parentElement!.firstElementChild).toBe(tile);
      expect(screen.getByTestId('sheet-identity-first-C_MINA_CHILD').textContent).toBe(
        interpolate(translate('rc3_sheets_identity_first', lang), { base: BASE_LABEL })
      );
      // Exactly what the card marks as sent is what Draw sends, in that order.
      const body = await drawBody(sheets, confirmed(withFace));
      expect(body.identityAnchorImages).toEqual([FACE, U[0], U[1], U[2]]);
    });
  }

  // CP1.3 fix pass, S3-005 final pass: Draw had to wait for the list (it was being read, or read again), found the base's
  // face, and sent it with the first three of four uploads. The notice is history only: how many uploads that request
  // left out, with no instruction; what to do is said by the next drawing's line, from the uploads as they are now.
  for (const lang of ['ko', 'en'] as const) {
    it(`last drawing (${lang}): the notice says what was sent and how many uploads were left out, nothing more`, async () => {
      if (lang === 'en') localStorage.setItem('language_override', 'en');
      withUploads(U);
      const sheets = renderCard(null, 'loading');
      await waitFor(() => expect(status()?.getAttribute('data-state')).toBe('loading'));
      const body = await drawBody(sheets, waited(withFace));
      expect(body.identityAnchorImages).toEqual([FACE, U[0], U[1], U[2]]);
      await waitFor(() => expect(notice()?.getAttribute('data-kind')).toBe('used'));
      expect(notice()!.textContent).toBe(
        interpolate(translate('rc3_sheets_identity_notice_used', lang), { base: BASE_LABEL }) +
          interpolate(translate('rc3_sheets_identity_notice_used_not_sent', lang), { n: 1, max: 4 })
      );
      // No instruction in the history, and no "Won't be sent" mark it would point to.
      expect(notice()!.textContent).not.toContain(translate('rc3_sheets_reference_not_sent', lang));
      expect(notice()!.textContent).not.toMatch(lang === 'en' ? /remove/i : /삭제/);
      expect(notice()!.textContent).not.toMatch(INTERNAL_TERMS);
      // The uploads themselves are kept.
      expect(sheets.current!.rows.find((r) => r.id === 'C_MINA_CHILD')!.referenceImageRefs).toEqual(U);
    });
  }

  it('E: the last drawing\'s count is not repeated while the next drawing leaves out the same upload; it is when that changes', async () => {
    withUploads(U);
    const sheets = renderCard(withFace, 'ready');
    await screen.findByTestId('sheet-identity-not-sent-C_MINA_CHILD');
    await drawBody(sheets, waited(withFace));
    await waitFor(() => expect(notice()?.getAttribute('data-kind')).toBe('used'));
    expect(screen.queryByTestId('sheet-identity-notice-not-sent-C_MINA_CHILD')).toBeNull();
    const row = sheets.current!.rows.find((r) => r.id === 'C_MINA_CHILD')!;
    await act(() => sheets.current!.removeReference(row, U[0]));
    // Now nothing is left out next time: the next drawing's line is gone, and the notice alone tells the last one's.
    await waitFor(() => expect(screen.queryByTestId('sheet-identity-not-sent-C_MINA_CHILD')).toBeNull());
    expect(screen.getByTestId('sheet-identity-notice-not-sent-C_MINA_CHILD').textContent).toBe(
      interpolate(translate('rc3_sheets_identity_notice_used_not_sent', 'ko'), { n: 1, max: 4 })
    );
  });

  it('the notice names which picture went: the face, or the whole sheet', async () => {
    localStorage.setItem('language_override', 'en');
    const sheets = renderCard(null, 'loading');
    await waitFor(() => expect(sheets.current?.rows.length).toBeGreaterThan(0));
    await drawBody(sheets, waited(sheetOnly));
    await waitFor(() => expect(notice()?.getAttribute('data-kind')).toBe('used'));
    expect(notice()!.textContent).toBe(interpolate(translate('rc3_sheets_identity_notice_used_sheet', 'en'), { base: BASE_LABEL }));
  });

  it('#1097 D14: the notice says when the neck-down picture went', async () => {
    localStorage.setItem('language_override', 'en');
    const sheets = renderCard(null, 'loading');
    await waitFor(() => expect(sheets.current?.rows.length).toBeGreaterThan(0));
    await drawBody(sheets, waited(faceHidden));
    await waitFor(() => expect(notice()?.getAttribute('data-kind')).toBe('used'));
    expect(notice()!.textContent).toBe(interpolate(translate('rc3_sheets_identity_notice_used_torso', 'en'), { base: BASE_LABEL }));
  });

  it('E: the "remove one" instruction follows the uploads now: gone when an upload is removed, back when one is re-added', async () => {
    withUploads(U);
    upload.prop.mockResolvedValue('https://cdn/uploads/child-5.webp');
    const sheets = renderCard(withFace, 'ready');
    await screen.findByTestId('sheet-identity-not-sent-C_MINA_CHILD');
    await openEdit('ko');
    const sent = () => screen.getAllByTestId('sheet-ref-C_MINA_CHILD').map((li) => li.getAttribute('data-sent'));
    expect(sent()).toEqual(['true', 'true', 'true', 'false']);
    const row = () => sheets.current!.rows.find((r) => r.id === 'C_MINA_CHILD')!;

    await act(() => sheets.current!.removeReference(row(), U[1]));
    await waitFor(() => expect(screen.getAllByTestId('sheet-ref-C_MINA_CHILD')).toHaveLength(3));
    expect(sent()).toEqual(['true', 'true', 'true']);
    expect(screen.queryByTestId('sheet-identity-not-sent-C_MINA_CHILD')).toBeNull();
    expect(screen.getAllByTestId('sheet-ref-C_MINA_CHILD').some((li) => li.textContent!.includes(translate('rc3_sheets_reference_not_sent', 'ko')))).toBe(false);

    const file = new File(['x'], 'pose.png', { type: 'image/png' });
    await act(() => sheets.current!.addReferences(row(), [file]));
    await waitFor(() => expect(screen.getAllByTestId('sheet-ref-C_MINA_CHILD')).toHaveLength(4));
    expect(sent()).toEqual(['true', 'true', 'true', 'false']);
    expect(screen.getByTestId('sheet-identity-not-sent-C_MINA_CHILD').textContent).toBe(
      interpolate(translate('rc3_sheets_identity_not_sent', 'ko'), { n: 1, max: 4 })
    );
    // What the card marks is what Draw sends.
    expect((await drawBody(sheets, confirmed(withFace))).identityAnchorImages).toEqual([FACE, U[0], U[2], U[3]]);
  });

  it('screen readers: every upload is named, and one the next drawing leaves out says so; the remove buttons say which', async () => {
    localStorage.setItem('language_override', 'en');
    withUploads(U);
    renderCard(withFace, 'ready');
    await screen.findByTestId('sheet-identity-C_MINA_CHILD');
    await openEdit('en');
    const alts = screen.getAllByTestId('sheet-ref-C_MINA_CHILD').map((li) => li.querySelector('img')!.getAttribute('alt'));
    expect(alts).toEqual([
      interpolate(translate('rc3_sheets_reference_alt', 'en'), { n: 1 }),
      interpolate(translate('rc3_sheets_reference_alt', 'en'), { n: 2 }),
      interpolate(translate('rc3_sheets_reference_alt', 'en'), { n: 3 }),
      interpolate(translate('rc3_sheets_reference_alt_not_sent', 'en'), { n: 4 }),
    ]);
    expect(screen.getByRole('button', { name: interpolate(translate('rc3_sheets_references_remove_n', 'en'), { n: 4 }) })).toBeTruthy();
  });

  it('ko: a list no link can be read from: said before Draw, and the drawing goes with the uploads', async () => {
    const malformed = { records: withFace.records, findings: [] } as unknown as Rc3IdentityList;
    withUploads([UPLOAD]);
    const sheets = renderCard(malformed, 'ready');
    await waitFor(() => expect(status()).not.toBeNull());
    expect(status()!.getAttribute('data-state')).toBe('unreadable');
    expect(status()!.textContent).toBe(translate('rc3_sheets_identity_unreadable', 'ko'));
    const body = await drawBody(sheets, confirmed(malformed));
    expect(body.identityAnchorImages).toEqual([UPLOAD]);
    // The line said it before the press, and still does; no second, same message.
    expect(notice()).toBeNull();
    expect(status()!.getAttribute('data-state')).toBe('unreadable');
  });

  it('D: a stale list (not read again): the card says Draw checks first; if it still cannot, the reference is not sent and named', async () => {
    localStorage.setItem('language_override', 'en');
    withUploads([UPLOAD]);
    const sheets = renderCard(withFace, 'stale');
    await screen.findByTestId('sheet-identity-C_MINA_CHILD');
    expect(screen.getByTestId('sheet-identity-stale-C_MINA_CHILD').textContent).toBe(
      interpolate(translate('rc3_sheets_identity_stale', 'en'), { action: translate('rc3_sheets_draw', 'en') })
    );
    const body = await drawBody(sheets, unchecked(withFace));
    // Never the reference shown from the earlier read: the ordinary prompt, and the upload.
    expect(body.identityAnchorImages).toEqual([UPLOAD]);
    expect(body.prompt).not.toContain('This is the same person as');
    await waitFor(() => expect(notice()?.getAttribute('data-kind')).toBe('not_refreshed'));
    expect(notice()!.textContent).toBe(
      interpolate(translate('rc3_sheets_identity_notice_not_refreshed', 'en'), { base: BASE_LABEL })
    );
  });

  it('B: on a card that has a sheet, every line names Redraw, as its button does', async () => {
    for (const lang of ['ko', 'en'] as const) {
      localStorage.setItem('language_override', lang);
      m.getProps.mockResolvedValue([
        prop({ id: 'p1', name: 'C_MINA' }),
        prop({ id: 'p2', name: 'C_MINA_CHILD', designSheetImageRef: 'https://cdn/child-sheet.webp' }),
      ]);
      renderCard(withFace, 'stale');
      await screen.findByTestId('sheet-identity-stale-C_MINA_CHILD');
      expect(screen.getByTestId('sheet-identity-stale-C_MINA_CHILD').textContent).toBe(
        interpolate(translate('rc3_sheets_identity_stale', lang), { action: translate('rc3_sheets_redraw', lang) })
      );
      cleanup();
      renderCard(null, 'failed');
      await waitFor(() => expect(status()).not.toBeNull());
      expect(status()!.textContent).toBe(
        interpolate(translate('rc3_sheets_identity_list_failed', lang), { action: translate('rc3_sheets_redraw', lang) })
      );
      cleanup();
    }
  });

  it('D: while the list is read again, a linked card says it is checking for changes (Draw waits for it)', async () => {
    renderCard(withFace, 'reloading');
    await screen.findByTestId('sheet-identity-C_MINA_CHILD');
    expect(screen.getByTestId('sheet-identity-updating-C_MINA_CHILD').textContent).toBe(
      translate('rc3_sheets_identity_updating', 'ko')
    );
    cleanup();
    renderCard(withFace, 'ready');
    await screen.findByTestId('sheet-identity-C_MINA_CHILD');
    expect(screen.queryByTestId('sheet-identity-updating-C_MINA_CHILD')).toBeNull();
  });

  it('whole-sheet anchor and four uploads: the sheet is the first tile, and the fourth upload is not sent', async () => {
    served = sheetOnly;
    withUploads(U);
    const sheets = renderCard(sheetOnly, 'ready');
    await screen.findByTestId('sheet-identity-C_MINA_CHILD');
    await openEdit('ko');
    expect(screen.getByTestId('sheet-ref-identity-C_MINA_CHILD').querySelector('img')!.getAttribute('src')).toBe(SHEET);
    expect(screen.getAllByTestId('sheet-ref-C_MINA_CHILD').map((li) => li.getAttribute('data-sent'))).toEqual([
      'true', 'true', 'true', 'false',
    ]);
    expect((await drawBody(sheets, confirmed(sheetOnly))).identityAnchorImages).toEqual([SHEET, U[0], U[1], U[2]]);
  });

  it('an unlinked card, a read list: no status, no notice, no identity tile, every upload sent', async () => {
    const unlinked = { ...withFace, records: {} };
    withUploads(U);
    const sheets = renderCard(unlinked, 'ready');
    await waitFor(() => expect(sheets.current?.rows.length).toBeGreaterThan(0));
    expect(status()).toBeNull();
    await openEdit('ko');
    expect(screen.queryByTestId('sheet-ref-identity-C_MINA_CHILD')).toBeNull();
    expect(screen.getAllByTestId('sheet-ref-C_MINA_CHILD').map((li) => li.getAttribute('data-sent'))).toEqual([
      'true', 'true', 'true', 'true',
    ]);
    expect(screen.queryByTestId('sheet-identity-first-C_MINA_CHILD')).toBeNull();
    expect((await drawBody(sheets, confirmed(unlinked))).identityAnchorImages).toEqual(U);
    expect(notice()).toBeNull();
  });

  // S3-005 review R-1: the server names an identity row by its own ID (`rc3_identity.py`), so for a base the page does
  // not name, every line of the card spells the ID out as words.
  describe('R-1: a base the page does not name is spelled out on every line', () => {
    const SPELLED = 'Mina Old';
    const oldBase = (sheet: boolean): Rc3IdentityList => ({
      rows: [{ entityId: 'C_MINA_OLD', name: 'C_MINA_OLD', sheetImageRef: sheet ? SHEET : '', usable: false, record: null, crops: null }],
      records: { C_MINA_CHILD: { inheritsFrom: 'C_MINA_OLD', ageNote: '', constraints: [], version: 1 } },
      findings: [],
    });
    const card = () => screen.getByTestId('sheet-identity-status-C_MINA_CHILD').textContent;

    for (const lang of ['ko', 'en'] as const) {
      const useLang = () => {
        if (lang === 'en') localStorage.setItem('language_override', 'en');
      };
      it(`${lang}: what the last drawing sent ('used')`, async () => {
        useLang();
        const sheets = renderCard(oldBase(true), 'ready');
        await screen.findByTestId('sheet-identity-C_MINA_CHILD');
        await drawBody(sheets, waited(oldBase(true)));
        await waitFor(() => expect(notice()?.getAttribute('data-kind')).toBe('used'));
        expect(notice()!.textContent).toBe(interpolate(translate('rc3_sheets_identity_notice_used_sheet', lang), { base: SPELLED }));
      });
      it(`${lang}: a reference that could not be refreshed ('not_refreshed')`, async () => {
        useLang();
        const sheets = renderCard(oldBase(true), 'stale');
        await screen.findByTestId('sheet-identity-C_MINA_CHILD');
        await drawBody(sheets, unchecked(oldBase(true)));
        await waitFor(() => expect(notice()?.getAttribute('data-kind')).toBe('not_refreshed'));
        expect(notice()!.textContent).toBe(interpolate(translate('rc3_sheets_identity_notice_not_refreshed', lang), { base: SPELLED }));
      });
      it(`${lang}: a reference that cannot be used, before ('unavailable') and after a drawing`, async () => {
        useLang();
        const sheets = renderCard(oldBase(false), 'ready');
        await waitFor(() => expect(status()?.getAttribute('data-state')).toBe('unavailable'));
        expect(card()).toBe(interpolate(translate('rc3_sheets_identity_unavailable_elsewhere', lang), { base: SPELLED }));
        await drawBody(sheets, waited(oldBase(false)));
        await waitFor(() => expect(notice()?.getAttribute('data-kind')).toBe('unavailable'));
        expect(notice()!.textContent).toBe(interpolate(translate('rc3_sheets_identity_notice_unavailable', lang), { base: SPELLED }));
      });
    }

    it('an edit on a card with no description is not called older than its description', async () => {
      localStorage.setItem('language_override', 'en');
      m.getProps.mockResolvedValue([
        prop({ id: 'p1', name: 'C_MINA' }),
        prop({ id: 'p2', name: 'C_MINA_CHILD', description: '', designSheetPrompt: 'my words', designSheetPromptBasis: '-' } as Partial<PropDocument>),
      ]);
      renderCard(null);
      await openEdit('en');
      expect(screen.getByTestId('sheet-prompt-in-use-C_MINA_CHILD').textContent).toBe(translate('rc3_sheets_prompt_in_use', 'en'));
      expect(screen.queryByText(translate('rc3_sheets_prompt_in_use_older', 'en'))).toBeNull();
    });

    it('a name the sheet really has is shown as it is', async () => {
      const named = { ...oldBase(true), rows: oldBase(true).rows.map((r) => ({ ...r, name: 'Grandmother Mina' })) };
      renderCard(named, 'ready');
      expect((await screen.findByTestId('sheet-identity-C_MINA_CHILD')).textContent).toContain('Grandmother Mina');
    });
  });

  it('identity assets off (no state from the page): no status line, whatever the list', async () => {
    rc3Config.value = { identityAssets: false };
    const sheets = renderCard(null);
    await waitFor(() => expect(sheets.current?.rows.length).toBeGreaterThan(0));
    expect(status()).toBeNull();
    expect(notice()).toBeNull();
  });
});
