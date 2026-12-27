// @vitest-environment jsdom
/**
 * Step 3 M0, CP2.4 (S3-004 a → S3-005): the real sheets hook never orders the versions of one person.
 *
 * Owner rule (fix pass 3): look detection must not choose or rank the visual identity base. The "versions of one
 * person" buttons come from the hook's `sameEntity` memo, so a sort there would make the first button a de facto
 * recommendation. The CP0 sort simulation found three sorts inside that memo that every test passed: drawn versions
 * first, face looks first, build looks first. The older hook tests use undrawn rows and descriptions with no face or
 * build look, and the page tests replace the hook with a fake, so none of them could see such a sort.
 *
 * Here every version is a real row (a character prop, drawn or not, with its own description), the descriptions
 * rotate through every position, and the expected order is always the glossary's, forwards and reversed. The source
 * side of the same rule is in useRc3Sheets.sameEntityScan.test.ts.
 */
import { cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { IdConverterEntity, PropDocument, Rc3Run } from '../../services/firestore/types';

const m = vi.hoisted(() => ({
  getProps: vi.fn(),
  getBackgrounds: vi.fn(),
  getIdConverter: vi.fn(),
  subscribe: vi.fn(),
  untouched: vi.fn(),
}));

// The same module boundaries as useRc3Sheets.test.ts; nothing here writes, draws or calls the network.
const project = vi.hoisted(() => ({ currentProject: { styleId: null, guidedSettings: null } }));
vi.mock('@/contexts/ProjectContext', () => ({ useProject: () => project }));
const mithril = vi.hoisted(() => ({ value: { customApiKey: 'key-1', pipelineSettings: { genreHint: 'romance_fantasy' } } }));
vi.mock('../../MithrilContext', () => ({ useMithril: () => mithril.value }));
vi.mock('../../services/firestore/jobQueue', () => ({ subscribeToProjectPropDesignJobs: m.subscribe, subscribeToProjectBgJobs: () => () => {} }));
const rc3Config = vi.hoisted(() => ({ value: null as Record<string, unknown> | null }));
vi.mock('@/lib/rc3/useRc3Config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/rc3/useRc3Config')>();
  return { ...actual, useRc3Config: () => rc3Config.value };
});
vi.mock('../../services/firestore/propDesigner', () => ({
  getProps: m.getProps,
  saveProp: m.untouched,
  updatePropDesignSheetImage: m.untouched,
  updateProp: m.untouched,
  updatePropDesignSheetPrompt: m.untouched,
}));
vi.mock('../../hooks/useTranslateOnSave', () => ({ useTranslateOnSave: () => ({ save: m.untouched }) }));
vi.mock('../../services/firestore/bgSheet', () => ({
  getBackgrounds: m.getBackgrounds,
  saveBackground: m.untouched,
  updateBackgroundAngleImage: m.untouched,
  updateBackgroundReferenceData: m.untouched,
  updateBackground: m.untouched,
  updateBackgroundAnglePrompts: m.untouched,
}));
vi.mock('../../services/firestore/rc3Sheets', () => ({
  applyPropSheetDraw: m.untouched,
  applyBackgroundSheetDraw: m.untouched,
  markPropSheetDrawPending: m.untouched,
  restorePropSheet: m.untouched,
  restoreBackgroundSheet: m.untouched,
  Rc3SheetRestoreError: class Rc3SheetRestoreError extends Error {},
}));
vi.mock('../../services/firestore/idConverter', () => ({ getIdConverter: m.getIdConverter }));
vi.mock('../../services/firestore', () => ({ recordPromptProvenance: m.untouched }));
vi.mock('../../services/s3', () => ({ uploadBackgroundImage: m.untouched, uploadPropReferenceImage: m.untouched }));

import { lookOf, type LookCategory } from '@/lib/rc3/sheetLook';
import { useRc3Sheets } from './useRc3Sheets';

/**
 * One description per kind, each stating exactly one kind of look (or none). The kinds are what a ranking by look
 * would key on; `none` is a card that gets the "No look stated" mark.
 */
