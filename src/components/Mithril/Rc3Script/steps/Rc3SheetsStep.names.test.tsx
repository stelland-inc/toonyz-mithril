// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- Korean names stand in for story glossary data, not UI copy */
import fs from 'fs';
import path from 'path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { stageKey } from '@/lib/rc3/voiceStages';
import { TTS_VOICES } from '@/utils/voiceAssignment';
import { installFakeIntersectionObserver } from '../components/fakeIntersectionObserver';
import type { IdConverterEntity } from '../../services/firestore/types';
import { buildRc3SheetRows, type Rc3SheetRow } from '../utils/sheets';

/**
 * Step 3 raw-ID follow-up (owner decision OQ-7; plan STEP3_RAW_ID_FOLLOWUP_PLAN_2026-11-26, approved Q1 to Q8),
 * section 7.2: the page names every card readably, shows no raw ID in any text, hover text, accessible name, alt text,
 * placeholder or option (except the folded technical details), and keeps every value it writes. The stand-ins are those
 * of the M1-8 page test (`Rc3SheetsStep.glossaryFields.test.tsx`).
 */

const page = vi.hoisted(() => ({
  rows: [] as unknown[],
  sameEntity: undefined as unknown,
  glossary: null as unknown,
  config: null as Record<string, unknown> | null,
  identityList: null as unknown,
  upstream: {} as Record<string, unknown>,
  voiceBible: false,
  voiceProfiles: [] as unknown[],
  linkOrphan: null as unknown as (row: unknown, docId: string) => Promise<void>,
}));
vi.mock('@/lib/rc3/useRc3Config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/rc3/useRc3Config')>();
  return { ...actual, useRc3Config: () => page.config, useRc3ProjectConfig: () => page.config };
});
vi.mock('../hooks/useRc3Identity', () => ({
  useRc3Identity: () => ({
    list: page.identityList,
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
    enabled: true,
    approver: { id: 'u1', name: 'PD' },
    stageIdOf: (key: string) => ({ 'rc3-script': 40, 'rc3-sheets': 41, 'rc3-direction': 42, 'rc3-storyboard': 43 })[key],
    goToStage: () => {},
    rc3Selection: { partIndex: null, runId: null, directionId: null, storyboardId: null },
    setRc3Selection: () => {},
  }),
}));
vi.mock('../hooks/useRc3Upstream', () => ({ useRc3Upstream: () => page.upstream }));
vi.mock('../hooks/useRc3Sheets', () => ({
  MAX_REFERENCES: 4,
  rowKey: (r: { kind: string; id: string }) => `${r.kind}:${r.id}`,
  useRc3Sheets: () => ({
    rows: page.rows,
    loading: false,
    creating: false,
    error: null,
    states: {},
    styleText: 'webtoon style',
    refresh: async () => {},
    createEntries: async () => {},
    draw: async () => {},
    defaultPrompt: () => 'default prompt',
    nextDrawing: (row: { referenceImageRefs: string[] }) => ({
      promptText: 'default prompt', edited: false, prompt: 'default prompt', references: row.referenceImageRefs, anchor: null,
      identity: { status: 'none' }, notSent: [],
    }),
    saveDescription: async () => {},
    descriptionUnchanged: () => true,
    savePrompt: async () => {},
    rebuildPrompt: async () => {},
    unsavedPrompt: () => null,
    addReferences: async () => {},
    removeReference: async () => {},
    removeAndDraw: async () => {},
    restore: async () => {},
    restoring: null,
    restoreError: null,
    linkOrphan: (row: unknown, docId: string) => page.linkOrphan(row, docId),
    ...(page.sameEntity !== undefined ? { sameEntity: page.sameEntity } : {}),
  }),
}));
vi.mock('../hooks/useRc3Glossary', () => ({ useRc3Glossary: () => page.glossary }));
// As the real hook does (`rc3ResolveVoice`), every card gets a listed voice, so the picker names it.
vi.mock('../hooks/useRc3Voices', async () => {
  const { rc3AutomaticVoice } = await import('@/lib/rc3/voices');
  return {
    useRc3Voices: () => ({
      picks: {},
      loaded: true,
      voiceFor: (id: string) => ({ voiceId: rc3AutomaticVoice(id), picked: false }),
      pick: () => {},
    }),
  };
});
vi.mock('../hooks/useRc3StyleProfile', () => ({ useRc3StyleProfile: () => ({ profile: null, save: async () => {} }) }));
vi.mock('../hooks/useRc3SeriesAssets', () => ({
  useRc3SeriesAssets: () => ({ assets: null, busy: null, error: null, offerFor: () => null, reuseFor: () => null, referenceFor: () => null, apply: async () => false }),
}));
vi.mock('@/lib/rc3/rc3VoiceBible', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/rc3/rc3VoiceBible')>();
  return { ...actual, isRc3VoiceBibleEnabled: () => page.voiceBible };
});
vi.mock('../hooks/useRc3VoiceProfiles', () => ({ useRc3VoiceProfiles: () => page.voiceProfiles }));
vi.mock('../components/VoiceCastPanel', () => ({ VoiceCastPanel: () => <div data-testid="voice-cast" /> }));
vi.mock('../components/RoomReviewPanel', () => ({
  RoomReviewPanel: (p: { backgroundId: string }) => <div data-testid={`room-review-${p.backgroundId}`} />,
}));

