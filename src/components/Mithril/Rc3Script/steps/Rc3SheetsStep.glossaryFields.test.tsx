// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- Korean names and keywords stand in for story glossary data, not UI copy */
import fs from 'fs';
import path from 'path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { stageKey } from '@/lib/rc3/voiceStages';
import { installFakeIntersectionObserver } from '../components/fakeIntersectionObserver';
import type { IdConverterEntity } from '../../services/firestore/types';
import { sameEntitySuggestions } from '../utils/sameEntity';
import { buildRc3SheetRows, type Rc3SheetRow } from '../utils/sheets';

/**
 * M1-8 (S3-103 part a), plan revision 7, section 6.2: with the M1-8 switch off, the glossary's role, age category and
 * tags (P3a) and M1-8's grouping of the left-hand list (P3b) cannot reach the Step 3 page.
 *
 * The page receives the glossary through the `useRc3Glossary` stand-in and, with M1-8 on, groups the list itself
 * (`sameEntitySuggestions`). The sheets hook stand-in supplies the card rows (built by the real `buildRc3SheetRows` from
 * the stored runs, given document IDs so that M0's identity panel renders), each card's state, the hook's actions, and
 * `sameEntity`, which only M0's identity panel reads. It never decides M1-8's grouping.
 *
 * Two renders of the same page differ only in React's per-mount `useId` values (`Workspace.tsx`), so the compared HTML
 * masks those values and nothing else.
 */

const SWITCH = 'NEXT_PUBLIC_RC3_STEP3_GLOSSARY_FIELDS_ENABLED';