const KINDS = ['face', 'build', 'identity', 'outfit', 'empty', 'none'] as const;
type Kind = (typeof KINDS)[number];
const DESCRIPTIONS: Record<'en' | 'ko', Record<Kind, string>> = {
  en: {
    face: 'dimples',
    build: 'a slender build',
    identity: 'black hair, blue eyes',
    outfit: 'a red dress and leather boots',
    empty: '',
    none: 'shy and quiet',
  },
  ko: {
    face: '갸름한 얼굴',
    build: '마른 체형',
    identity: '검은 머리, 파란 눈',
    outfit: '교복 차림',
    empty: '',
    none: '소심한 성격',
  },
};
const CATEGORY: Record<Kind, LookCategory[]> = {
  face: ['face'],
  build: ['build'],
  identity: ['identity'],
  outfit: ['outfit'],
  empty: [],
  none: [],
};

/**
 * Six versions of one person, in a glossary order that is neither alphabetical nor reverse alphabetical, so an
 * order by ID is visible too.
 */
const IDS = ['C_PIA_TEEN', 'C_PIA', 'C_PIA_OLD', 'C_PIA_CHILD', 'C_PIA_YOUNG', 'C_PIA_BABY'];

const runOf = (ids: string[]) =>
  ({
    id: 'run1',
    brief: { style: 'webtoon style' },
    storyPack: { locations: [{ location_id: 'L_CAFE', facts: 'Small corner cafe.' }] },
    script: { scenes: [{ location_ref: 'L_CAFE', beats: [{ actor_refs: ids }] }] },
  }) as unknown as Rc3Run;

interface Version {
  id: string;
  description: string;
  drawn: boolean;
}

/** Where a version's description lives: its own sheet doc (the card's text), or only the glossary. */
type Source = 'prop' | 'glossary';

const propOf = (v: Version, source: Source) =>
  ({
    id: `doc_${v.id}`,
    name: v.id,
    category: 'character',
    description: source === 'prop' ? v.description : '',
    designSheetImageRef: v.drawn ? `https://cdn/${v.id}.webp` : '',
  }) as unknown as PropDocument;

const glossaryOf = (entities: Array<{ name: string; versions: Version[] }>, source: Source): IdConverterEntity[] =>
  entities.map(({ name, versions }) => ({
    name,
    type: 'CHARACTER',
    variants: versions.map((v) => ({ id: v.id, description: source === 'glossary' ? v.description : '', tags: [] })),
  })) as unknown as IdConverterEntity[];

/**
 * Mounts the real hook with the Step 3 switch on. `glossary` lists the entities and their versions in glossary
 * order; `props` is the order the sheet docs arrive in (doc order must not matter either).
 */
async function mountWith(args: {
  glossary: Array<{ name: string; versions: Version[] }>;
  source: Source;
  props?: Version[];
  groups?: number;
}) {
  const versions = args.glossary.flatMap((e) => e.versions);
  m.getProps.mockResolvedValue((args.props ?? versions).map((v) => propOf(v, args.source)));
  m.getIdConverter.mockResolvedValue({ glossary: glossaryOf(args.glossary, args.source) });
  // One run object per mount, as the page keeps it (a new one per render would reload the rows on every render).
  const run = runOf(versions.map((v) => v.id));
  const hook = renderHook(() => useRc3Sheets('proj1', run));
  await waitFor(() => expect(hook.result.current.sameEntity?.length).toBe(args.groups ?? 1));
  // The rows are what the memo reads: each version is a real row with the intended sheet and description, so the
  // order assertions below are not vacuous.
  for (const v of versions) {
    const row = hook.result.current.rows.find((r) => r.kind === 'character' && r.id === v.id);
    expect(row, v.id).toBeDefined();
    expect(Boolean(row!.imageRef), `${v.id} drawn`).toBe(v.drawn);
    expect(row!.description, `${v.id} description`).toBe(v.description);
  }
  return hook;
}

const pia = (versions: Version[]) => [{ name: 'Pia', versions }];
/** The versions in IDS order with the descriptions shifted by `shift` through KINDS. */
const rotated = (lang: 'en' | 'ko', shift: number, drawn: (i: number) => boolean = () => true): Version[] =>
  IDS.map((id, i) => ({ id, description: DESCRIPTIONS[lang][KINDS[(i + shift) % KINDS.length]], drawn: drawn(i) }));