import Rc3SheetsStep from './Rc3SheetsStep';

type Lang = 'ko' | 'en';
const t = (key: Parameters<typeof translate>[0], lang: Lang = 'ko') => translate(key, lang);

const FIX = path.join(process.cwd(), 'mithril-backend/tests/fixtures/rc3_source_checks');
type Stored = { glossary: IdConverterEntity[]; storyPack: unknown; script: unknown };
const stored = (file: string): Stored => JSON.parse(fs.readFileSync(path.join(FIX, file), 'utf8'));
const RUNS: Record<string, Stored> = {
  runA: stored('sabangsin_paid_check.json'),
  runB: stored('sabangsin_runtime_444b36b9.json'),
  rain: stored('rain_station_trailer_paid_check.json'),
};

function rowsOf(run: Stored): Rc3SheetRow[] {
  return buildRc3SheetRows({
    script: run.script as never, storyPack: run.storyPack as never, glossary: run.glossary, props: [], backgrounds: [],
  }).map((row) => ({ ...row, docId: `doc_${row.kind}_${row.id}` }));
}

/** A character card as the row builder makes one, with a document. */
function card(id: string, label: string, extra: Partial<Rc3SheetRow> = {}): Rc3SheetRow {
  return {
    kind: 'character', id, label, description: '', glossaryDescription: null, prompt: null, promptSourceKo: null,
    promptBasis: null, referenceImageRefs: [], sheetDrawnAt: null, docId: `doc_${id}`, imageRef: null, inGlossary: true,
    currentDraw: null, history: [], ...extra,
  };
}

function serverConfig(on: boolean): Record<string, unknown> {
  const source = fs.readFileSync(path.join(process.cwd(), 'src/lib/rc3/useRc3Config.ts'), 'utf8');
  const body = source.slice(source.indexOf('export interface Rc3ServerConfig'), source.indexOf('let cached'));
  const keys = Array.from(body.matchAll(/^\s+(\w+)\??:\s*boolean;/gm), (m) => m[1]);
  expect(keys.length, 'the boolean switches of Rc3ServerConfig').toBeGreaterThan(10);
  return {
    qualityProfile: 'rc3.v4',
    ...Object.fromEntries(keys.map((key) => [key, on])),
    stateReview: { enabled: on, accept: on, notAcceptable: [] },
  };
}

const run = { id: 'run00001' };
const upstreamOf = () => ({
  runs: [run], run, runTags: {}, directions: [], direction: null, storyboards: [], storyboard: null, frames: [],
});

function show(args: {
  glossary: IdConverterEntity[] | null;
  rows: Rc3SheetRow[];
  keysOn: boolean;
  lang: Lang;
  sameEntity?: unknown;
  identityList?: unknown;
}) {
  page.glossary = args.glossary;
  page.rows = args.rows;
  page.sameEntity = args.sameEntity;
  page.config = serverConfig(args.keysOn);
  page.identityList = args.identityList ?? (args.keysOn ? { rows: [], records: {}, findings: [] } : null);
  page.upstream = upstreamOf();
  window.localStorage.setItem('language_override', args.lang);
  return render(
    <LanguageProvider>
      <Rc3SheetsStep />
    </LanguageProvider>
  );
}