const page = vi.hoisted(() => ({
  rows: [] as unknown[],
  sameEntity: undefined as unknown,
  glossary: null as unknown,
  config: null as Record<string, unknown> | null,
  identityList: null as unknown,
  upstream: {} as Record<string, unknown>,
  voiceBible: false,
  voiceProfiles: [] as unknown[],
}));
vi.mock('@/lib/rc3/useRc3Config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/rc3/useRc3Config')>();
  return { ...actual, useRc3Config: () => page.config };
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
    promptUnchanged: () => true,
    addReferences: async () => {},
    removeReference: async () => {},
    removeAndDraw: async () => {},
    restore: async () => {},
    restoring: null,
    restoreError: null,
    linkOrphan: async () => {},
    ...(page.sameEntity !== undefined ? { sameEntity: page.sameEntity } : {}),
  }),
}));
vi.mock('../hooks/useRc3Glossary', () => ({ useRc3Glossary: () => page.glossary }));
vi.mock('../hooks/useRc3Voices', () => ({
  useRc3Voices: () => ({
    picks: {},
    loaded: true,
    voiceFor: (id: string) => ({ voiceId: `auto-${id}`, picked: false }),
    pick: () => {},
  }),
}));
vi.mock('../hooks/useRc3StyleProfile', () => ({ useRc3StyleProfile: () => ({ profile: null, save: async () => {} }) }));
vi.mock('../hooks/useRc3SeriesAssets', () => ({
  useRc3SeriesAssets: () => ({ assets: null, busy: null, error: null, offerFor: () => null, apply: async () => false }),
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

const t = (key: Parameters<typeof translate>[0], lang: 'ko' | 'en' = 'ko') => translate(key, lang);

// ---------------------------------------------------------------------------------------------------------------------
// Stored runs and fixtures.

const FIX = path.join(process.cwd(), 'mithril-backend/tests/fixtures/rc3_source_checks');
type Stored = { glossary: IdConverterEntity[]; storyPack: unknown; script: unknown };
const stored = (file: string): Stored => JSON.parse(fs.readFileSync(path.join(FIX, file), 'utf8'));
const RUN_A = stored('sabangsin_paid_check.json');

const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));

/** The card rows of a stored run, as the real row builder makes them, each with a document (an entry exists). */
function rowsOf(run: Stored): Rc3SheetRow[] {
  return buildRc3SheetRows({
    script: run.script as never, storyPack: run.storyPack as never, glossary: run.glossary, props: [], backgrounds: [],
  }).map((row) => ({ ...row, docId: `doc_${row.kind}_${row.id}` }));
}

/** Rich: the stored glossary with keywords that pass section 4.2's filters on every version. */
function richGlossary(glossary: IdConverterEntity[]): IdConverterEntity[] {
  return clone(glossary).map((entity) => ({
    ...entity,
    variants: entity.variants.map((variant) => ({ ...variant, tags: ['우산', '학생', 'umbrella'] })),
  }));
}

/** Stripped: the same glossary with only `role`, `ageCategory` and `tags` deleted. */
function stripped(glossary: IdConverterEntity[]): IdConverterEntity[] {
  return clone(glossary).map((entity) => {
    const { role: _role, ...rest } = entity;
    return {
      ...rest,
      variants: entity.variants.map((variant) => {
        const { ageCategory: _age, tags: _tags, ...keep } = variant;
        return keep as typeof variant;
      }),
    };
  });
}

/** The same glossary with one person's versions split into records of their own, same name, same place. */
function splitPerson(glossary: IdConverterEntity[], name: string): IdConverterEntity[] {
  return clone(glossary).flatMap((entity) =>
    entity.name === name && entity.variants.length > 1
      ? entity.variants.map((variant) => ({ ...entity, variants: [variant] }))
      : [entity]
  );
}

/** Every boolean switch the page can read from the server config (K-7), read from the type's own source. */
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

/** React's per-mount `useId` values are the only part of two renders that may differ; nothing else is masked. */
const unmountIds = (html: string) => html.replace(/:r[0-9a-z]+:/g, ':r:');

function show(args: { glossary: IdConverterEntity[] | null; rows: Rc3SheetRow[]; keysOn: boolean; lang: 'ko' | 'en'; sameEntity?: unknown }) {
  page.glossary = args.glossary;
  page.rows = args.rows;
  page.sameEntity = args.sameEntity;
  page.config = serverConfig(args.keysOn);
  page.identityList = args.keysOn ? { rows: [], records: {}, findings: [] } : null;
  page.upstream = upstreamOf();
  window.localStorage.setItem('language_override', args.lang);
  return render(
    <LanguageProvider>
      <Rc3SheetsStep />
    </LanguageProvider>
  );
}

/** The whole page's HTML. */
function pageHtml(args: Parameters<typeof show>[0]): string {
  const { container } = show(args);
  const html = unmountIds(container.innerHTML);
  cleanup();
  return html;
}

/** The left-hand list element only (the `nav` labelled with the sheets title). */
function listOf(lang: 'ko' | 'en'): HTMLElement {
  return screen.getByRole('navigation', { name: t('rc3_sheets_title', lang) });
}

function listHtml(args: Parameters<typeof show>[0]): string {
  show(args);
  const html = unmountIds(listOf(args.lang).outerHTML);
  cleanup();
  return html;
}

beforeEach(() => {
  installFakeIntersectionObserver();
  delete process.env[SWITCH];
  page.rows = [];
  page.sameEntity = undefined;
  page.glossary = null;
  page.config = null;
  page.identityList = null;
  page.voiceBible = false;
  page.voiceProfiles = [];
  window.localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
  delete process.env[SWITCH];
});

// ---------------------------------------------------------------------------------------------------------------------
// P3a.

describe('M1-8 P3a: with M1-8 off, role, age category and tags cannot reach the page', () => {
  const rows = rowsOf(RUN_A);
  const rich = richGlossary(RUN_A.glossary);
  const bare = stripped(rich);
  // M0's versions block gets the same groups for both fixtures: they share every person record and version list.
  const groups = sameEntitySuggestions({ glossary: rich, rows });

  it('the fixtures differ in role, ageCategory and tags only, and share every person record', () => {
    expect(stripped(bare)).toEqual(bare);
    expect(stripped(rich)).toEqual(bare);
    expect(rich.map((e) => [e.name, e.type, e.variants.map((v) => [v.id, v.description, v.gender])])).toEqual(
      bare.map((e) => [e.name, e.type, e.variants.map((v) => [v.id, v.description, v.gender])])
    );
    expect(rich.some((e) => e.role) && rich.some((e) => e.variants.some((v) => v.ageCategory))).toBe(true);
    expect(sameEntitySuggestions({ glossary: bare, rows })).toEqual(groups);
    expect(groups.map((g) => g.memberIds.length)).toEqual([2, 2]);
  });

  for (const keysOn of [false, true]) {
    for (const lang of ['ko', 'en'] as const) {
      it(`gives the same page for both fixtures, every server switch ${keysOn ? 'on' : 'off'}, ${lang}`, () => {
        const sameEntity = keysOn ? groups : undefined;
        const withFields = pageHtml({ glossary: rich, rows, keysOn, lang, sameEntity });
        const without = pageHtml({ glossary: bare, rows, keysOn, lang, sameEntity });
        expect(without).toBe(withFields);
        if (keysOn) {
          // With every switch on, M0's identity panel and its versions block are on the page being compared.
          expect(withFields).toContain('data-testid="identity-same-person-C_NARIN_CHILD"');
        }
      });
    }
  }
});

// ---------------------------------------------------------------------------------------------------------------------
// P3b.

describe('M1-8 P3b: with M1-8 off, the grouping cannot reach the left-hand list', () => {
  const rows = rowsOf(RUN_A);
  const characters = rows.filter((r) => r.kind === 'character').map((r) => r.id);

  for (const keysOn of [false, true]) {
    it(`lists one entry per card in today's order, no person heading, every server switch ${keysOn ? 'on' : 'off'}`, () => {
      show({ glossary: RUN_A.glossary, rows, keysOn, lang: 'ko' });
      const list = listOf('ko');
      const buttons = Array.from(list.querySelectorAll('button'));
      expect(buttons.map((b) => b.getAttribute('title'))).toEqual(characters);
      expect(list.querySelectorAll('ul').length).toBe(1);
      expect(list.querySelectorAll(':scope > ul > li').length).toBe(characters.length);
      expect(list.querySelectorAll('[data-testid^="library-person-"]').length).toBe(0);
    });

    it(`gives the same list for one person and for that person split in two, every server switch ${keysOn ? 'on' : 'off'}`, () => {
      const split = splitPerson(RUN_A.glossary, '나린');
      expect(split.length).toBe(RUN_A.glossary.length + 1);
      expect(sameEntitySuggestions({ glossary: RUN_A.glossary, rows }).some((g) => g.entityName === '나린')).toBe(true);
      expect(sameEntitySuggestions({ glossary: split, rows }).some((g) => g.entityName === '나린')).toBe(false);
      // The hook stand-in's `sameEntity` is held at one value (absent) for both fixtures.
      const one = listHtml({ glossary: RUN_A.glossary, rows, keysOn, lang: 'ko' });
      const two = listHtml({ glossary: split, rows, keysOn, lang: 'ko' });
      expect(two).toBe(one);
    });
  }
});

// ---------------------------------------------------------------------------------------------------------------------
// With M1-8 on (CP8.2): the guarantees above are not vacuous, the grouping is the page's own, and what is shown.

const switchOn = () => vi.stubEnv(SWITCH, 'true');
const RUN_B = stored('sabangsin_runtime_444b36b9.json');
const RAIN = stored('rain_station_trailer_paid_check.json');
const ID_PATTERN = /\b[CILP]_[A-Z0-9_]+\b/;
const RAW_VALUES = /\b(main|supporting|extra|young_child|pre_teen|teenager|young_adult|middle_aged|elderly)\b/;
const RANGE = /\d+\s*[–-]\s*\d+/;

/** Every element M1-8 adds, and the texts it shows: its text, hint, aria-label and alt. */
function m18Texts(root: ParentNode): string[] {
  const elements = Array.from(
    root.querySelectorAll('[data-testid^="row-role-"], [data-testid^="row-age-"], [data-testid^="row-keywords-"], [data-testid^="library-person-"] > p')
  );
  return elements.flatMap((el) => [
    el.textContent ?? '',
    el.getAttribute('title') ?? '',
    el.getAttribute('aria-label') ?? '',
    el.getAttribute('alt') ?? '',
  ]).filter((text) => text !== '');
}

describe('M1-8 P3, not vacuous: with M1-8 on, the same comparisons see M1-8', () => {
  const rows = rowsOf(RUN_A);
  const rich = richGlossary(RUN_A.glossary);
  const bare = stripped(rich);
  const groups = sameEntitySuggestions({ glossary: rich, rows });

  for (const keysOn of [false, true]) {
    it(`P3a pages differ, every server switch ${keysOn ? 'on' : 'off'}`, () => {
      switchOn();
      const sameEntity = keysOn ? groups : undefined;
      expect(pageHtml({ glossary: bare, rows, keysOn, lang: 'ko', sameEntity })).not.toBe(
        pageHtml({ glossary: rich, rows, keysOn, lang: 'ko', sameEntity })
      );
    });

    it(`P3b lists differ for one person and for that person split in two, every server switch ${keysOn ? 'on' : 'off'}`, () => {
      switchOn();
      const one = listHtml({ glossary: RUN_A.glossary, rows, keysOn, lang: 'ko' });
      const two = listHtml({ glossary: splitPerson(RUN_A.glossary, '나린'), rows, keysOn, lang: 'ko' });
      expect(two).not.toBe(one);
      expect(one).toContain('data-testid="library-person-C_NARIN_CHILD"');
      expect(two).not.toContain('data-testid="library-person-C_NARIN_CHILD"');
    });
  }

  it('the grouping does not come from the hook: with the hook\'s sameEntity disagreeing, the list follows the glossary', () => {
    switchOn();
    const decoy = [{ entityName: 'Decoy', memberIds: ['C_NARIN_CHILD', 'C_EUNHO_PRESENT'] }];
    show({ glossary: RUN_A.glossary, rows, keysOn: true, lang: 'ko', sameEntity: decoy });
    const list = listOf('ko');
    const headings = Array.from(list.querySelectorAll('[data-testid^="library-person-"] > p')).map((p) => p.textContent);
    expect(headings).toEqual([
      interpolate(t('rc3_sheets_person_group'), { name: '나린', count: 2 }),
      interpolate(t('rc3_sheets_person_group'), { name: '백은호', count: 2 }),
    ]);
    cleanup();
    // And no group where the glossary has none, whatever the hook says.
    const split = splitPerson(RUN_A.glossary, '나린');
    show({ glossary: split, rows, keysOn: true, lang: 'ko', sameEntity: sameEntitySuggestions({ glossary: RUN_A.glossary, rows }) });
    expect(listOf('ko').querySelector('[data-testid="library-person-C_NARIN_CHILD"]')).toBeNull();
    expect(listOf('ko').querySelector('[data-testid="library-person-C_EUNHO_CHILD"]')).not.toBeNull();
  });

  it('with no glossary, the page is the same as with the switch off', () => {
    const off = pageHtml({ glossary: null, rows, keysOn: false, lang: 'ko' });
    switchOn();
    expect(pageHtml({ glossary: null, rows, keysOn: false, lang: 'ko' })).toBe(off);
  });
});

describe('M1-8 on: role, age group and keywords on the cards (OQ-3, OQ-4, OQ-5)', () => {
  for (const lang of ['ko', 'en'] as const) {
    it(`shows the exact words, with the hint, on character cards; keywords only on places and props (${lang})`, () => {
      switchOn();
      const rows = rowsOf(RUN_A);
      show({ glossary: richGlossary(RUN_A.glossary), rows, keysOn: false, lang });
      const hint = t('rc3_sheets_glossary_fact_hint', lang);
      const cases: Array<[string, string, string]> = [
        ['C_NARIN_CHILD', 'rc3_sheets_role_main', 'pre_teen'],
        ['C_NARIN_PRESENT', 'rc3_sheets_role_main', 'young_adult'],
        ['C_EUNHO_CHILD', 'rc3_sheets_role_main', 'pre_teen'],
        ['C_EUNHO_PRESENT', 'rc3_sheets_role_main', 'young_adult'],
      ];
      for (const [id, roleKey, age] of cases) {
        const role = screen.getByTestId(`row-role-${id}`);
        expect(role.textContent).toBe(t(roleKey as Parameters<typeof t>[0], lang));
        expect(role.getAttribute('title')).toBe(hint);
        const mark = screen.getByTestId(`row-age-${id}`);
        expect(mark.textContent).toBe(t(stageKey(age), lang));
        expect(mark.getAttribute('title')).toBe(hint);
        const keywords = screen.getByTestId(`row-keywords-${id}`);
        expect(keywords.textContent).toBe(`${t('rc3_sheets_keywords', lang)}우산학생umbrella`);
      }
      for (const id of rows.filter((r) => r.kind !== 'character').map((r) => r.id)) {
        expect(screen.queryByTestId(`row-role-${id}`), id).toBeNull();
        expect(screen.queryByTestId(`row-age-${id}`), id).toBeNull();
        expect(screen.getByTestId(`row-keywords-${id}`).textContent).toBe(`${t('rc3_sheets_keywords', lang)}우산학생umbrella`);
      }
      const texts = m18Texts(document.body);
      expect(texts.length).toBeGreaterThan(10);
      for (const text of texts) {
        expect(text, text).not.toMatch(ID_PATTERN);
        expect(text, text).not.toMatch(RAW_VALUES);
        expect(text, text).not.toMatch(RANGE);
        expect(text).not.toContain(t('rc3_voice_stage_unknown', lang));
      }
    });
  }

  it('the six age groups read as the Voice Bible\'s words, with no number range', () => {
    switchOn();
    const ages = ['young_child', 'pre_teen', 'teenager', 'young_adult', 'middle_aged', 'elderly'];
    const glossary = ages.map((age, i) => ({
      name: `P${i}`, type: 'CHARACTER', role: 'supporting', variants: [{ id: `C_P${i}`, description: '', tags: [], ageCategory: age }],
    })) as unknown as IdConverterEntity[];
    const rows = ages.map((_, i) => ({ ...rowsOf(RUN_A)[0], id: `C_P${i}`, label: `P${i}`, docId: `doc_${i}` }));
    for (const lang of ['ko', 'en'] as const) {
      show({ glossary, rows, keysOn: false, lang });
      ages.forEach((age, i) => {
        const text = screen.getByTestId(`row-age-C_P${i}`).textContent ?? '';
        expect(text).toBe(t(stageKey(age), lang));
        // Review L6: never the Voice Bible's "unknown" word for a known age group.
        expect(text).not.toBe(t('rc3_voice_stage_unknown', lang));
        expect(text).not.toMatch(RANGE);
        expect(screen.getByTestId(`row-role-C_P${i}`).textContent).toBe(t('rc3_sheets_role_supporting', lang));
      });
      cleanup();
    }
  });

  it('a missing or unknown age shows no mark, never "Age unknown"; a card with nothing stated shows nothing', () => {
    switchOn();
    const rows = rowsOf(RAIN);
    const glossary = clone(RAIN.glossary);
    glossary.push({ name: 'Ghost', type: 'CHARACTER', variants: [{ id: 'C_GHOST', description: '', tags: [] }] } as unknown as IdConverterEntity);
    glossary.push({ name: 'Old', type: 'CHARACTER', role: 'boss', variants: [{ id: 'C_ODD', description: '', tags: [], ageCategory: 'ancient' }] } as unknown as IdConverterEntity);
    const extra = [
      { ...rows[0], id: 'C_GHOST', label: 'Ghost', docId: 'doc_ghost' },
      { ...rows[0], id: 'C_ODD', label: 'Old', docId: 'doc_odd' },
    ];
    for (const lang of ['ko', 'en'] as const) {
      const { container } = show({ glossary, rows: [...rows, ...extra], keysOn: false, lang });
      // 서윤: main, age not stated.
      expect(screen.getByTestId('row-role-C_SEOYOON_PRESENT').textContent).toBe(t('rc3_sheets_role_main', lang));
      expect(screen.queryByTestId('row-age-C_SEOYOON_PRESENT')).toBeNull();
      expect(screen.getByTestId('row-age-C_MINJAE_PRESENT').textContent).toBe(t('rc3_voice_stage_teenager', lang));
      expect(screen.getByTestId('row-role-C_MINJAE_FATHER_PRESENT').textContent).toBe(t('rc3_sheets_role_supporting', lang));
      for (const id of ['C_GHOST', 'C_ODD']) {
        expect(screen.queryByTestId(`row-role-${id}`), id).toBeNull();
        expect(screen.queryByTestId(`row-age-${id}`), id).toBeNull();
        expect(screen.queryByTestId(`row-keywords-${id}`), id).toBeNull();
      }
      // Empty keyword lists show no keyword line; nothing reads "Age unknown" anywhere.
      expect(container.querySelectorAll('[data-testid^="row-keywords-"]').length).toBe(0);
      expect(container.textContent).not.toContain(t('rc3_voice_stage_unknown', lang));
      cleanup();
    }
  });

  it('keywords: at most six, then how many more, after the filters (name, version word, ID-like, long)', () => {
    switchOn();
    const glossary = clone(RUN_A.glossary);
    // The child version: its version word is 어린 시절 / child (the ID ends in CHILD).
    const child = glossary.find((e) => e.name === '나린')!.variants.find((v) => v.id === 'C_NARIN_CHILD')!;
    child.tags = ['나 린', '어린시절', 'child', 'C_NARIN', 'x'.repeat(21), 'k1', 'k2', 'k3', 'k4', 'k5', 'k6', 'k7', 'k8', 'k1'];
    const id = child.id;
    for (const lang of ['ko', 'en'] as const) {
      show({ glossary, rows: rowsOf(RUN_A), keysOn: false, lang });
      expect(screen.getByTestId(`row-keywords-${id}`).textContent).toBe(
        `${t('rc3_sheets_keywords', lang)}k1k2k3k4k5k6${interpolate(t('rc3_sheets_keywords_more', lang), { count: 2 })}`
      );
      cleanup();
    }
  });

  it('K-2: with the Voice Bible and voice stages on, the age mark and the voice area say the same words', () => {
    switchOn();
    page.voiceBible = true;
    page.voiceProfiles = [
      {
        docId: 'v1', characterKey: 'narin#age:young_adult', displayName: '나린', variantIds: ['C_NARIN_PRESENT'], status: 'approved',
        version: 1, stage: 'young_adult', baseKey: 'narin',
      },
    ];
    for (const lang of ['ko', 'en'] as const) {
      show({ glossary: RUN_A.glossary, rows: rowsOf(RUN_A), keysOn: false, lang });
      const mark = screen.getByTestId('row-age-C_NARIN_PRESENT').textContent ?? '';
      const voice = screen.getByTestId('character-voice-C_NARIN_PRESENT');
      expect(mark).toBe(t('rc3_voice_stage_young_adult', lang));
      expect(voice.textContent).toContain(mark);
      cleanup();
    }
  });
});

describe('M1-8 on: the list grouped by person', () => {
  for (const lang of ['ko', 'en'] as const) {
    it(`groups the versions of one person under the person's name, first card unchanged (${lang})`, () => {
      const rows = rowsOf(RUN_A);
      const openCard = () => Array.from(document.querySelectorAll('article')).filter((a) => !a.classList.contains('hidden'));
      show({ glossary: RUN_A.glossary, rows, keysOn: false, lang });
      const openOff = openCard().map((a) => a.querySelector('header span[title]')?.getAttribute('title'));
      cleanup();
      switchOn();
      show({ glossary: RUN_A.glossary, rows, keysOn: false, lang });
      const list = listOf(lang);
      const people = Array.from(list.querySelectorAll('[data-testid^="library-person-"]'));
      expect(people.map((p) => p.getAttribute('data-testid'))).toEqual(['library-person-C_NARIN_CHILD', 'library-person-C_EUNHO_CHILD']);
      const heading = interpolate(t('rc3_sheets_person_group', lang), { name: '나린', count: 2 });
      expect(people[0].querySelector('p')!.textContent).toBe(heading);
      expect(people[0].querySelector('p')!.getAttribute('title')).toBe(t('rc3_sheets_person_group_hint', lang));
      // The nested list is named by the visible heading (read once, review L7).
      const headingId = people[0].querySelector('p')!.getAttribute('id');
      expect(headingId).toBeTruthy();
      expect(people[0].querySelector('ul')!.getAttribute('aria-labelledby')).toBe(headingId);
      expect(people[0].querySelector('ul')!.hasAttribute('aria-label')).toBe(false);
      expect(Array.from(list.querySelectorAll('button')).map((b) => b.getAttribute('title'))).toEqual([
        'C_NARIN_CHILD', 'C_NARIN_PRESENT', 'C_EUNHO_CHILD', 'C_EUNHO_PRESENT',
      ]);
      // The card open by default is the same as with the switch off.
      expect(openCard().map((a) => a.querySelector('header span[title]')?.getAttribute('title'))).toEqual(openOff);
      expect(openOff).toEqual(['C_NARIN_CHILD']);
      // A grouped card opens on click.
      fireEvent.click(within(people[0] as HTMLElement).getByTitle('C_NARIN_PRESENT'));
      expect(openCard().map((a) => a.querySelector('header span[title]')?.getAttribute('title'))).toEqual(['C_NARIN_PRESENT']);
      for (const text of m18Texts(list)) {
        expect(text, text).not.toMatch(ID_PATTERN);
        expect(text, text).not.toMatch(RAW_VALUES);
      }
    });
  }

  it('run B groups by record; the rain station has no group; places and props never group', () => {
    switchOn();
    show({ glossary: RUN_B.glossary, rows: rowsOf(RUN_B), keysOn: false, lang: 'ko' });
    expect(Array.from(listOf('ko').querySelectorAll('[data-testid^="library-person-"]')).map((p) => p.getAttribute('data-testid'))).toEqual([
      'library-person-C_NARIN_PRETEEN', 'library-person-C_BAEK_EUNHO_PRETEEN',
    ]);
    cleanup();
    show({ glossary: RAIN.glossary, rows: rowsOf(RAIN), keysOn: false, lang: 'ko' });
    expect(listOf('ko').querySelectorAll('[data-testid^="library-person-"]').length).toBe(0);
    cleanup();
    // Places tab: the same glossary, no grouping.
    show({ glossary: RUN_A.glossary, rows: rowsOf(RUN_A), keysOn: false, lang: 'ko' });
    const tabs = screen.getByRole('group', { name: t('rc3_sheets_title') });
    fireEvent.click(within(tabs).getByRole('button', { name: new RegExp(t('rc3_sheets_backgrounds')) }));
    expect(Array.from(listOf('ko').querySelectorAll('button')).map((b) => b.getAttribute('title'))).toEqual(
      rowsOf(RUN_A).filter((r) => r.kind === 'background').map((r) => r.id)
    );
    expect(listOf('ko').querySelectorAll('[data-testid^="library-person-"]').length).toBe(0);
  });
});

describe('M1-8 independence (OQ-1, OQ-2, M8-A4)', () => {
  it('M1-8 on does not turn any M0 part on: no "No look stated" mark, no versions block, with the server config absent', () => {
    switchOn();
    const rows = rowsOf(RUN_A).map((row) => ({ ...row, description: 'shy and quiet' }));
    page.config = null;
    window.localStorage.setItem('language_override', 'ko');
    page.glossary = RUN_A.glossary;
    page.rows = rows;
    page.sameEntity = sameEntitySuggestions({ glossary: RUN_A.glossary, rows });
    page.upstream = upstreamOf();
    render(
      <LanguageProvider>
        <Rc3SheetsStep />
      </LanguageProvider>
    );
    expect(screen.getAllByTestId(/^row-role-/).length).toBeGreaterThan(0);
    expect(screen.queryAllByTestId(/^row-no-look-/)).toEqual([]);
    expect(screen.queryAllByTestId(/^identity-same-person-/)).toEqual([]);
  });

  it('every server switch on (M0\'s three included) with M1-8 unset shows nothing of M1-8', () => {
    const { container } = show({ glossary: richGlossary(RUN_A.glossary), rows: rowsOf(RUN_A), keysOn: true, lang: 'ko' });
    expect(container.querySelectorAll('[data-testid^="row-role-"], [data-testid^="row-age-"], [data-testid^="row-keywords-"], [data-testid^="library-person-"]').length).toBe(0);
    expect(screen.getAllByTestId(/^row-no-look-|^identity-same-person-/).length).toBeGreaterThan(0);
  });
});

describe('M1-8 on: review follow-ups', () => {
  it('a person record with no name is headed in plain words, never by an ID (review L9)', () => {
    switchOn();
    const glossary = [
      {
        name: '', type: 'CHARACTER', role: 'main',
        variants: [
          { id: 'C_NONAME_CHILD', description: '', tags: [] },
          { id: 'C_NONAME_PRESENT', description: '', tags: [] },
        ],
      },
    ] as unknown as IdConverterEntity[];
    const base = rowsOf(RUN_A)[0];
    const rows = [
      { ...base, id: 'C_NONAME_CHILD', label: 'C_NONAME_CHILD', docId: 'doc_a' },
      { ...base, id: 'C_NONAME_PRESENT', label: 'C_NONAME_PRESENT', docId: 'doc_b' },
    ];
    for (const lang of ['ko', 'en'] as const) {
      show({ glossary, rows, keysOn: false, lang });
      const heading = listOf(lang).querySelector('[data-testid="library-person-C_NONAME_CHILD"] > p')!;
      expect(heading.textContent).toBe(interpolate(t('rc3_sheets_person_group_unnamed', lang), { count: 2 }));
      expect(heading.textContent).not.toMatch(ID_PATTERN);
      cleanup();
    }
  });

  it('the keyword line is a list: each keyword is its own item, named by the label (review L7)', () => {
    switchOn();
    show({ glossary: richGlossary(RUN_A.glossary), rows: rowsOf(RUN_A), keysOn: false, lang: 'ko' });
    const line = screen.getByTestId('row-keywords-C_NARIN_PRESENT');
    const list = line.querySelector('ul')!;
    expect(Array.from(list.querySelectorAll('li')).map((li) => li.textContent)).toEqual(['우산', '학생', 'umbrella']);
    const labelId = list.getAttribute('aria-labelledby')!;
    expect(line.querySelector(`[id="${labelId}"]`)!.textContent).toBe(t('rc3_sheets_keywords'));
  });
});
