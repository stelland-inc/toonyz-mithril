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
 * M1-8 (S3-103 part a), plan revision 8 (owner decision of 2026-11-26: always on, no switch). The Step 3 page shows the
 * glossary's role, age group and keywords on its cards and groups one person's versions in its list, and nothing else
 * on the page changes because of them:
 * - P3a: role, age category and tags reach only M1-8's own marks;
 * - P3b: the grouping changes only the left-hand list;
 * - with no glossary, or nothing in it to show, the page shows nothing of M1-8;
 * - M1-8 turns on no M0 part, and the server's switches do not change what M1-8 shows.
 * Equality with the page before M1-8 (the base code) is checked once, outside this file (plan revision 8, P4).
 *
 * The page receives the glossary through the `useRc3Glossary` stand-in and groups the list itself
 * (`sameEntitySuggestions`). The sheets hook stand-in supplies the card rows (built by the real `buildRc3SheetRows` from
 * the stored runs, given document IDs so that M0's identity panel renders), each card's state, the hook's actions, and
 * `sameEntity`, which only M0's identity panel reads. It never decides M1-8's grouping.
 *
 * Two renders of the same page differ only in React's per-mount `useId` values (`Workspace.tsx`), so the compared HTML
 * masks those values and nothing else.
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

/** The left-hand list element only (the `nav` labelled with the sheets title). */
function listOf(lang: 'ko' | 'en'): HTMLElement {
  return screen.getByRole('navigation', { name: t('rc3_sheets_title', lang) });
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
  window.localStorage.clear();
});
afterEach(() => {
  cleanup();
});

const RUN_B = stored('sabangsin_runtime_444b36b9.json');
const RAIN = stored('rain_station_trailer_paid_check.json');
const ID_PATTERN = /\b[CILP]_[A-Z0-9_]+\b/;
const RAW_VALUES = /\b(main|supporting|extra|young_child|pre_teen|teenager|young_adult|middle_aged|elderly)\b/;
const RANGE = /\d+\s*[–-]\s*\d+/;
const M18_MARKS = '[data-testid^="row-role-"], [data-testid^="row-age-"], [data-testid^="row-keywords-"]';
const M18_ELEMENTS = `${M18_MARKS}, [data-testid^="library-person-"]`;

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

/** Every element M1-8 adds, and the texts it shows: its text, hint, aria-label and alt. */
function m18Texts(root: ParentNode): string[] {
  const elements = Array.from(root.querySelectorAll(`${M18_MARKS}, [data-testid^="library-person-"] > p`));
  return elements.flatMap((el) => [
    el.textContent ?? '',
    el.getAttribute('title') ?? '',
    el.getAttribute('aria-label') ?? '',
    el.getAttribute('alt') ?? '',
  ]).filter((text) => text !== '');
}

/**
 * The page without M1-8: its marks and keyword lines removed, and each person group unwrapped back into single entries
 * in today's order (the order of the cards, which M1-8 does not change). The base-code control (P4) holds this equal
 * to the page before M1-8.
 */
function withoutM18(root: HTMLElement): string {
  const copy = root.cloneNode(true) as HTMLElement;
  copy.querySelectorAll(M18_MARKS).forEach((el) => el.remove());
  const unwrapped = new Set<Element>();
  for (const person of Array.from(copy.querySelectorAll('[data-testid^="library-person-"]'))) {
    const members = Array.from(person.querySelectorAll(':scope > ul > li'));
    members.forEach((member) => unwrapped.add(member));
    person.replaceWith(...members);
  }
  // Step 3 raw-ID follow-up (Q3): a card's ID is in `data-row-id` (never shown), no longer in `title`.
  const order = Array.from(copy.querySelectorAll('article header span[data-row-id]')).map((el) => el.getAttribute('data-row-id'));
  const at = (item: Element) => order.indexOf(item.querySelector('button')?.getAttribute('data-row-id') ?? null);
  for (const list of Array.from(copy.querySelectorAll('nav > ul'))) {
    const items = Array.from(list.children);
    // Review L-2: only a person's unwrapped entries may move; every other entry must already be in today's order.
    const singles = items.filter((item) => !unwrapped.has(item)).map(at);
    if (singles.some((position, i) => i > 0 && position < singles[i - 1])) {
      throw new Error('M1-8 moved a single entry of the list out of today\'s order');
    }
    items.sort((a, b) => at(a) - at(b));
    for (const item of items) list.appendChild(item);
  }
  return unmountIds(copy.innerHTML);
}