const listOf = (lang: Lang) => screen.getByRole('navigation', { name: t('rc3_sheets_title', lang) });
/** The name a list entry shows (drawn from `data-text`) and the card header's name, by card ID. */
const listName = (id: string) => document.querySelector(`nav button[data-row-id="${id}"] [data-text]`)?.getAttribute('data-text');
const cardName = (id: string) => document.querySelector(`article header span[data-row-id="${id}"]`)?.textContent;

const ID_PATTERN = /\b[CILP]_[A-Z0-9_]+\b/;
const RAW_ENDING_KO = /\((preteen|teen|elder)\)|\b(Preteen|Teen|Elder)\b/;
/** What this plan leaves as it is (content, server text, sent text), and the folded technical details. */
const EXCLUDED = [
  '[data-testid^="row-technical-"]',
  '[data-testid^="sheet-identity-sentence-"]',
  '[data-testid^="row-keywords-"]',
  'textarea',
].join(', ');

/** Every text a reader meets: text, hover text, accessible names, alt, placeholder, option text, and `data-text`. */
function shownTexts(root: HTMLElement): string[] {
  const copy = root.cloneNode(true) as HTMLElement;
  copy.querySelectorAll(EXCLUDED).forEach((el) => el.remove());
  const out: string[] = [];
  const walker = document.createTreeWalker(copy, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = node.textContent?.trim();
    if (text) out.push(text);
  }
  for (const el of Array.from(copy.querySelectorAll('*'))) {
    for (const attr of ['title', 'aria-label', 'alt', 'placeholder', 'data-text']) {
      const value = el.getAttribute(attr);
      if (value) out.push(value);
    }
  }
  return out;
}

beforeEach(() => {
  installFakeIntersectionObserver();
  page.rows = [];
  page.sameEntity = undefined;
  page.glossary = null;
  page.config = null;
  page.identityList = null;
  page.voiceBible = false;
  page.voiceProfiles = [];
  page.linkOrphan = vi.fn(async () => {});
  window.localStorage.clear();
});
afterEach(() => {
  cleanup();
});

describe('card names (A1): run B', () => {
  it('KO: 나린 and 백은호 read with the approved words; the M1-8 headings and age marks are unchanged', () => {
    show({ glossary: RUNS.runB.glossary, rows: rowsOf(RUNS.runB), keysOn: false, lang: 'ko' });
    expect(listName('C_NARIN_PRETEEN')).toBe('나린 (초등학생 무렵)');
    expect(listName('C_NARIN_PRESENT')).toBe('나린 (현재)');
    expect(listName('C_BAEK_EUNHO_PRETEEN')).toBe('백은호 (초등학생 무렵)');
    expect(listName('C_BAEK_EUNHO_PRESENT')).toBe('백은호 (현재)');
    expect(cardName('C_NARIN_PRETEEN')).toBe('나린 (초등학생 무렵)');
    expect(cardName('C_BAEK_EUNHO_PRESENT')).toBe('백은호 (현재)');
    const entry = document.querySelector('nav button[data-row-id="C_NARIN_PRETEEN"]')!;
    expect(entry.getAttribute('aria-label')!.startsWith('나린 (초등학생 무렵), ')).toBe(true);
    const headings = Array.from(listOf('ko').querySelectorAll('[data-testid^="library-person-"] > p')).map((p) => p.textContent);
    expect(headings).toEqual([
      interpolate(t('rc3_sheets_person_group'), { name: '나린', count: 2 }),
      interpolate(t('rc3_sheets_person_group'), { name: '백은호', count: 2 }),
    ]);
    expect(screen.getByTestId('row-age-C_NARIN_PRETEEN').textContent).toBe(t(stageKey('pre_teen')));
  });

  it('EN: the English words', () => {
    show({ glossary: RUNS.runB.glossary, rows: rowsOf(RUNS.runB), keysOn: false, lang: 'en' });
    expect(listName('C_NARIN_PRETEEN')).toBe('나린 (pre-teen)');
    expect(listName('C_NARIN_PRESENT')).toBe('나린 (present)');
    expect(cardName('C_BAEK_EUNHO_PRETEEN')).toBe('백은호 (pre-teen)');
  });

  it('every card image alt is the card name', () => {
    const rows = rowsOf(RUNS.runB).map((r) => ({ ...r, imageRef: `https://cdn.test/${r.id}.png` }));
    show({ glossary: RUNS.runB.glossary, rows, keysOn: false, lang: 'ko' });
    const alt = document.querySelector('article img[src="https://cdn.test/C_NARIN_PRETEEN.png"][alt]:not([alt=""])')?.getAttribute('alt');
    expect(alt).toBe('나린 (초등학생 무렵)');
  });
});