beforeEach(() => {
  vi.clearAllMocks();
  rc3Config.value = { step3Foundation: true };
  vi.stubGlobal('fetch', vi.fn());
  m.getBackgrounds.mockResolvedValue([]);
  m.subscribe.mockImplementation(() => () => {});
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('CP2.4: the descriptions are the kinds of look they claim (precondition for the order tests)', () => {
  it.each((['en', 'ko'] as const).flatMap((lang) => KINDS.map((kind) => [lang, kind] as const)))(
    '%s %s',
    (lang, kind) => {
      // If the look lists change (CP2.1), this names the description to replace, instead of the order tests
      // silently losing the kind they were meant to cover.
      expect(lookOf(DESCRIPTIONS[lang][kind]).categories).toEqual(CATEGORY[kind]);
    }
  );
});

describe('CP2.4: the real hook keeps glossary order for drawn versions, whatever their look', () => {
  const cases = (['en', 'ko'] as const).flatMap((lang) =>
    (['prop', 'glossary'] as const).flatMap((source) =>
      KINDS.map((_, shift) => [`${lang}, description on the ${source}, shift ${shift}`, lang, source, shift] as const)
    )
  );

  it.each(cases)('%s', async (_name, lang, source, shift) => {
    const versions = rotated(lang, shift);
    for (const order of [versions, [...versions].reverse()]) {
      const hook = await mountWith({ glossary: pia(order), source });
      expect(hook.result.current.sameEntity).toEqual([{ entityName: 'Pia', memberIds: order.map((v) => v.id) }]);
      hook.unmount();
    }
  });

  it('every kind of look sits at every position across the rotations, so any order by look is visible', () => {
    for (const kind of KINDS) {
      const positions = KINDS.map((_, shift) => rotated('en', shift).findIndex((v) => v.description === DESCRIPTIONS.en[kind]));
      expect([...positions].sort((a, b) => a - b), kind).toEqual(IDS.map((_, i) => i));
    }
  });

  it('the order the sheet docs arrive in does not matter: glossary order wins', async () => {
    const versions = rotated('en', 2);
    const hook = await mountWith({ glossary: pia(versions), source: 'prop', props: [...versions].reverse() });
    expect(hook.result.current.sameEntity![0].memberIds).toEqual(IDS);
  });
});

describe('CP2.4: drawn and undrawn versions are not separated (a drawn sheet is not a ranking)', () => {
  // Which versions have a sheet, by position in IDS. All-drawn and none-drawn are controls: no sort could show there.
  const masks: Array<[string, (i: number) => boolean]> = [
    ['alternate, first drawn', (i) => i % 2 === 0],
    ['alternate, first undrawn', (i) => i % 2 === 1],
    ['only the last drawn', (i) => i === IDS.length - 1],
    ['only the first undrawn', (i) => i !== 0],
    ['undrawn in the middle', (i) => i === 0 || i === IDS.length - 1],
    ['all drawn', () => true],
    ['none drawn', () => false],
  ];

  it.each(masks)('%s: glossary order, and reversed', async (_name, drawn) => {
    for (const lang of ['en', 'ko'] as const) {
      const versions = rotated(lang, 1, drawn);
      for (const order of [versions, [...versions].reverse()]) {
        const hook = await mountWith({ glossary: pia(order), source: 'prop' });
        expect(hook.result.current.sameEntity![0].memberIds, lang).toEqual(order.map((v) => v.id));
        hook.unmount();
      }
    }
  });
});

describe('CP2.4: two people keep the glossary order of the entities too', () => {
  it('reversing the entities reverses the groups; neither the looks nor the sheets reorder them', async () => {
    // Pia has no sheets and no look; Joon is fully drawn with face and build looks. A ranking by either would move
    // Joon's group first.
    const piaVersions: Version[] = [
      { id: 'C_PIA', description: '', drawn: false },
      { id: 'C_PIA_CHILD', description: 'shy and quiet', drawn: false },
    ];
    const joonVersions: Version[] = [
      { id: 'C_JOON_OLD', description: 'a slender build', drawn: true },
      { id: 'C_JOON', description: 'dimples', drawn: true },
    ];
    const entities = [
      { name: 'Pia', versions: piaVersions },
      { name: 'Joon', versions: joonVersions },
    ];
    for (const order of [entities, [...entities].reverse()]) {
      const hook = await mountWith({ glossary: order, source: 'prop', groups: 2 });
      expect(hook.result.current.sameEntity).toEqual(
        order.map((e) => ({ entityName: e.name, memberIds: e.versions.map((v) => v.id) }))
      );
      hook.unmount();
    }
  });
});

describe('CP2.4: reading the groups changes nothing', () => {
  it('no write, draw, upload or request happens while the groups are built', async () => {
    const hook = await mountWith({ glossary: pia(rotated('en', 0)), source: 'prop' });
    expect(m.untouched).not.toHaveBeenCalled();
    expect(fetch).not.toHaveBeenCalled();
    hook.unmount();
  });
});