/** The whole page's HTML, and the same page without M1-8. */
function pageViews(args: Parameters<typeof show>[0]): { raw: string; without: string } {
  const { container } = show(args);
  const views = { raw: unmountIds(container.innerHTML), without: withoutM18(container) };
  cleanup();
  return views;
}

// ---------------------------------------------------------------------------------------------------------------------
// P3a.

describe('M1-8 P3a: role, age category and tags reach only M1-8\'s own marks', () => {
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
      it(`outside M1-8's marks the page is the same with and without the three fields, every server switch ${keysOn ? 'on' : 'off'}, ${lang}`, () => {
        const sameEntity = keysOn ? groups : undefined;
        const withFields = pageViews({ glossary: rich, rows, keysOn, lang, sameEntity });
        const without = pageViews({ glossary: bare, rows, keysOn, lang, sameEntity });
        expect(without.without).toBe(withFields.without);
        // Not vacuous: the three fields do show, as M1-8's marks.
        expect(withFields.raw).not.toBe(without.raw);
        expect(withFields.raw).toContain('data-testid="row-role-C_NARIN_CHILD"');
        expect(without.raw).not.toContain('data-testid="row-role-');
        if (keysOn) {
          // With every switch on, M0's identity panel and its versions block are on the page being compared.
          expect(withFields.raw).toContain('data-testid="identity-same-person-C_NARIN_CHILD"');
        }
      });
    }
  }
});

// ---------------------------------------------------------------------------------------------------------------------
// P3b.