describe('the whole page shows no raw ID (B1, B2, and every name)', () => {
  for (const [name, data] of Object.entries(RUNS)) {
    for (const keysOn of [false, true]) {
      for (const lang of ['ko', 'en'] as const) {
        it(`${name}, every server switch ${keysOn ? 'on' : 'off'}, ${lang}`, () => {
          const rows = rowsOf(data);
          show({ glossary: data.glossary, rows, keysOn, lang });
          const texts = shownTexts(document.body);
          // Not vacuous: every card's name is among the texts read.
          for (const row of rows) {
            const shown = cardName(row.id);
            expect(shown, row.id).toBeTruthy();
            expect(texts).toContain(shown!);
          }
          for (const text of texts) {
            expect(text, text).not.toMatch(ID_PATTERN);
            expect(text, text).not.toContain(' · C_');
            if (lang === 'ko') expect(text, text).not.toMatch(RAW_ENDING_KO);
          }
          // No hover text names an ID; every list entry and card name carries its ID only in `data-row-id`.
          for (const el of Array.from(document.querySelectorAll('[title]'))) {
            expect(el.getAttribute('title')).not.toMatch(ID_PATTERN);
          }
          const tabRows = rows.filter((r) => r.kind === rows[0].kind);
          // Every entry of the open tab carries its card's ID (M1-8's person groups set the order; its own tests pin it).
          expect(Array.from(listOf(lang).querySelectorAll('button[data-row-id]')).map((b) => b.getAttribute('data-row-id')).sort()).toEqual(
            tabRows.map((r) => r.id).sort()
          );
          expect(Array.from(document.querySelectorAll('article header span[data-row-id]')).map((s) => s.getAttribute('data-row-id'))).toEqual(
            ['character', 'background', 'item'].flatMap((kind) => rows.filter((r) => r.kind === kind).map((r) => r.id))
          );
        });
      }
    }
  }
});

describe('the folded technical details (B3, owner decision Q3)', () => {
  for (const lang of ['ko', 'en'] as const) {
    it(`(${lang}) each card has one, closed, naming its ID only inside`, () => {
      const rows = rowsOf(RUNS.runB);
      show({ glossary: RUNS.runB.glossary, rows, keysOn: false, lang });
      for (const row of rows) {
        const fold = screen.getByTestId(`row-technical-${row.id}`) as HTMLDetailsElement;
        expect(fold.tagName).toBe('DETAILS');
        expect(fold.open).toBe(false);
        expect(fold.querySelector('summary')!.textContent).toBe(t('rc3_sheets_technical', lang));
        expect(fold.querySelector('code')!.textContent).toBe(interpolate(t('rc3_sheets_script_id', lang), { id: row.id }));
        expect(fold.closest('article')!.querySelector('header span[data-row-id]')!.getAttribute('data-row-id')).toBe(row.id);
      }
    });
  }
});

