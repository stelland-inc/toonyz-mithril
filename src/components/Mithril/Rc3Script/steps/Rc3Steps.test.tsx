// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { FakeIntersectionObserver, installFakeIntersectionObserver } from '../components/fakeIntersectionObserver';
import type { IdConverterEntity, Rc3Direction, Rc3Run, Rc3Storyboard } from '../../services/firestore/types';
import fs from 'fs';
import path from 'path';
import { sameEntitySuggestions } from '../utils/sameEntity';
import type { Rc3SheetRow } from '../utils/sheets';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const upstream = vi.hoisted(() => ({ value: {} as Record<string, unknown> }));
const enabled = vi.hoisted(() => ({ value: true }));
const goToStage = vi.hoisted(() => vi.fn());
const setSelection = vi.hoisted(() => vi.fn());
const sheetsMock = vi.hoisted(() => ({
  states: {} as Record<string, unknown>,
  removeAndDraw: vi.fn(),
  saveDescription: vi.fn(),
  savePrompt: vi.fn(),
  rebuildPrompt: vi.fn(),
  addReferences: vi.fn(),
  removeReference: vi.fn(),
  // Step 3 M0: rows a test adds after the fixed ones, and the hook's same-person suggestions.
  extraRows: [] as Array<Record<string, unknown>>,
  sameEntity: undefined as unknown,
  // Step 3 M0 (S3-004b CP4.2): the prompt guard's suggestion and its two answers; absent while the guard is off.
  lookSuggestion: undefined as unknown,
  acceptLookSuggestion: undefined as unknown,
  keepLookSuggestion: undefined as unknown,
  faceHiddenInStory: undefined as unknown,
}));
// Step 3 M0: the server's switches (null = not known, as before M0) and the identity list.
const rc3Config = vi.hoisted(() => ({ value: null as Record<string, unknown> | null }));
const identityList = vi.hoisted(() => ({ value: null as unknown }));
vi.mock('@/lib/rc3/useRc3Config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/rc3/useRc3Config')>();
  return { ...actual, useRc3Config: () => rc3Config.value, useRc3ProjectConfig: () => rc3Config.value };
});
vi.mock('../hooks/useRc3Identity', () => ({
  useRc3Identity: () => ({
    list: identityList.value,
    busy: [],
    error: null,
    cut: async () => {},
    decide: async () => {},
    saveRecord: async () => {},
  }),
}));