describe('M1-8 P3b: the grouping changes only the left-hand list', () => {
  const rows = rowsOf(RUN_A);

  for (const keysOn of [false, true]) {
    it(`outside the grouping the page is the same for one person and for that person split in two, every server switch ${keysOn ? 'on' : 'off'}`, () => {
      const split = splitPerson(RUN_A.glossary, '나린');
      expect(split.length).toBe(RUN_A.glossary.length + 1);
      expect(sameEntitySuggestions({ glossary: RUN_A.glossary, rows }).some((g) => g.entityName === '나린')).toBe(true);
      expect(sameEntitySuggestions({ glossary: split, rows }).some((g) => g.entityName === '나린')).toBe(false);
      // The hook stand-in's `sameEntity` is held at one value (absent) for both fixtures.
      const one = pageViews({ glossary: RUN_A.glossary, rows, keysOn, lang: 'ko' });
      const two = pageViews({ glossary: split, rows, keysOn, lang: 'ko' });
      expect(two.without).toBe(one.without);
      // Not vacuous: the grouping is there for one person only.
      expect(one.raw).toContain('data-testid="library-person-C_NARIN_CHILD"');
      expect(two.raw).not.toContain('data-testid="library-person-C_NARIN_CHILD"');
    });

    it(`with nothing to group (the rain station), the list is today's list: one entry per card, no heading, every server switch ${keysOn ? 'on' : 'off'}`, () => {
      const rainRows = rowsOf(RAIN);
      show({ glossary: RAIN.glossary, rows: rainRows, keysOn, lang: 'ko' });
      const list = listOf('ko');
      const characters = rainRows.filter((r) => r.kind === 'character').map((r) => r.id);
      expect(Array.from(list.querySelectorAll('button')).map((b) => b.getAttribute('data-row-id'))).toEqual(characters);
      expect(list.querySelectorAll('ul').length).toBe(1);
      expect(list.querySelectorAll(':scope > ul > li').length).toBe(characters.length);
      expect(list.querySelectorAll('[data-testid^="library-person-"]').length).toBe(0);
    });
  }

  it('the grouping does not come from the hook: with the hook\'s sameEntity disagreeing, the list follows the glossary', () => {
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
});

// ---------------------------------------------------------------------------------------------------------------------
// Nothing to show, and what is shown.

describe('M1-8 with nothing to show: the page shows nothing of M1-8', () => {
  const rows = rowsOf(RUN_A);

  for (const keysOn of [false, true]) {
    it(`with no glossary, no M1-8 element and a flat list in today's order, every server switch ${keysOn ? 'on' : 'off'}`, () => {
      const views = pageViews({ glossary: null, rows, keysOn, lang: 'ko' });
      expect(views.raw).not.toMatch(/data-testid="(row-role|row-age|row-keywords|library-person)-/);
      expect(views.without).toBe(views.raw);
    });

    it(`with a glossary that states no role, age or keyword and has no person in two versions, no M1-8 element, every server switch ${keysOn ? 'on' : 'off'}`, () => {
      const nothing = stripped(splitPerson(splitPerson(RUN_A.glossary, '나린'), '백은호'));
      expect(sameEntitySuggestions({ glossary: nothing, rows })).toEqual([]);
      const views = pageViews({ glossary: nothing, rows, keysOn, lang: 'en' });
      expect(views.raw).not.toMatch(/data-testid="(row-role|row-age|row-keywords|library-person)-/);
      expect(views.without).toBe(views.raw);
    });
  }
});

describe('M1-8: role, age group and keywords on the cards (OQ-3, OQ-4, OQ-5)', () => {
  for (const lang of ['ko', 'en'] as const) {
    it(`shows the exact words, with the hint, on character cards; keywords only on places and props (${lang})`, () => {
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

describe('M1-8: the list grouped by person', () => {
  for (const lang of ['ko', 'en'] as const) {
    it(`groups the versions of one person under the person's name, first card unchanged (${lang})`, () => {
      const rows = rowsOf(RUN_A);
      const openCard = () => Array.from(document.querySelectorAll('article')).filter((a) => !a.classList.contains('hidden'));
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
      expect(Array.from(list.querySelectorAll('button')).map((b) => b.getAttribute('data-row-id'))).toEqual([
        'C_NARIN_CHILD', 'C_NARIN_PRESENT', 'C_EUNHO_CHILD', 'C_EUNHO_PRESENT',
      ]);
      // The card open by default is today's first card (the first character card in the script's order).
      expect(openCard().map((a) => a.querySelector('header span[data-row-id]')?.getAttribute('data-row-id'))).toEqual([
        rows.filter((r) => r.kind === 'character')[0].id,
      ]);
      expect(rows.filter((r) => r.kind === 'character')[0].id).toBe('C_NARIN_CHILD');
      // A grouped card opens on click.
      fireEvent.click(oneByRowId(people[0] as HTMLElement, 'C_NARIN_PRESENT'));
      expect(openCard().map((a) => a.querySelector('header span[data-row-id]')?.getAttribute('data-row-id'))).toEqual(['C_NARIN_PRESENT']);
      for (const text of m18Texts(list)) {
        expect(text, text).not.toMatch(ID_PATTERN);
        expect(text, text).not.toMatch(RAW_VALUES);
      }
    });
  }

  it('run B groups by record; the rain station has no group; places and props never group', () => {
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
    expect(Array.from(listOf('ko').querySelectorAll('button')).map((b) => b.getAttribute('data-row-id'))).toEqual(
      rowsOf(RUN_A).filter((r) => r.kind === 'background').map((r) => r.id)
    );
    expect(listOf('ko').querySelectorAll('[data-testid^="library-person-"]').length).toBe(0);
  });
});

describe('M1-8 non-interference with M0 and M1-7 (revision 8)', () => {
  it('M1-8 turns no M0 part on: no "No look stated" mark, no versions block, with the server config absent', () => {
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

  it('the server\'s switches (M0\'s three, and M1-7\'s once declared in Rc3ServerConfig) do not change what M1-8 shows', () => {
    const glossary = richGlossary(RUN_A.glossary);
    const rows = rowsOf(RUN_A);
    const shown = (keysOn: boolean) => {
      const { container } = show({ glossary, rows, keysOn, lang: 'ko', sameEntity: keysOn ? sameEntitySuggestions({ glossary, rows }) : undefined });
      const elements = Array.from(container.querySelectorAll(M18_ELEMENTS)).map((el) => unmountIds(el.outerHTML));
      const m0 = screen.queryAllByTestId(/^row-no-look-|^identity-same-person-/).length;
      cleanup();
      return { elements, m0 };
    };
    const off = shown(false);
    const on = shown(true);
    expect(off.elements.length).toBeGreaterThan(0);
    expect(on.elements).toEqual(off.elements);
    // The M0 parts those switches turn on are there with them on, and not with them off.
    expect(off.m0).toBe(0);
    expect(on.m0).toBeGreaterThan(0);
  });
});

describe('M1-8: review follow-ups', () => {
  it('a person record with no name is headed in plain words, never by an ID (review L9)', () => {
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
    show({ glossary: richGlossary(RUN_A.glossary), rows: rowsOf(RUN_A), keysOn: false, lang: 'ko' });
    const line = screen.getByTestId('row-keywords-C_NARIN_PRESENT');
    const list = line.querySelector('ul')!;
    expect(Array.from(list.querySelectorAll('li')).map((li) => li.textContent)).toEqual(['우산', '학생', 'umbrella']);
    const labelId = list.getAttribute('aria-labelledby')!;
    expect(line.querySelector(`[id="${labelId}"]`)!.textContent).toBe(t('rc3_sheets_keywords'));
  });
});