describe('the "use a sheet drawn earlier" list (C1)', () => {
  const glossary = [
    { name: '나린', type: 'CHARACTER', variants: [{ id: 'C_NARIN_CHILD' }, { id: 'C_NARIN_PRESENT' }] },
  ] as unknown as IdConverterEntity[];
  const orphans = [
    { docId: 'docOld1', key: 'C_NARIN_CHILD', imageRef: 'https://cdn.test/old1.png' },
    { docId: 'docOld2', key: 'C_MINA_PRETEEN', imageRef: 'https://cdn.test/old2.png' },
  ];
  for (const lang of ['ko', 'en'] as const) {
    it(`(${lang}) options read names, keep the sheets' documents as values, and a choice links the same document`, () => {
      const row = card('C_NARIN_PRESENT', '나린', { docId: null, orphans });
      show({ glossary, rows: [row], keysOn: false, lang });
      const select = screen.getByTestId('row-orphans-C_NARIN_PRESENT') as HTMLSelectElement;
      expect(Array.from(select.options).map((o) => o.value)).toEqual(['', 'docOld1', 'docOld2']);
      expect(Array.from(select.options).map((o) => o.textContent)).toEqual(
        lang === 'ko'
          ? [t('rc3_sheets_use_existing_none', lang), '나린 (어린 시절)', 'Mina (초등학생 무렵)']
          : [t('rc3_sheets_use_existing_none', lang), '나린 (child)', 'Mina (pre-teen)']
      );
      fireEvent.change(select, { target: { value: 'docOld1' } });
      expect(page.linkOrphan).toHaveBeenCalledTimes(1);
      expect(page.linkOrphan).toHaveBeenCalledWith(expect.objectContaining({ id: 'C_NARIN_PRESENT' }), 'docOld1');
    });
  }
});

describe('sheet history images (D1)', () => {
  it('each earlier version is described by the card name, never the label or ID', () => {
    const history = [{ imageRef: 'https://cdn.test/h1.png', drawnAt: 1, description: '' }];
    const rows = [
      card('C_X_PRETEEN', 'C_X_PRETEEN', { history: history as never, imageRef: 'https://cdn.test/now.png' }),
      card('C_NARIN_PRETEEN', '나린', { history: history as never, imageRef: 'https://cdn.test/now2.png' }),
      card('C_NARIN_PRESENT', '나린'),
    ];
    show({ glossary: null, rows, keysOn: false, lang: 'ko' });
    const altOf = (id: string) => screen.getByTestId(`sheet-history-${id}`).querySelector('img')!.getAttribute('alt');
    expect(altOf('C_X_PRETEEN')).toBe(interpolate(t('rc3_sheets_history_image_alt'), { name: 'X (초등학생 무렵)' }));
    expect(altOf('C_NARIN_PRETEEN')).toBe(interpolate(t('rc3_sheets_history_image_alt'), { name: '나린 (초등학생 무렵)' }));
  });
});

describe('identity panel names (A4, E1): Korean CHILD and YOUNG read alike, so they are numbered, never given an ID', () => {
  const drawn = (id: string) => card(id, '레온', { imageRef: `https://cdn.test/${id}.png` });
  const rows = [drawn('C_LEON_CHILD'), drawn('C_LEON_YOUNG'), card('C_LEON_PRESENT', '레온')];
  const ids = rows.map((r) => r.id);
  const identityList = {
    rows: ids.map((id) => ({ entityId: id, name: id, sheetImageRef: `https://cdn.test/${id}.png`, usable: false, record: null, crops: null })),
    records: { C_LEON_PRESENT: { inheritsFrom: 'C_LEON_CHILD', ageNote: '', constraints: [], version: 1 } },
    findings: [],
  };
  const sameEntity = [{ entityName: '레온', memberIds: ids }];

  it('KO: the list, the versions line, the select and the saved-link line all say 모습 1 / 모습 2', () => {
    show({ glossary: null, rows, keysOn: true, lang: 'ko', sameEntity, identityList });
    expect(ids.map(listName)).toEqual(['레온 (모습 1)', '레온 (모습 2)', '레온 (현재)']);
    fireEvent.click(document.querySelector('nav button[data-row-id="C_LEON_PRESENT"]')!);
    const panel = screen.getByTestId('identity-C_LEON_PRESENT');
    expect(screen.getByTestId('identity-same-person-C_LEON_PRESENT').textContent).toContain('레온 (모습 1), 레온 (모습 2)');
    const select = within(panel).getByTestId('identity-variant-C_LEON_PRESENT') as HTMLSelectElement;
    expect(Array.from(select.options).map((o) => [o.value, o.textContent])).toEqual([
      ['', t('rc3_identity_variant_none')],
      ['C_LEON_CHILD', '레온 (모습 1)'],
      ['C_LEON_YOUNG', '레온 (모습 2)'],
    ]);
    expect(screen.getByTestId('identity-variant-hint-C_LEON_PRESENT').textContent).toBe(
      interpolate(t('rc3_identity_variant_hint'), { base: '레온 (모습 1)' })
    );
    for (const text of shownTexts(panel)) {
      expect(text, text).not.toMatch(ID_PATTERN);
      expect(text, text).not.toContain(' · ');
    }
  });

  it('EN: the English words already differ, so they stay', () => {
    show({ glossary: null, rows, keysOn: true, lang: 'en', sameEntity, identityList });
    expect(ids.map(listName)).toEqual(['레온 (child)', '레온 (young)', '레온 (present)']);
  });
});