vi.mock('./useRc3Step', () => ({
  useRc3Step: () => ({
    projectId: 'proj1',
    enabled: enabled.value,
    approver: { id: 'u1', name: 'PD' },
    stageIdOf: (key: string) => ({ 'rc3-script': 40, 'rc3-sheets': 41, 'rc3-direction': 42, 'rc3-storyboard': 43 })[key],
    goToStage,
    rc3Selection: { partIndex: null, runId: null, directionId: null, storyboardId: null },
    setRc3Selection: setSelection,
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
      ...sheetsMock.extraRows,
    ],
    loading: false,
    creating: false,
    error: null,
    styleText: 'webtoon style',
    refresh: vi.fn(),
    createEntries: vi.fn(),
    draw: vi.fn(),
    defaultPrompt: () => 'default prompt',
    // M0 CP1.2: the next draw as the card shows it; no identity anchor in these page tests.
    nextDrawing: (row: { referenceImageRefs: string[] }) => ({
      promptText: 'default prompt', edited: false, prompt: (sheetsMock as { defaultPrompt?: () => string }).defaultPrompt?.() ?? 'default prompt', references: row.referenceImageRefs, anchor: null,
      identity: { status: 'none' }, notSent: [],
    }),
    ...sheetsMock,
  }),
}));
vi.mock('../hooks/useRc3Glossary', () => ({ useRc3Glossary: () => null }));
vi.mock('../hooks/useRc3Voices', () => ({
  useRc3Voices: () => ({
    picks: {},
    loaded: true,
    voiceFor: (id: string) => ({ voiceId: `auto-${id}`, picked: false }),
    pick: vi.fn(),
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
vi.mock('../components/VideoSection', () => ({
  VideoSection: (p: { onShortenLine?: (beatId: string) => void }) => (
    <div data-testid="video">
      <button onClick={() => p.onShortenLine?.('B2')}>shorten</button>
    </div>
  ),
}));
vi.mock('../components/VoiceCastPanel', () => ({ VoiceCastPanel: () => <div data-testid="voice-cast" /> }));
// VC: the Voice Bible switch and the step's one listener, off and empty unless a test sets them.
const voiceFlags = vi.hoisted(() => ({ bible: false }));
const voiceProfiles = vi.hoisted(() => ({ value: [] as unknown[] }));
vi.mock('@/lib/rc3/rc3VoiceBible', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/rc3/rc3VoiceBible')>();
  return { ...actual, isRc3VoiceBibleEnabled: () => voiceFlags.bible };
});
vi.mock('../hooks/useRc3VoiceProfiles', () => ({ useRc3VoiceProfiles: () => voiceProfiles.value }));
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
  rc3Config.value = null;
  identityList.value = null;
  sheetsMock.extraRows = [];
  sheetsMock.sameEntity = undefined;
  sheetsMock.lookSuggestion = undefined;
  sheetsMock.acceptLookSuggestion = undefined;
  sheetsMock.keepLookSuggestion = undefined;
  sheetsMock.faceHiddenInStory = undefined;
});
afterEach(cleanup);

/**
 * Step 3 raw-ID follow-up (owner decision Q3): the page no longer shows a card's ID on hover. Its list entry and its name
 * carry the ID in `data-row-id` (never shown), which these find, as strictly as `getByTitle` / `getAllByTitle` did.
 */
function allByRowId(root: ParentNode, id: string): HTMLElement[] {
  const found = Array.from(root.querySelectorAll<HTMLElement>(`[data-row-id="${id}"]`));
  if (found.length === 0) throw new Error(`no element with data-row-id ${id}`);
  return found;
}
function oneByRowId(root: ParentNode, id: string): HTMLElement {
  const found = allByRowId(root, id);
  if (found.length !== 1) throw new Error(`${found.length} elements with data-row-id ${id}`);
  return found[0];
}

describe('sheets step: Step 3 M0 (S3-004 a, S3-005)', () => {
  const lookRow = { ...sheetRow, kind: 'character', id: 'C_EUNHO', label: 'Eunho', docId: 'p3', description: 'silver-grey hair, tall' };
  const childRow = { ...sheetRow, kind: 'character', id: 'C_MINA_CHILD', label: 'Mina', docId: 'p4', description: '8 years old, a dress' };

  it('with the Step 3 switch off, marks nothing and suggests nothing', () => {
    upstream.value = { ...empty, runs: [run], run };
    sheetsMock.extraRows = [lookRow];
    rc3Config.value = { identityAssets: true };
    identityList.value = { rows: [], records: {}, findings: [] };
    sheetsMock.sameEntity = [{ entityName: 'Mina', memberIds: ['C_MINA', 'C_EUNHO'] }];
    wrap(<Rc3SheetsStep />);
    expect(screen.queryByTestId('row-no-look-C_MINA')).toBeNull();
    expect(screen.queryByTestId('identity-same-person-C_EUNHO')).toBeNull();
    expect(screen.getByTestId('identity-C_EUNHO')).toBeTruthy();
  });

  it('with it on, marks a character card that states no look, and no other card', () => {
    upstream.value = { ...empty, runs: [run], run };
    sheetsMock.extraRows = [lookRow];
    rc3Config.value = { step3Foundation: true };
    wrap(<Rc3SheetsStep />);
    const mark = screen.getByTestId('row-no-look-C_MINA');
    expect(mark.textContent).toBe(t('rc3_sheets_no_look'));
    expect(mark.getAttribute('title')).toBe(t('rc3_sheets_no_look_hint'));
    expect(screen.queryByTestId('row-no-look-C_EUNHO')).toBeNull();
    expect(screen.queryByTestId('row-no-look-L_CAFE')).toBeNull();
    expect(screen.queryByTestId('row-no-look-I_SWORD')).toBeNull();
  });

  it('with it and identity assets on, shows the versions and lets the PD choose a drawn one; none is ranked', () => {
    upstream.value = { ...empty, runs: [run], run };
    // The child states a look and has no sheet; the adult has a sheet. Neither is suggested as the base.
    sheetsMock.extraRows = [childRow, { ...lookRow, id: 'C_MINA_ADULT', label: 'Mina', docId: 'p5', imageRef: 'https://cdn/adult.png' }];
    rc3Config.value = { step3Foundation: true, identityAssets: true };
    identityList.value = { rows: [], records: {}, findings: [] };
    sheetsMock.sameEntity = [{ entityName: 'Mina', memberIds: ['C_MINA', 'C_MINA_CHILD', 'C_MINA_ADULT'] }];
    wrap(<Rc3SheetsStep />);
    const child = screen.getByTestId('identity-same-person-C_MINA_CHILD');
    expect(child.textContent).toContain(t('rc3_identity_same_person_note'));
    // Only the version with a sheet can be chosen; the one without is listed, not offered.
    expect(within(child).getAllByRole('button').map((b) => b.getAttribute('data-testid'))).toEqual([
      'identity-same-person-use-C_MINA_CHILD-C_MINA_ADULT',
    ]);
    expect(screen.queryByTestId('identity-same-person-use-C_MINA_CHILD-C_MINA')).toBeNull();
  });

  it('names versions that share a glossary name apart on the real page (never "Mina" alone)', () => {
    upstream.value = { ...empty, runs: [run], run };
    sheetsMock.extraRows = [childRow];
    rc3Config.value = { step3Foundation: true, identityAssets: true };
    identityList.value = { rows: [], records: {}, findings: [] };
    sheetsMock.sameEntity = [{ entityName: 'Mina', memberIds: ['C_MINA', 'C_MINA_CHILD'] }];
    wrap(<Rc3SheetsStep />);
    const first = screen.getByTestId('identity-same-person-C_MINA_CHILD').textContent ?? '';
    const second = screen.getByTestId('identity-same-person-C_MINA').textContent ?? '';
    // The page's display names already tell these two apart; whatever they are, no text names "Mina" alone.
    const named = [...`${first} ${second}`.matchAll(/Mina(?: \([^)]*\)| · \S+)/g)].map((m) => m[0]);
    expect(new Set(named).size).toBe(2);
    // A bare shared name would sit right before a particle ("Mina이(가)", "Mina의"): never.
    expect(`${first} ${second}`).not.toMatch(/Mina(?:이|의|을|에)/);
  });

  it('shows a saved link from the identity records as saved, on both cards', () => {
    upstream.value = { ...empty, runs: [run], run };
    sheetsMock.extraRows = [{ ...childRow, imageRef: 'https://cdn/child.png' }];
    rc3Config.value = { step3Foundation: true, identityAssets: true };
    identityList.value = { rows: [], records: { C_MINA: { inheritsFrom: 'C_MINA_CHILD', ageNote: '', constraints: [] } }, findings: [] };
    sheetsMock.sameEntity = [{ entityName: 'Mina', memberIds: ['C_MINA', 'C_MINA_CHILD'] }];
    wrap(<Rc3SheetsStep />);
    expect(screen.getByTestId('identity-same-person-links-C_MINA').textContent).toMatch(/^저장됨: 이 카드는 .+에 연결되어 있습니다\.$/);
    expect(screen.getByTestId('identity-same-person-links-C_MINA_CHILD').textContent).toMatch(/^저장됨: 이 카드에 연결된 모습: /);
    // The base is never offered the card linked to it: no loop is ever suggested.
    expect(screen.queryByTestId('identity-same-person-use-C_MINA_CHILD-C_MINA')).toBeNull();
  });

  it('S3-004b CP4.2: shows the guard\'s suggestion on the card, with the parts marked, and nothing while it is off', async () => {
    // eslint-disable-next-line mithril/no-raw-hangul -- story text the guard reads, not UI copy
    const [LOOK, PERSONALITY, DREAM] = ['검은 머리', '소심한 성격', '꿈속의 모습'];
    upstream.value = { ...empty, runs: [run], run };
    wrap(<Rc3SheetsStep />);
    expect(screen.queryByTestId('look-suggestion-C_MINA')).toBeNull();
    cleanup();
    const suggestion = {
      parts: [
        { part: PERSONALITY, reason: 'personality', kept: null },
        { part: DREAM, reason: 'scene', kept: null },
      ],
      text: `${LOOK}.`,
      from: `${LOOK}, ${PERSONALITY}, ${DREAM}.`,
    };
    const accept = vi.fn(async () => {});
    const keep = vi.fn(async () => {});
    sheetsMock.lookSuggestion = (row: { id: string }) => (row.id === 'C_MINA' ? suggestion : null);
    sheetsMock.acceptLookSuggestion = accept;
    sheetsMock.keepLookSuggestion = keep;
    wrap(<Rc3SheetsStep />);
    // On the card, without opening Edit details.
    const box = screen.getByTestId('look-suggestion-C_MINA');
    expect(screen.queryByLabelText(t('rc3_sheets_description'))).toBeNull();
    expect(within(box).getByRole('heading').textContent).toBe(t('rc3_sheets_look_suggestion_title'));
    // The whole description, with exactly the suggested parts struck through, in order.
    const preview = screen.getByTestId('look-suggestion-preview-C_MINA');
    const marked = [...preview.querySelectorAll('del')].map((d) => d.textContent?.replace(t('rc3_sheets_look_suggestion_marked'), '').trim());
    expect(marked).toEqual([PERSONALITY, DREAM]);
    expect(preview.textContent?.replaceAll(t('rc3_sheets_look_suggestion_marked'), '').replace(/\s+/g, ' ')).toBe(
      suggestion.from.replace(/\s+/g, ' ')
    );
    // Why each part, named in the page language.
    const chips = screen.getByTestId('look-suggestion-parts-C_MINA').textContent;
    expect(chips).toContain(t('rc3_sheets_look_reason_personality'));
    expect(chips).toContain(t('rc3_sheets_look_reason_scene'));
    // Nothing happened yet. Keep and Accept each call their own answer with this row and suggestion.
    expect(accept).not.toHaveBeenCalled();
    expect(keep).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('look-suggestion-keep-C_MINA'));
    await waitFor(() => expect(keep).toHaveBeenCalledTimes(1));
    expect((keep.mock.calls[0] as unknown[])[0]).toMatchObject({ id: 'C_MINA' });
    fireEvent.click(screen.getByTestId('look-suggestion-accept-C_MINA'));
    await waitFor(() => expect(accept).toHaveBeenCalledTimes(1));
    expect((accept.mock.calls[0] as unknown[])[1]).toBe(suggestion);
    // Only the character with a suggestion has a box.
    expect(screen.queryByTestId('look-suggestion-I_SWORD')).toBeNull();
  });

  it('S3-004b CP4.2: the wording says it is a suggestion, can be wrong, and changes nothing until the PD chooses', () => {
    for (const lang of ['ko', 'en'] as const) {
      expect(translate('rc3_sheets_look_suggestion_body', lang)).toMatch(lang === 'en' ? /can be wrong/ : /틀릴 수 있으니/);
      expect(translate('rc3_sheets_look_suggestion_note', lang)).toMatch(lang === 'en' ? /Until you choose/ : /고르기 전에는/);
      expect(translate('rc3_sheets_look_suggestion_accept', lang)).not.toBe('');
      expect(translate('rc3_sheets_look_suggestion_keep', lang)).not.toBe('');
    }
  });

  describe('no version is ranked (S3-004 a classification never orders versions; fix pass 4 page checks)', () => {
    // Four versions of one person, as the real grouping (sameEntitySuggestions) gives them from a glossary; each
    // description is a different kind of look, so a ranking by look would reorder them.
    const looks = {
      masked: 'a mask hides the face, a black cloak',
      clear: 'black hair, blue eyes, a scar on the left cheek',
      clothing: 'a red dress and leather boots',
      face: 'a round face with freckles',
    };
    const ids = ['C_PIA_A', 'C_PIA_B', 'C_PIA_C', 'C_PIA_D'];
    const pia = (id: string, description: string, drawn = true) => ({
      ...sheetRow, kind: 'character', id, label: 'Pia', docId: `d_${id}`, description, imageRef: drawn ? `https://cdn/${id}.png` : null,
    });
    const glossaryOf = (order: string[]): IdConverterEntity[] => [
      { name: 'Pia', type: 'CHARACTER', variants: order.map((id) => ({ id, description: '', tags: [] })) },
    ];
    const show = (order: string[], rows: Array<ReturnType<typeof pia>>) => {
      upstream.value = { ...empty, runs: [run], run };
      sheetsMock.extraRows = rows;
      rc3Config.value = { step3Foundation: true, identityAssets: true };
      identityList.value = { rows: [], records: {}, findings: [] };
      sheetsMock.sameEntity = sameEntitySuggestions({ glossary: glossaryOf(order), rows: rows as unknown as Rc3SheetRow[] });
      wrap(<Rc3SheetsStep />);
    };
    const choicesOn = (cardId: string) =>
      screen.queryAllByTestId(new RegExp(`^identity-same-person-use-${cardId}-`)).map((b) => b.getAttribute('data-testid')!.split(`${cardId}-`)[1]);
    // The order the versions sentence names them in, by the names the page shows in each card's header.
    const sentenceOrder = (cardId: string) => {
      const text = screen.getByTestId(`identity-same-person-${cardId}`).textContent ?? '';
      const nameOf = (id: string) => allByRowId(document, id).map((e) => e.textContent ?? '').find((n) => n !== '') ?? id;
      const at = (id: string) => text.indexOf(nameOf(id));
      return ids.filter((id) => id !== cardId && at(id) >= 0).sort((a, b) => at(a) - at(b));
    };

    it('three or more versions stay in glossary order, and reversing the glossary reverses the display', () => {
      const rows = [pia('C_PIA_A', looks.masked), pia('C_PIA_B', looks.clear), pia('C_PIA_C', looks.clothing), pia('C_PIA_D', looks.face)];
      show(ids, rows);
      expect(choicesOn('C_PIA_A')).toEqual(['C_PIA_B', 'C_PIA_C', 'C_PIA_D']);
      expect(sentenceOrder('C_PIA_A')).toEqual(['C_PIA_B', 'C_PIA_C', 'C_PIA_D']);
      expect(choicesOn('C_PIA_C')).toEqual(['C_PIA_A', 'C_PIA_B', 'C_PIA_D']);
      cleanup();
      show([...ids].reverse(), rows);
      expect(choicesOn('C_PIA_A')).toEqual(['C_PIA_D', 'C_PIA_C', 'C_PIA_B']);
      expect(sentenceOrder('C_PIA_A')).toEqual(['C_PIA_D', 'C_PIA_C', 'C_PIA_B']);
      expect(choicesOn('C_PIA_C')).toEqual(['C_PIA_D', 'C_PIA_B', 'C_PIA_A']);
    });

    it('moving the descriptions between versions (masked, clear, clothing-only, face-only, none) never reorders them', () => {
      const kinds = [looks.masked, looks.clear, looks.clothing, looks.face, 'shy and quiet'];
      for (let shift = 0; shift < kinds.length; shift += 1) {
        const rows = ids.map((id, i) => pia(id, kinds[(i + shift) % kinds.length]));
        show(ids, rows);
        for (const card of ids) {
          expect(choicesOn(card), `shift ${shift}, card ${card}`).toEqual(ids.filter((id) => id !== card));
          expect(sentenceOrder(card)).toEqual(ids.filter((id) => id !== card));
        }
        // The "No look stated" mark may show on a card; it changes no order and offers nothing.
        expect(screen.getAllByTestId(/^identity-same-person-use-/).length).toBe(ids.length * (ids.length - 1));
        cleanup();
      }
    });

    it('a version without a sheet is listed, not offered, and the others keep glossary order', () => {
      const rows = [pia('C_PIA_A', looks.clear), pia('C_PIA_B', looks.masked, false), pia('C_PIA_C', looks.face), pia('C_PIA_D', looks.clothing)];
      show(ids, rows);
      expect(choicesOn('C_PIA_A')).toEqual(['C_PIA_C', 'C_PIA_D']);
      expect(sentenceOrder('C_PIA_A')).toEqual(['C_PIA_B', 'C_PIA_C', 'C_PIA_D']);
      expect(screen.getByTestId('identity-same-person-C_PIA_A').textContent).toContain(t('rc3_identity_same_person_not_drawn').split('{names}')[0]);
    });

    it('the look classifier cannot reach the versions: only the badge reads it', () => {
      const read = (file: string) => fs.readFileSync(path.join(process.cwd(), file), 'utf8');
      const step = read('src/components/Mithril/Rc3Script/steps/Rc3SheetsStep.tsx');
      const block = step.slice(step.indexOf('const sameEntityOf'), step.indexOf('// VC P-2'));
      expect(block).toContain('sameEntityFor');
      expect(block).not.toMatch(/lookOf|sheetLook|categories|\.sort\(|stated/);
      // lookOf appears once on the page: the "No look stated" badge.
      expect(step.match(/lookOf\(/g)).toHaveLength(1);
      for (const file of ['src/components/Mithril/Rc3Script/components/IdentityPanel.tsx', 'src/components/Mithril/Rc3Script/utils/sameEntity.ts']) {
        expect(read(file), file).not.toMatch(/lookOf|sheetLook|\.sort\(/);
      }
    });
  });

  it('with it on but identity assets off, suggests nothing (the link needs identity assets)', () => {
    upstream.value = { ...empty, runs: [run], run };
    sheetsMock.extraRows = [childRow];
    rc3Config.value = { step3Foundation: true };
    identityList.value = { rows: [], records: {}, findings: [] };
    sheetsMock.sameEntity = [{ entityName: 'Mina', memberIds: ['C_MINA', 'C_MINA_CHILD'] }];
    wrap(<Rc3SheetsStep />);
    expect(screen.queryByTestId('identity-same-person-C_MINA')).toBeNull();
    expect(screen.queryByTestId('identity-C_MINA')).toBeNull();
  });
});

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

  it.each([
    ['direction', Rc3DirectionStep],
    ['storyboard', Rc3StoryboardStep],
    ['video', Rc3VideoStep],
    ['sheets', Rc3SheetsStep],
  ])('%s step: scripts still loading or unreadable never ask for a script', (_name, Step) => {
    for (const [state, testId] of [['loading', 'rc3-picker-loading'], ['error', 'rc3-picker-failed']] as const) {
      upstream.value = { ...empty, runsState: state };
      wrap(<Step />);
      expect(screen.getByTestId(testId)).toBeTruthy();
      expect(screen.queryByText(t('rc3_step_approve_script_first'))).toBeNull();
      cleanup();
    }
  });

  it.each([
    ['storyboard', Rc3StoryboardStep],
    ['video', Rc3VideoStep],
  ])('%s step: directions still loading or unreadable never ask for a direction', (_name, Step) => {
    for (const [state, testId] of [['loading', 'rc3-picker-loading'], ['error', 'rc3-picker-failed']] as const) {
      upstream.value = { ...empty, runs: [run], run, runsState: 'ready', directionsState: state };
      wrap(<Step />);
      expect(screen.getByTestId(testId)).toBeTruthy();
      expect(screen.queryByText(t('rc3_step_approve_direction_first'))).toBeNull();
      cleanup();
    }
  });

  it('video step: storyboards still loading or unreadable never ask for an approval', () => {
    for (const [state, testId] of [['loading', 'rc3-picker-loading'], ['error', 'rc3-picker-failed']] as const) {
      upstream.value = { ...empty, runs: [run], run, directions: [direction], direction, storyboardsState: state };
      wrap(<Rc3VideoStep />);
      expect(screen.getByTestId(testId)).toBeTruthy();
      expect(screen.queryByText(t('rc3_step_approve_storyboard_first'))).toBeNull();
      cleanup();
    }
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

  it('sheets step: only character rows get a voice control, showing the automatic voice (#1033)', () => {
    upstream.value = { ...empty, runs: [run], run };
    wrap(<Rc3SheetsStep />);
    expect(screen.getByTestId('voice-C_MINA')).toBeTruthy();
    expect(screen.getByTestId('voice-badge-C_MINA').textContent).toBe(t('charsheet_voice_auto_badge'));
    expect(screen.queryByTestId('voice-L_CAFE')).toBeNull();
    expect(screen.queryByTestId('voice-I_SWORD')).toBeNull();
  });

  it('sheets step: lists rows and the drawn count, and enables Draw only with an entry', () => {
    upstream.value = { ...empty, runs: [run], run };
    wrap(<Rc3SheetsStep />);
    expect(screen.getByText('Mina')).toBeTruthy();
    expect(screen.getByText('Cafe')).toBeTruthy();
    expect(screen.getAllByText(t('rc3_sheets_no_entry'))).toHaveLength(2);
    // I_CAKE is a glossary item no beat tags: counted apart, not as missing (#1182, spec D7).
    expect(screen.getByTestId('sheets-drawn-count').textContent).toBe(
      `${interpolate(t('rc3_sheets_drawn_count'), { drawn: 0, total: 3 })} · ${interpolate(t('rc3_sheets_drawn_outside'), { n: 1 })}`
    );
    const draws = screen.getAllByText(t('rc3_sheets_draw')).map((el) => el.closest('button') as HTMLButtonElement);
    expect(draws.map((b) => b.disabled)).toEqual([false, true, false, true]);
    // The tab and the guide's part both name it.
    expect(screen.getAllByText(t('rc3_sheets_items')).length).toBeGreaterThan(0);
    expect(screen.getByText('Moon Sword')).toBeTruthy();
    // an item no paragraph tags is listed like any other, with no badge
    expect(screen.getByText('Homemade Cake')).toBeTruthy();
  });

  describe('sheets step prepare box (#1158)', () => {
    const mock = sheetsMock as Record<string, unknown>;
    beforeEach(() => {
      upstream.value = { ...empty, runs: [run], run };
    });
    afterEach(() => {
      for (const key of ['rows', 'loading', 'creating', 'createEntries']) delete mock[key];
    });

    it('says how many entries to prepare, and holds the only Prepare button', () => {
      const createEntries = vi.fn();
      mock.createEntries = createEntries;
      wrap(<Rc3SheetsStep />);
      const box = screen.getByTestId('sheets-prepare');
      expect(box.textContent).toContain(t('rc3_sheets_prepare_title'));
      expect(box.textContent).toContain(interpolate(t('rc3_sheets_prepare_body'), { count: 2 }));
      const button = screen.getByText(t('rc3_sheets_create'), { selector: 'button, button *' }).closest('button') as HTMLButtonElement;
      expect(box.contains(button)).toBe(true);
      fireEvent.click(button);
      expect(createEntries).toHaveBeenCalledTimes(1);
    });

    it('counts only the unprepared entries when others are already drawn', () => {
      mock.rows = [
        { ...sheetRow, kind: 'character', id: 'C_MINA', label: 'Mina', docId: 'p1', imageRef: 'https://img/mina.png' },
        { ...sheetRow, kind: 'character', id: 'C_JUN', label: 'Jun', docId: null, imageRef: null },
      ];
      wrap(<Rc3SheetsStep />);
      expect(screen.getByText(/^1\/2 /)).toBeTruthy();
      const box = screen.getByTestId('sheets-prepare');
      expect(box.textContent).toContain(interpolate(t('rc3_sheets_prepare_body'), { count: 1 }));
      // The box also shows beside finished sheets, so it must not say that nothing is drawn.
      expect(box.textContent).not.toMatch(/Nothing is drawn yet|아직 그림은 그리지/);
    });

    it('is gone once every entry is prepared', () => {
      mock.rows = [{ ...sheetRow, kind: 'character', id: 'C_MINA', label: 'Mina', docId: 'p1' }];
      wrap(<Rc3SheetsStep />);
      expect(screen.queryByTestId('sheets-prepare')).toBeNull();
    });

    it('does not show while the rows load', () => {
      mock.loading = true;
      wrap(<Rc3SheetsStep />);
      expect(screen.queryByTestId('sheets-prepare')).toBeNull();
    });

    it('stays while preparing, with its button disabled', () => {
      mock.creating = true;
      wrap(<Rc3SheetsStep />);
      const button = screen.getByText(t('rc3_sheets_creating')).closest('button') as HTMLButtonElement;
      expect(screen.getByTestId('sheets-prepare').contains(button)).toBe(true);
      expect(button.disabled).toBe(true);
    });

    it('shows the count as drawn/total', () => {
      wrap(<Rc3SheetsStep />);
      // Of what the script uses: I_CAKE, which no beat tags, is counted apart (#1182).
      expect(interpolate(t('rc3_sheets_drawn_count'), { drawn: 0, total: 3 })).toMatch(/^0\/3 /);
      expect(screen.getByText(/^0\/3 /)).toBeTruthy();
    });
  });

  describe('sheets step draw all (#1158)', () => {
    const mock = sheetsMock as Record<string, unknown>;
    const draw = vi.fn(async () => {});
    const prepared = [
      { ...sheetRow, kind: 'character', id: 'C_MINA', label: 'Mina', docId: 'p1' },
      { ...sheetRow, kind: 'background', id: 'L_CAFE', label: 'Cafe', docId: 'b1' },
      { ...sheetRow, kind: 'item', id: 'I_SWORD', label: 'Moon Sword', docId: 'p2' },
      { ...sheetRow, kind: 'item', id: 'I_CAKE', label: 'Cake', docId: 'p3', imageRef: 'https://cdn/cake.png' },
    ];
    const drawAll = (count: number) => interpolate(t('rc3_sheets_draw_all'), { count });
    beforeEach(() => {
      upstream.value = { ...empty, runs: [run], run };
      mock.rows = prepared;
      mock.draw = draw;
      sheetsMock.states = {};
      draw.mockClear();
    });
    afterEach(() => {
      for (const key of ['rows', 'draw', 'styleText']) delete mock[key];
      sheetsMock.states = {};
    });

    it('is not offered while an entry still needs preparing, nor when nothing remains', () => {
      mock.rows = [...prepared, { ...sheetRow, kind: 'item', id: 'I_NEW', label: 'New', docId: null }];
      const view = wrap(<Rc3SheetsStep />);
      expect(screen.queryByText(drawAll(3))).toBeNull();
      view.unmount();
      mock.rows = [prepared[3]];
      wrap(<Rc3SheetsStep />);
      expect(screen.queryByText(drawAll(0))).toBeNull();
    });

    it('asks first, with the split and the cost, then draws only the entries without a picture', async () => {
      wrap(<Rc3SheetsStep />);
      fireEvent.click(screen.getByText(drawAll(3)));
      const details = await screen.findByTestId('draw-all-details');
      expect(details.textContent).toContain(interpolate(t('rc3_sheets_draw_all_split'), { characters: 1, places: 1, props: 1 }));
      expect(details.textContent).toContain(t('rc3_sheets_draw_all_cost'));
      expect(details.textContent).not.toContain(t('rc3_sheets_draw_all_no_style'));
      expect(draw).not.toHaveBeenCalled();
      fireEvent.click(within(screen.getByRole('alertdialog')).getByText(t('rc3_sheets_draw')));
      await waitFor(() => expect(draw).toHaveBeenCalledTimes(3));
      const drawn = (draw.mock.calls as unknown as Array<[{ id: string }]>).map(([r]) => r.id);
      expect(drawn.sort()).toEqual(['C_MINA', 'I_SWORD', 'L_CAFE']);
    });

    it('draws nothing when cancelled, and warns when no style is set', async () => {
      mock.styleText = '';
      wrap(<Rc3SheetsStep />);
      fireEvent.click(screen.getByText(drawAll(3)));
      expect((await screen.findByTestId('draw-all-details')).textContent).toContain(t('rc3_sheets_draw_all_no_style'));
      fireEvent.click(within(screen.getByRole('alertdialog')).getByText(t('cancel')));
      await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull());
      expect(draw).not.toHaveBeenCalled();
    });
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
      expect(screen.getByText('Cafe', { selector: 'span' })).toBeTruthy();
      expect(screen.getByText('Park', { selector: 'span' })).toBeTruthy();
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
      expect(screen.queryByRole('textbox', { name: /그림 지시문|Drawing instructions/ })).toBeNull();
      expect(screen.queryByText(t('rc3_sheets_references'))).toBeNull();
      fireEvent.click(screen.getByText(t('rc3_sheets_edit_close')));
      open(2); // item
      expect(screen.getByText(t('rc3_sheets_references'))).toBeTruthy();
    });

    it('has no prompt box, saves a description on blur, and only when it changed (#1097)', () => {
      wrap(<Rc3SheetsStep />);
      open(0);
      expect(screen.queryByRole('textbox', { name: /그림 지시문|Drawing instructions/ })).toBeNull();
      const description = screen.getByLabelText(t('rc3_sheets_description')) as HTMLTextAreaElement;
      fireEvent.blur(description);
      expect(sheetsMock.saveDescription).not.toHaveBeenCalled();
      fireEvent.change(description, { target: { value: 'new text' } });
      fireEvent.blur(description);
      expect(sheetsMock.saveDescription).toHaveBeenCalledWith(expect.objectContaining({ id: 'C_MINA' }), 'new text');
      expect(sheetsMock.savePrompt).not.toHaveBeenCalled();
    });

    it('lists a character reference with its count and removes it', () => {
      wrap(<Rc3SheetsStep />);
      open(0);
      expect(screen.getByText(interpolate(t('rc3_sheets_references_count'), { n: 1, max: 4 }))).toBeTruthy();
      // S3-005 final pass: each remove button says which reference it removes.
      fireEvent.click(screen.getByLabelText(interpolate(t('rc3_sheets_references_remove_n'), { n: 1 })));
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

    it('asks for a new description, not Remove and draw, when removing the sentences leaves nothing', () => {
      sheetsMock.states = {
        'background:L_CAFE': {
          status: 'failed',
          error: 'has a person',
          personSentences: ['A building, a man sits there.'],
          personNothingLeft: true,
        },
      };
      wrap(<Rc3SheetsStep />);
      expect(screen.getByText('A building, a man sits there.')).toBeTruthy();
      expect(screen.getByText(t('rc3_sheets_person_nothing_left'))).toBeTruthy();
      expect(screen.queryByText(t('rc3_sheets_person_remove_draw'))).toBeNull();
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

  it('#1097: the card has no Korean reading of the prompt and no show-original toggle', async () => {
    wrap(<Rc3SheetsStep />);
    open(0);
    act(() => FakeIntersectionObserver.fireAll());
    expect(screen.queryByTestId('sheet-reading-C_MINA')).toBeNull();
    expect(screen.queryByTestId('rc3-show-original')).toBeNull();
    expect(screen.queryByText(t('rc3_language_reading'))).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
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

  it('#1097: a prompt the PD edited earlier is not shown; the card says it is still used, with the way back', () => {
    sheets.rows = [mina({ prompt: 'Edited English prompt.', promptBasis: 'a description', promptSourceKo: '내가 쓴 프롬프트' })];
    wrap(<Rc3SheetsStep />);
    open();

    expect(screen.queryByDisplayValue('Edited English prompt.')).toBeNull();
    expect(screen.queryByDisplayValue('내가 쓴 프롬프트')).toBeNull();
    expect(screen.getByTestId('sheet-prompt-in-use-C_MINA')).toBeTruthy();
    expect(screen.getByText(t('rc3_sheets_prompt_rebuild'))).toBeTruthy();
    expect(screen.queryByTestId('sheet-reading-C_MINA')).toBeNull();
  });

  it('#1097: a row whose prompt save was refused offers Rebuild, the only way back without the prompt box', () => {
    sheets.rows = [mina()];
    (sheets as Record<string, unknown>).unsavedPrompt = () => ({ text: 'stripped prompt', failed: true, refused: true });
    try {
      wrap(<Rc3SheetsStep />);
      open();
      expect(screen.queryByTestId('sheet-prompt-in-use-C_MINA')).toBeNull();
      fireEvent.click(screen.getByText(t('rc3_sheets_prompt_rebuild')));
      expect(sheets.rebuildPrompt).toHaveBeenCalledWith(expect.objectContaining({ id: 'C_MINA' }));
    } finally {
      delete (sheets as Record<string, unknown>).unsavedPrompt;
    }
  });

  it('#1097: an unedited row shows neither the note nor Rebuild', () => {
    sheets.rows = [mina()];
    wrap(<Rc3SheetsStep />);
    open();
    expect(screen.queryByTestId('sheet-prompt-in-use-C_MINA')).toBeNull();
    expect(screen.queryByText(t('rc3_sheets_prompt_rebuild'))).toBeNull();
  });

  it('#1097: no Korean badge on the row or the card, even when the next prompt or a stored edit carries Korean', () => {
    sheets.rows = [mina(), mina({ id: 'C_JIN', label: 'Jin', prompt: '은빛 머리카락의 소녀', promptBasis: 'a description', promptSourceKo: null })];
    sheets.defaultPrompt = () => 'Character sheet. 은빛 머리카락과 푸른 눈을 가진 소녀.';
    wrap(<Rc3SheetsStep />);
    open();
    expect(screen.queryByText(new RegExp(t('rc3_language_flag').split('(')[0].trim()))).toBeNull();
    for (const id of ['row-lang-flag-C_MINA', 'sheet-lang-flag-C_MINA', 'row-lang-flag-C_JIN']) expect(screen.queryByTestId(id)).toBeNull();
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

  it('C-12 (C12-R-M4): a current sheet drawn from the approved record says so and never warns of an older description', () => {
    const fromRecord = {
      schema: 'rc4.sheet_from_record.v1',
      source: { recordKey: 'rec_1', stateKey: 'st_age', version: 3, digest: 'd', faceHiddenBy: [] },
      fallback: null,
    };
    sheets.rows = [mina({ currentDraw: { ...draw('https://cdn/cur.webp', 'hair silver; wearing a red coat.'), fromRecord } })];
    wrap(<Rc3SheetsStep />);
    expect(screen.getByTestId('sheet-current-record-C_MINA').textContent).toBe(
      interpolate(t('rc3_sheets_history_from_record'), { version: '3' })
    );
    expect(screen.queryByTestId('sheet-current-older-C_MINA')).toBeNull();
    cleanup();
    // A card-drawn sheet from an older description warns as before, with no record note.
    sheets.rows = [mina({ currentDraw: draw('https://cdn/cur.webp', 'older text') })];
    wrap(<Rc3SheetsStep />);
    expect(screen.getByTestId('sheet-current-older-C_MINA')).toBeTruthy();
    expect(screen.queryByTestId('sheet-current-record-C_MINA')).toBeNull();
  });

  it('CC-14: with picture pins on, a sheet drawn from an older approved version than the one approved now says so', async () => {
    const fromRecord = {
      schema: 'rc4.sheet_from_record.v1',
      source: { recordKey: 'rec_1', stateKey: 'st_age', version: 3, digest: 'd', faceHiddenBy: [] },
      fallback: null,
    };
    const list = (approvedVersion: number) => ({
      records: [{ recordKey: 'rec_1', readable: true, changeable: true, content: null, approvedVersion, pendingVersion: null,
        decisions: 2, waiting: [], approvedParts: [] }],
      more: false, questions: [], available: { read: true, change: false, approve: false, answer: false, start: false },
    });
    const answer = (approvedVersion: number) =>
      vi.fn(async (url: string) => ({
        ok: true,
        json: async () => (String(url).startsWith('/api/rc3-step3-records') && !String(url).includes('/cast') ? list(approvedVersion) : { pins: [], scenes: [], results: [] }),
      }));
    sheets.rows = [mina({ currentDraw: { ...draw('https://cdn/cur.webp', 'x'), fromRecord } })];
    rc3Config.value = { step3Foundation: true, step3Records: true, picturePins: true };
    vi.stubGlobal('fetch', answer(4));
    wrap(<Rc3SheetsStep />);
    expect((await screen.findByTestId('sheet-current-record-older-C_MINA')).textContent).toBe(
      interpolate(t('rc3_s3fx_sheet_older_version'), { version: '3', now: '4' })
    );
    cleanup();
    // The same version: no line. Pins off (the switch off): no line either, whatever the record says.
    vi.stubGlobal('fetch', answer(3));
    wrap(<Rc3SheetsStep />);
    await screen.findByTestId('step3-records');
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(screen.queryByTestId('sheet-current-record-older-C_MINA')).toBeNull();
    cleanup();
    rc3Config.value = { step3Foundation: true, step3Records: true };
    vi.stubGlobal('fetch', answer(4));
    wrap(<Rc3SheetsStep />);
    await screen.findByTestId('step3-records');
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(screen.queryByTestId('sheet-current-record-older-C_MINA')).toBeNull();
    expect(screen.getByTestId('sheet-current-record-C_MINA')).toBeTruthy();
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

describe('voices on the character cards (VC P-1..P-3)', () => {
  const sheets = sheetsMock as unknown as Record<string, unknown>;
  const character = (id: string, label: string, docId: string) => ({ ...sheetRow, kind: 'character', id, label, docId });
  const voice = (over: Record<string, unknown>) => ({
    status: 'draft', version: 1, role: 'main', history: [], references: [],
    voice: { providerVoiceId: 'v', origin: 'premade', model: 'eleven_v3' }, ...over,
  });
  const base = voice({ docId: 'd-base', characterKey: 'name:Narin', displayName: 'Narin', names: ['Narin'],
    variantIds: ['C_NARIN_CHILD', 'C_NARIN_PRESENT', 'C_NARIN_CHILD_DREAM'] });
  const child = voice({ docId: 'd-child', characterKey: 'name:Narin#age:pre_teen', baseKey: 'name:Narin', stage: 'pre_teen',
    displayName: 'Narin', variantIds: ['C_NARIN_CHILD_DREAM'] });
  const adult = voice({ docId: 'd-adult', characterKey: 'name:Narin#age:young_adult', baseKey: 'name:Narin',
    stage: 'young_adult', displayName: 'Narin', status: 'approved', variantIds: ['C_NARIN_PRESENT'] });
  const min = voice({ docId: 'd-min', characterKey: 'name:Min', displayName: 'Min', names: ['Min'], variantIds: ['C_MIN'] });
  const jae = voice({ docId: 'd-jae', characterKey: 'name:Jae', displayName: 'Jae', names: ['Jae'], variantIds: ['C_JAE'] });

  beforeEach(() => {
    voiceFlags.bible = true;
    upstream.value = { ...empty, runs: [run], run };
    sheets.rows = [
      character('C_NARIN_CHILD_DREAM', 'Narin', 'p1'),
      character('C_NARIN_PRESENT', 'Narin', 'p2'),
      character('C_MIN', 'Min', 'p3'),
      { ...sheetRow, kind: 'background', id: 'L_CAFE', label: 'Cafe', docId: null, inGlossary: false },
    ];
    voiceProfiles.value = [base, child, adult, min, jae];
  });
  afterEach(() => {
    voiceFlags.bible = false;
    voiceProfiles.value = [];
    delete sheets.rows;
  });

  it('each character card shows its own voice, by age', () => {
    wrap(<Rc3SheetsStep />);
    const childCard = within(screen.getByTestId('character-voice-C_NARIN_CHILD_DREAM'));
    expect(childCard.getByTestId('voice-row-name-name:Narin#age:pre_teen').textContent).toBe(t('rc3_voice_stage_pre_teen'));
    const adultCard = within(screen.getByTestId('character-voice-C_NARIN_PRESENT'));
    expect(adultCard.getByTestId('voice-row-name-name:Narin#age:young_adult').textContent).toBe(t('rc3_voice_stage_young_adult'));
    expect(within(screen.getByTestId('character-voice-C_MIN')).getByTestId('voice-row-name-name:Min').textContent).toBe('Min');
    // One profile per card here: nothing is shared, and places get no voice.
    expect(screen.queryByTestId('character-voice-shared-C_MIN')).toBeNull();
    expect(screen.queryByTestId('character-voice-L_CAFE')).toBeNull();
  });

  it('cards that share one profile say which other cards use it (P-2)', () => {
    voiceProfiles.value = [base, min];
    wrap(<Rc3SheetsStep />);
    const shared = screen.getByTestId('character-voice-shared-C_NARIN_CHILD_DREAM').textContent ?? '';
    expect(shared).toContain('Narin');
    expect(screen.getByTestId('character-voice-shared-C_NARIN_PRESENT')).toBeTruthy();
    expect(screen.queryByTestId('character-voice-shared-C_MIN')).toBeNull();
  });

  it('the series section is folded under the cards (owner, 2026-12-19) and shows only the voices no card shows (P-3)', () => {
    wrap(<Rc3SheetsStep />);
    const section = screen.getByTestId('rc3-voice-settings');
    const firstCard = screen.getByTestId('character-voice-C_NARIN_CHILD_DREAM');
    expect(firstCard.compareDocumentPosition(section) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByRole('button', { name: t('rc3_card_more_voices') }).getAttribute('aria-expanded')).toBe('false');
    const inSection = within(section);
    expect(inSection.getByTestId('voice-bible-seed')).toBeTruthy();
    expect(inSection.getByTestId('voice-bible-on-cards').textContent).toBe(t('rc3_voice_cards_note'));
    // Jae has no card; Narin's unknown-age profile stays, labelled; nothing a card shows is repeated.
    expect(inSection.getByTestId('voice-profile-name:Jae')).toBeTruthy();
    expect(inSection.getByTestId('voice-row-name-name:Narin').textContent).toBe(t('rc3_voice_stage_unknown'));
    expect(inSection.queryByTestId('voice-profile-name:Min')).toBeNull();
    expect(inSection.queryByTestId('voice-profile-name:Narin#age:pre_teen')).toBeNull();
    expect(inSection.queryByTestId('voice-profile-name:Narin#age:young_adult')).toBeNull();
    // The counts still cover the whole series.
    expect(inSection.getByTestId('voice-bible-counts').textContent).toBe(
      interpolate(t('rc3_voice_bible_counts'), { approved: 1, total: 5 })
    );
  });

  it('without an approved run there are no cards, so every voice stays in the series section', () => {
    upstream.value = empty;
    wrap(<Rc3SheetsStep />);
    const inSection = within(screen.getByTestId('rc3-voice-settings'));
    expect(inSection.getByTestId('voice-profile-name:Min')).toBeTruthy();
    expect(inSection.getByTestId('voice-profile-name:Narin#age:pre_teen')).toBeTruthy();
    expect(inSection.queryByTestId('voice-bible-on-cards')).toBeNull();
    expect(screen.queryByTestId('character-voice-C_MIN')).toBeNull();
  });

  it('with the Voice Bible off, the cast panel stays in the series section and cards carry no voice', () => {
    voiceFlags.bible = false;
    wrap(<Rc3SheetsStep />);
    expect(within(screen.getByTestId('rc3-voice-settings')).getByTestId('voice-cast')).toBeTruthy();
    expect(screen.queryByTestId('character-voice-C_MIN')).toBeNull();
  });
});

describe('video step: Shorten the line (#1030 R8)', () => {
  it('names the run and beat, then goes to the rc3-script stage', () => {
    goToStage.mockReset();
    setSelection.mockReset();
    upstream.value = {
      ...empty, runs: [run], run, directions: [direction], direction, storyboards: [storyboard], storyboard,
    };
    wrap(<Rc3VideoStep />);
    fireEvent.click(screen.getByText('shorten'));
    expect(setSelection).toHaveBeenCalledWith({ focusBeat: { runId: 'run00001', beatId: 'B2' } });
    expect(goToStage).toHaveBeenCalledWith(40);
  });
});

describe('S3-007 R-M3: the direction pickers say why an approved direction is not offered', () => {
  // eslint-disable-next-line mithril/no-raw-hangul -- story names the test reads back, not UI copy
  const [MINA, CAFE] = ['미나', '카페'];
  const storyRun = {
    id: 'run00001',
    storyPack: { entities: [{ entity_id: 'C_MINA', display_name: MINA }], locations: [{ location_id: 'L_CAFE', display_name: CAFE }] },
  } as unknown as Rc3Run;
  const fresh = { id: 'dir00002' } as Rc3Direction;
  const redrawn = { id: 'dir00003' } as Rc3Direction;
  const stale = { id: 'dir00004' } as Rc3Direction;
  const directionSeq = { dir00002: 2, dir00003: 3, dir00004: 4 };
  const left = {
    sheets: { direction: redrawn, scriptChanged: false, changedSheets: ['CHAR:C_MINA', 'BG:L_CAFE'] },
    script: { direction: stale, scriptChanged: true, changedSheets: [] },
  };
  afterEach(() => localStorage.clear());

  for (const lang of ['ko', 'en'] as const) {
    const tr = (key: Parameters<typeof translate>[0]) => translate(key, lang);

    it(`storyboard step (${lang}): which directions are left out and why, and which one is shown instead`, () => {
      if (lang === 'en') localStorage.setItem('language_override', 'en');
      upstream.value = {
        ...empty,
        runs: [storyRun],
        run: storyRun,
        directions: [fresh],
        direction: fresh,
        directionSeq,
        unavailableDirections: [left.sheets, left.script],
        droppedDirectionId: 'dir00003',
      };
      wrap(<Rc3StoryboardStep />);
      const lines = [...screen.getByRole('status').querySelectorAll('p')].map((p) => p.textContent);
      expect(lines).toEqual([
        interpolate(tr('rc3_direction_unavailable_sheets'), { label: '#3', sheets: `${MINA}, ${CAFE}` }),
        interpolate(tr('rc3_direction_unavailable_script'), { label: '#4' }),
        interpolate(tr('rc3_direction_unavailable_shown'), { from: '#3', to: '#2' }),
        tr('rc3_direction_unavailable_remedy'),
      ]);
      expect(screen.getByRole('status').textContent).not.toMatch(/CHAR:|BG:|C_MINA|L_CAFE|dir0000/);
      // The step works on the direction it showed before: nothing else changes.
      expect(screen.getByTestId('storyboard')).toBeTruthy();
      fireEvent.click(screen.getByText(tr('rc3_step_go_direction')));
      expect(goToStage).toHaveBeenCalledWith(42);
    });

    it(`video step (${lang}): no direction left to use: the reason replaces "Approve a direction first"`, () => {
      if (lang === 'en') localStorage.setItem('language_override', 'en');
      upstream.value = { ...empty, runs: [storyRun], run: storyRun, directionSeq, unavailableDirections: [left.script] };
      wrap(<Rc3VideoStep />);
      const lines = [...screen.getByRole('status').querySelectorAll('p')].map((p) => p.textContent);
      expect(lines).toEqual([
        tr('rc3_direction_unavailable_none'),
        interpolate(tr('rc3_direction_unavailable_script'), { label: '#4' }),
        tr('rc3_direction_unavailable_remedy'),
      ]);
      expect(screen.queryByText(tr('rc3_step_approve_direction_first'))).toBeNull();
      expect(screen.queryByTestId('video')).toBeNull();
    });
  }

  it('says nothing more when every approved direction is offered', () => {
    upstream.value = { ...empty, runs: [storyRun], run: storyRun, directions: [fresh], direction: fresh, directionSeq, unavailableDirections: [] };
    wrap(<Rc3StoryboardStep />);
    expect(screen.queryByRole('status')).toBeNull();
  });
});