describe('E5: Step 3 always names the identity choices the page\'s way (review L4)', () => {
  it('the base select names another card by its page name; without it the panel would read "label · ID"', () => {
    const drawn = (id: string, label: string) => card(id, label, { imageRef: `https://cdn.test/${id}.png` });
    const rows = [drawn('C_PIA', 'Pia'), drawn('C_KIM', 'Kim')];
    const identityList = {
      rows: rows.map((r) => ({ entityId: r.id, name: r.id, sheetImageRef: r.imageRef, usable: false, record: null, crops: null })),
      records: {},
      findings: [],
    };
    show({ glossary: null, rows, keysOn: true, lang: 'en', identityList });
    const select = screen.getByTestId('identity-variant-C_PIA') as HTMLSelectElement;
    expect(Array.from(select.options).map((o) => [o.value, o.textContent])).toEqual([
      ['', t('rc3_identity_variant_none', 'en')],
      ['C_KIM', listName('C_KIM')],
    ]);
    expect(listName('C_KIM')).toBe('Kim');
  });
});

describe("M1-8's keyword filter also drops Step 3's version words (R5)", () => {
  for (const lang of ['ko', 'en'] as const) {
    it(`(${lang}) a TEEN card hides "10대" and "teen", and shows its other keyword`, () => {
      const glossary = [
        {
          name: '나린',
          type: 'CHARACTER',
          role: 'main',
          variants: [
            { id: 'C_NARIN_TEEN', ageCategory: 'teenager', tags: ['10대', 'teen', '우산'] },
            { id: 'C_NARIN_PRESENT', ageCategory: 'young_adult' },
          ],
        },
      ] as unknown as IdConverterEntity[];
      show({ glossary, rows: [card('C_NARIN_TEEN', '나린'), card('C_NARIN_PRESENT', '나린')], keysOn: false, lang });
      const keywords = Array.from(screen.getByTestId('row-keywords-C_NARIN_TEEN').querySelectorAll('li')).map((li) => li.textContent);
      expect(keywords).toEqual(['우산']);
    });
  }
});

describe('the voice row on a card (I1)', () => {
  it('a profile with no age stage is named by the card name, not its stored ID', () => {
    page.voiceBible = true;
    const female = TTS_VOICES.filter((v) => v.gender === 'female');
    page.voiceProfiles = [
      {
        docId: 'vp1', characterKey: 'name:C_NARIN_PRETEEN', displayName: 'C_NARIN_PRETEEN', variantIds: ['C_NARIN_PRETEEN'],
        status: 'draft', version: 1, voice: { providerVoiceId: female[0].id, origin: 'premade' }, traits: { genderPresentation: 'female' },
      },
    ];
    show({ glossary: RUNS.runB.glossary, rows: rowsOf(RUNS.runB), keysOn: false, lang: 'ko' });
    expect(screen.getByTestId('voice-row-name-name:C_NARIN_PRETEEN').textContent).toBe('나린 (초등학생 무렵)');
    expect(screen.getByTestId('voice-select-name:C_NARIN_PRETEEN').getAttribute('aria-label')).toBe('나린 (초등학생 무렵)');
  });
});
