import { describe, expect, it } from 'vitest';
import type { BackgroundDocument, IdConverterEntity, PropDocument, Rc3SheetDraw } from '../../services/firestore/types';
import fs from 'fs';
import path from 'path';
import { buildRc3SheetRows, markCharactersOutsideScript, connectedPlacesOf, glossaryFactsOf, glossaryGaps, copyOutdated, homePlaceOf, keywordsToShow, KEYWORDS_SHOWN, promptDescription, scriptRefs, type Rc3SheetRow } from './sheets';

const script = {
  scenes: [
    {
      scene_id: 'S1',
      location_ref: 'L_CAFE',
      beats: [
        { beat_id: 'B1', actor_refs: ['C_MINA', 'C_JUN'] },
        { beat_id: 'B2', actor_refs: ['C_MINA'] },
      ],
    },
    { scene_id: 'S2', location_ref: 'L_ROOF', beats: [{ beat_id: 'B3', actor_refs: ['C_SORA', 'C_JUN'] }] },
    { scene_id: 'S3', location_ref: 'L_CAFE', beats: [{ beat_id: 'B4', actor_refs: [] }] },
  ],
};

const storyPack = {
  entities: [
    { entity_id: 'C_SORA', display_name: 'Sora', facts: 'A quiet senior.' },
    { entity_id: 'C_MINA', display_name: 'Mina (pack)', facts: 'pack facts' },
  ],
  locations: [{ location_id: 'L_ROOF', facts: 'Windy school roof.' }],
};

const glossary = [
  { name: 'Mina', type: 'CHARACTER', variants: [{ id: 'C_MINA', description: 'Mina, 17, short hair.', tags: [] }] },
  { name: 'Cafe', type: 'LOCATION', variants: [{ id: 'L_CAFE', description: 'Small corner cafe.', tags: [] }] },
] as unknown as IdConverterEntity[];

const prop = (over: Partial<PropDocument>) => ({ category: 'character', designSheetImageRef: '', ...over }) as PropDocument;
const bg = (over: Partial<BackgroundDocument>) => ({ name: 'bg', description: '', angles: [], ...over }) as BackgroundDocument;

describe('an item named as a beat actor (IA F-1, F-2)', () => {
  const actorScript = {
    scenes: [{ location_ref: 'L_CAFE', beats: [{ actor_refs: ['C_MINA', 'I_PHONE'], source_refs: ['P1'] }] }],
  };
  const actorGlossary = [
    { name: 'Mina', type: 'CHARACTER', variants: [{ id: 'C_MINA', description: 'Mina.', tags: [] }] },
    { name: 'Mina phone', type: 'ITEM', variants: [{ id: 'I_PHONE', description: 'A phone.', tags: [] }] },
  ] as unknown as IdConverterEntity[];

  it('scriptRefs lists an actor the paragraphs carry as an item under items, after the paragraph items', () => {
    expect(scriptRefs(actorScript, { P1: ['I_KEY', 'I_PHONE'] })).toEqual({
      characters: ['C_MINA'],
      locations: ['L_CAFE'],
      items: ['I_KEY', 'I_PHONE'],
    });
    expect(scriptRefs(actorScript, { P1: ['I_KEY'], P9: ['I_PHONE'] }).items).toEqual(['I_KEY', 'I_PHONE']);
    // No item signal: an `I_` ref is still an item, never a character (#1039 D5).
    expect(scriptRefs(actorScript).characters).toEqual(['C_MINA']);
  });

  it('the Character step gives a glossary ITEM actor an item row and no character row', () => {
    const rows = buildRc3SheetRows({ script: actorScript, storyPack: null, glossary: actorGlossary, props: [], backgrounds: [] });
    expect(rows.filter((r) => r.kind === 'character').map((r) => r.id)).toEqual(['C_MINA']);
    expect(rows.filter((r) => r.kind === 'item').map((r) => r.id)).toEqual(['I_PHONE']);
  });

  it('glossary gaps never call an item actor a character', () => {
    const noPhone = [actorGlossary[0]] as IdConverterEntity[];
    const actors = (gaps: ReturnType<typeof glossaryGaps>) => gaps.filter((g) => g.kind !== 'background');
    // Not in the glossary at all: still a gap, as an item, when the paragraphs carry it.
    expect(actors(glossaryGaps({ script: actorScript, storyPack: null, glossary: noPhone, sourceItemRefs: { P1: ['I_PHONE'] } }))).toEqual([
      { kind: 'item', id: 'I_PHONE', name: 'I_PHONE', facts: '' },
    ]);
    expect(actors(glossaryGaps({ script: actorScript, storyPack: null, glossary: actorGlossary }))).toEqual([]);
  });
});

describe('scriptRefs', () => {
  it('lists actors and places once, in first-seen order', () => {
    expect(scriptRefs(script)).toEqual({
      characters: ['C_MINA', 'C_JUN', 'C_SORA'],
      locations: ['L_CAFE', 'L_ROOF'],
      items: [],
    });
  });

  it('lists items the beats reach through their source paragraphs, once, in beat order', () => {
    const withRefs = {
      scenes: [
        {
          location_ref: 'L_CAFE',
          beats: [
            { beat_id: 'B1', actor_refs: [], source_refs: ['P2', 'P1'] },
            { beat_id: 'B2', actor_refs: [], source_refs: ['P1', 'P9'] },
          ],
        },
      ],
    };
    const refs = { P1: ['I_SWORD'], P2: ['I_ORB', 'I_SWORD'], P7: ['I_CROWN'] };
    expect(scriptRefs(withRefs, refs).items).toEqual(['I_ORB', 'I_SWORD']);
  });

  it('sends an I_ actor ref to items, not characters (#1039)', () => {
    const withItem = {
      scenes: [
        {
          location_ref: 'L_CAFE',
          beats: [
            { beat_id: 'B1', actor_refs: ['C_MINA', 'I_PAPER_NOTE'], source_refs: ['P1'] },
            { beat_id: 'B2', actor_refs: ['I_PAPER_NOTE'], source_refs: [] },
          ],
        },
      ],
    };
    expect(scriptRefs(withItem, { P1: ['I_ORB'] })).toEqual({
      characters: ['C_MINA'],
      locations: ['L_CAFE'],
      items: ['I_ORB', 'I_PAPER_NOTE'],
    });
  });

  it('gives no items without sourceItemRefs', () => {
    expect(scriptRefs({ scenes: [{ beats: [{ source_refs: ['P1'] }] }] }).items).toEqual([]);
  });

  it('tolerates a missing or malformed script', () => {
    expect(scriptRefs(null)).toEqual({ characters: [], locations: [], items: [] });
    expect(scriptRefs({ scenes: [{ beats: 'x' }, null] } as never)).toEqual({
      characters: [],
      locations: [],
      items: [],
    });
  });
});

describe('buildRc3SheetRows', () => {
  it('takes labels and descriptions from the glossary, then the story pack, then the ID', () => {
    const rows = buildRc3SheetRows({ script, storyPack, glossary, props: [], backgrounds: [] });
    expect(rows.map((r) => [r.kind, r.id, r.label, r.description])).toEqual([
      ['character', 'C_MINA', 'Mina', 'Mina, 17, short hair.'],
      ['character', 'C_JUN', 'C_JUN', ''],
      ['character', 'C_SORA', 'Sora', 'A quiet senior.'],
      ['background', 'L_CAFE', 'Cafe', 'Small corner cafe.'],
      ['background', 'L_ROOF', 'L_ROOF', 'Windy school roof.'],
    ]);
    expect(rows.every((r) => r.docId === null && r.imageRef === null)).toBe(true);
  });

  it('gives a row to a story character who never acts, with the ShotSpec (audit P1.2, blocker 7)', () => {
    const listener = {
      ...storyPack,
      entities: [...storyPack.entities, { entity_id: 'C_GUARD', display_name: 'Guard', facts: 'A silent guard.' }],
    };
    const without = buildRc3SheetRows({ script, storyPack: listener, glossary, props: [], backgrounds: [] });
    expect(without.some((r) => r.id === 'C_GUARD')).toBe(false);
    const rows = buildRc3SheetRows({ script, storyPack: listener, glossary, props: [], backgrounds: [], allStoryCharacters: true });
    expect(rows.filter((r) => r.kind === 'character').map((r) => r.id)).toEqual(['C_MINA', 'C_JUN', 'C_SORA', 'C_GUARD']);
  });

  it('marks the characters only the story pack added as outside the script, and changes nothing else (draw all)', () => {
    const listener = { entities: [{ entity_id: 'C_GUARD' }] } as unknown as Parameters<typeof buildRc3SheetRows>[0]['storyPack'];
    const rows = buildRc3SheetRows({ script, storyPack: listener, glossary, props: [], backgrounds: [], allStoryCharacters: true });
    const marked = markCharactersOutsideScript(rows, { script, glossary });
    expect(marked.filter((r) => r.inScript === false).map((r) => r.id)).toEqual(['C_GUARD']);
    expect(rows.some((r) => 'inScript' in r)).toBe(false);
  });

  it('reuses existing entries by name / matchedLocationId, preferring a drawn one', () => {
    const rows = buildRc3SheetRows({
      script,
      storyPack,
      glossary,
      props: [
        prop({ id: 'p2', name: 'C_MINA', designSheetImageRef: 'https://cdn/mina.png' }),
        prop({ id: 'p1', name: 'C_MINA' }),
        prop({ id: 'p3', name: 'C_JUN', category: 'object' }),
        prop({ id: 'p4', name: 'C_SORA' }),
      ],
      backgrounds: [
        bg({ id: 'b1', matchedLocationId: 'L_CAFE' }),
        bg({ id: 'b2', matchedLocationId: 'L_CAFE', angles: [{ angle: 'medium', imageRef: 'https://cdn/cafe.png', prompt: '' }] }),
        bg({ id: 'b3', name: 'L_ROOF', matchedLocationId: null }),
      ],
    });
    const byId = Object.fromEntries(rows.map((r) => [r.id, [r.docId, r.imageRef]]));
    expect(byId).toEqual({
      C_MINA: ['p2', 'https://cdn/mina.png'],
      C_JUN: [null, null], // an object prop never counts as a character sheet
      C_SORA: ['p4', null],
      L_CAFE: ['b2', 'https://cdn/cafe.png'],
      L_ROOF: [null, null], // never matched by name
    });
  });
});

describe('buildRc3SheetRows items', () => {
  const itemScript = { scenes: [{ location_ref: 'L_CAFE', beats: [{ actor_refs: [], source_refs: ['P1'] }] }] };
  const itemGlossary = [
    { name: 'Moon Sword', type: 'ITEM', variants: [{ id: 'I_SWORD', description: 'A pale blade.', tags: [] }] },
  ] as unknown as IdConverterEntity[];
  const args = {
    script: itemScript,
    storyPack: null,
    glossary: itemGlossary,
    backgrounds: [],
    sourceItemRefs: { P1: ['I_SWORD'] },
  };

  it('reads when a series sheet was reused onto an entry, and adds nothing to one never reused (#1182)', () => {
    const rows = buildRc3SheetRows({
      script, storyPack, glossary,
      props: [
        prop({ id: 'p1', name: 'C_MINA', designSheetImageRef: 'https://cdn/m.png', seriesSource: { at: '2026-12-21T10:05:00+00:00' } } as never),
        prop({ id: 'p2', name: 'C_JUN', designSheetImageRef: 'https://cdn/j.png' }),
      ],
      backgrounds: [bg({ id: 'b1', matchedLocationId: 'L_CAFE', seriesSource: { at: 'not a date' } } as never)],
    });
    expect(rows.find((r) => r.id === 'C_MINA')!.seriesReusedAt).toBe(Date.parse('2026-12-21T10:05:00Z'));
    expect('seriesReusedAt' in rows.find((r) => r.id === 'C_JUN')!).toBe(false);
    expect('seriesReusedAt' in rows.find((r) => r.id === 'L_CAFE')!).toBe(false);
  });

  it('a sheet linked to a renamed ID stands for it, and unused drawn sheets are offered on missing rows (batch 12)', () => {
    const drawnBg = (id: string, place: string, aliases?: string[]) =>
      bg({ id, matchedLocationId: place, rc3Aliases: aliases, angles: [{ imageRef: `https://cdn/${id}.png` }] as never });
    const before = buildRc3SheetRows({
      script, storyPack, glossary,
      props: [prop({ id: 'p9', name: 'C_OLD_NAME', designSheetImageRef: 'https://cdn/old.png' })],
      backgrounds: [drawnBg('b9', 'L_NEW_DREAMSCAPE'), drawnBg('b1', 'L_CAFE')],
    });
    const roof = before.find((r) => r.id === 'L_ROOF')!;
    expect(roof.docId).toBeNull();
    expect(roof.orphans).toEqual([{ docId: 'b9', key: 'L_NEW_DREAMSCAPE', imageRef: 'https://cdn/b9.png' }]);
    expect(before.find((r) => r.id === 'C_SORA')!.orphans).toEqual([
      { docId: 'p9', key: 'C_OLD_NAME', imageRef: 'https://cdn/old.png' },
    ]);
    expect(before.find((r) => r.id === 'L_CAFE')!.orphans).toBeUndefined();

    const after = buildRc3SheetRows({
      script, storyPack, glossary, props: [],
      backgrounds: [drawnBg('b9', 'L_NEW_DREAMSCAPE', ['L_ROOF']), drawnBg('b1', 'L_CAFE')],
    });
    const linked = after.find((r) => r.id === 'L_ROOF')!;
    expect(linked.imageRef).toBe('https://cdn/b9.png');
    expect(linked.docId).toBe('b9');
    expect(linked.orphans).toBeUndefined();
  });

  it('adds an item row after characters and places, labelled from the glossary', () => {
    const rows = buildRc3SheetRows({ ...args, props: [] });
    expect(rows.map((r) => [r.kind, r.id, r.label, r.description, r.docId])).toEqual([
      ['background', 'L_CAFE', 'L_CAFE', '', null],
      ['item', 'I_SWORD', 'Moon Sword', 'A pale blade.', null],
    ]);
    expect(rows.find((r) => r.kind === 'item')?.reached).toBe(true);
  });

  it('lists reached items first, then the other glossary items in glossary order, marked unreached', () => {
    const glossaryAll = [
      { name: 'Cake', type: 'ITEM', variants: [{ id: 'I_CAKE', description: 'A homemade cake.', tags: [] }] },
      { name: 'Mina', type: 'CHARACTER', variants: [{ id: 'C_MINA', description: 'x', tags: [] }] },
      ...itemGlossary,
      { name: 'Orb', type: 'item', variants: [{ id: 'I_ORB', tags: [] }, { id: 'I_CAKE', tags: [] }] },
    ] as unknown as IdConverterEntity[];
    const rows = buildRc3SheetRows({ ...args, glossary: glossaryAll, props: [] });
    expect(rows.filter((r) => r.kind === 'item').map((r) => [r.id, r.reached])).toEqual([
      ['I_SWORD', true],
      ['I_CAKE', false],
      ['I_ORB', false],
    ]);
    expect(rows.some((r) => r.id === 'C_MINA')).toBe(false); // non-item glossary types are ignored
  });

  it('still gives a reached ID the glossary lacks a row, labelled by its ID', () => {
    const rows = buildRc3SheetRows({ ...args, glossary: [], props: [] });
    const item = rows.filter((r) => r.kind === 'item');
    expect(item.map((r) => [r.id, r.label, r.reached])).toEqual([['I_SWORD', 'I_SWORD', true]]);
  });

  it('reuses an object prop by name, preferring a drawn one; ignores unrelated object props', () => {
    const rows = buildRc3SheetRows({
      ...args,
      props: [
        prop({ id: 'p2', name: 'I_SWORD', category: 'object', designSheetImageRef: 'https://cdn/sword.png' }),
        prop({ id: 'p1', name: 'I_SWORD', category: 'object' }),
        prop({ id: 'p3', name: 'I_OTHER', category: 'object' }),
        prop({ id: 'p4', name: 'I_SWORD', category: 'character' }),
      ],
    });
    const item = rows.filter((r) => r.kind === 'item');
    expect(item).toHaveLength(1);
    expect([item[0].docId, item[0].imageRef]).toEqual(['p2', 'https://cdn/sword.png']);
  });

  it('without sourceItemRefs every glossary item is a row, all unreached', () => {
    const rows = buildRc3SheetRows({ ...args, sourceItemRefs: undefined, props: [] });
    expect(rows.filter((r) => r.kind === 'item').map((r) => [r.id, r.reached])).toEqual([
      ['I_SWORD', false],
    ]);
  });

  it('has no item rows when the glossary has no items and nothing is reached', () => {
    const rows = buildRc3SheetRows({ ...args, glossary: [], sourceItemRefs: undefined, props: [] });
    expect(rows.some((r) => r.kind === 'item')).toBe(false);
  });
});

describe('buildRc3SheetRows doc text (#1000 D1)', () => {
  const run = (props: PropDocument[], backgrounds: BackgroundDocument[] = []) =>
    buildRc3SheetRows({ script, storyPack, glossary, props, backgrounds });
  const mina = (rows: ReturnType<typeof run>) => rows.find((r) => r.id === 'C_MINA')!;

  it('shows the doc description and keeps the differing glossary text as original', () => {
    const row = mina(run([prop({ id: 'p1', name: 'C_MINA', description: 'Mina, 17, dyed red hair.' })]));
    expect(row.description).toBe('Mina, 17, dyed red hair.');
    expect(row.glossaryDescription).toBe('Mina, 17, short hair.');
  });

  it('has no original when the doc text equals the glossary text', () => {
    const row = mina(run([prop({ id: 'p1', name: 'C_MINA', description: 'Mina, 17, short hair.' })]));
    expect(row.glossaryDescription).toBeNull();
  });

  it('falls back to the glossary when the doc has no description', () => {
    const row = mina(run([prop({ id: 'p1', name: 'C_MINA', description: '  ' })]));
    expect([row.description, row.glossaryDescription]).toEqual(['Mina, 17, short hair.', null]);
  });

  it('uses the glossary when there is no doc', () => {
    const row = mina(run([]));
    expect([row.description, row.glossaryDescription, row.prompt, row.referenceImageRefs]).toEqual([
      'Mina, 17, short hair.',
      null,
      null,
      [],
    ]);
  });

  it('reads the background description and the medium angle prompt fields', () => {
    const rows = run([], [
      bg({
        id: 'b1',
        matchedLocationId: 'L_CAFE',
        description: 'Rainy cafe.',
        angles: [
          { angle: 'wide', imageRef: '', prompt: 'wide' },
          { angle: 'medium', imageRef: '', prompt: 'a cafe', promptSourceKo: 'ko', promptBasis: 'Rainy cafe.', sheetDrawnAt: 5 },
        ] as unknown as BackgroundDocument['angles'],
      }),
    ]);
    const cafe = rows.find((r) => r.id === 'L_CAFE')!;
    expect(cafe.description).toBe('Rainy cafe.');
    expect(cafe.glossaryDescription).toBe('Small corner cafe.');
    expect([cafe.prompt, cafe.promptSourceKo, cafe.promptBasis, cafe.sheetDrawnAt, cafe.referenceImageRefs]).toEqual([
      'a cafe',
      'ko',
      'Rainy cafe.',
      5,
      [],
    ]);
  });

  it('reads prop prompt, basis, references and stamp; basis is null when unedited', () => {
    const row = mina(
      run([
        prop({
          id: 'p1',
          name: 'C_MINA',
          designSheetPrompt: 'sheet',
          designSheetPromptBasis: 'old',
          referenceImageRefs: ['https://cdn/r1.webp'],
          sheetDrawnAt: 9,
        }),
      ])
    );
    expect([row.prompt, row.promptBasis, row.referenceImageRefs, row.sheetDrawnAt]).toEqual([
      'sheet',
      'old',
      ['https://cdn/r1.webp'],
      9,
    ]);
    expect(mina(run([prop({ id: 'p1', name: 'C_MINA', designSheetPrompt: 'x' })])).promptBasis).toBeNull();
  });
});

describe('buildRc3SheetRows sheet history (#1020)', () => {
  const run = (props: PropDocument[], backgrounds: BackgroundDocument[] = []) =>
    buildRc3SheetRows({ script, storyPack, glossary, props, backgrounds });
  const draw = (imageRef: string, drawnAt: number | null): Rc3SheetDraw => ({
    imageRef,
    prompt: 'p',
    promptSourceKo: null,
    promptBasis: null,
    drawnAt,
    references: [],
    description: 'd',
  });

  it('gives null / [] for docs written before history was kept, and for rows with no doc', () => {
    const rows = run(
      [prop({ id: 'p1', name: 'C_MINA', designSheetImageRef: 'https://cdn/mina.png' })],
      [bg({ id: 'b1', matchedLocationId: 'L_CAFE', angles: [{ angle: 'medium', imageRef: 'https://cdn/cafe.png', prompt: '' }] })]
    );
    expect(rows.map((r) => [r.id, r.currentDraw, r.history])).toEqual([
      ['C_MINA', null, []],
      ['C_JUN', null, []],
      ['C_SORA', null, []],
      ['L_CAFE', null, []],
      ['L_ROOF', null, []],
    ]);
  });

  it('passes the record through when it matches the image, and lists history newest first', () => {
    const current = draw('https://cdn/mina2.png', 20);
    const rows = run([
      prop({
        id: 'p1',
        name: 'C_MINA',
        designSheetImageRef: 'https://cdn/mina2.png',
        sheetDraw: current,
        sheetHistory: [draw('https://cdn/mina0.png', null), draw('https://cdn/mina1.png', 10)],
      }),
    ]);
    const mina = rows.find((r) => r.id === 'C_MINA')!;
    expect(mina.currentDraw).toEqual(current);
    expect(mina.history.map((e) => e.imageRef)).toEqual(['https://cdn/mina1.png', 'https://cdn/mina0.png']);
  });

  it('drops a record that no longer matches the image (an A redraw replaced it), keeping the history', () => {
    const rows = run([
      prop({
        id: 'p1',
        name: 'C_MINA',
        designSheetImageRef: 'https://cdn/from-a.png',
        sheetDraw: draw('https://cdn/mina2.png', 20),
        sheetHistory: [draw('https://cdn/mina1.png', 10)],
      }),
    ]);
    const mina = rows.find((r) => r.id === 'C_MINA')!;
    expect(mina.currentDraw).toBeNull();
    expect(mina.history).toHaveLength(1);
  });

  it('matches a background record against the medium angle, not the first angle', () => {
    const record = draw('https://cdn/medium.png', 5);
    const angles = [
      { angle: 'wide', imageRef: 'https://cdn/wide.png', prompt: '' },
      { angle: 'medium', imageRef: 'https://cdn/medium.png', prompt: '' },
    ];
    const cafe = (sheetDraw: Rc3SheetDraw) =>
      run([], [bg({ id: 'b1', matchedLocationId: 'L_CAFE', angles, sheetDraw, sheetHistory: [draw('https://cdn/old.png', 1)] })]).find(
        (r) => r.id === 'L_CAFE'
      )!;
    expect(cafe(record).currentDraw).toEqual(record);
    expect(cafe(record).history.map((e) => e.imageRef)).toEqual(['https://cdn/old.png']);
    expect(cafe(draw('https://cdn/wide.png', 5)).currentDraw).toBeNull();
  });
});

describe('glossaryGaps (#1013)', () => {
  const doctorScript = {
    scenes: [
      {
        location_ref: 'L_DOCTOR_OFFICE_01',
        beats: [{ beat_id: 'B1', actor_refs: ['C_MINA', 'E_DOCTOR_01'], source_refs: ['P1'] }],
      },
    ],
  };
  const pack = {
    entities: [
      { entity_id: 'E_DOCTOR_01', display_name: '의사', facts: 'A town doctor.' },
      { entity_id: 'E_SANGWOO_01', display_name: 'Sangwoo', facts: 'lore only' },
    ],
    locations: [
      { location_id: 'L_DOCTOR_OFFICE_01', facts: 'Cramped clinic. Smells of antiseptic.' },
      { location_id: 'L_LORE_01', facts: 'lore place' },
    ],
  };
  const gloss = [
    { name: 'Mina', type: 'CHARACTER', variants: [{ id: 'C_MINA', description: 'Mina.', tags: [] }] },
  ] as unknown as IdConverterEntity[];

  it('lists script IDs missing from the glossary, characters then places, never pack-only IDs', () => {
    expect(glossaryGaps({ script: doctorScript, storyPack: pack, glossary: gloss })).toEqual([
      { kind: 'character', id: 'E_DOCTOR_01', name: '의사', facts: 'A town doctor.' },
      {
        kind: 'background',
        id: 'L_DOCTOR_OFFICE_01',
        name: 'Cramped clinic.',
        facts: 'Cramped clinic. Smells of antiseptic.',
      },
    ]);
  });

  it('returns [] when every off-glossary ID is lore-only', () => {
    const lore = { scenes: [{ location_ref: 'L_CAFE', beats: [{ actor_refs: ['C_MINA'] }] }] };
    const g = [
      ...gloss,
      { name: 'Cafe', type: 'LOCATION', variants: [{ id: 'L_CAFE', description: '', tags: [] }] },
    ] as unknown as IdConverterEntity[];
    expect(glossaryGaps({ script: lore, storyPack: pack, glossary: g })).toEqual([]);
  });

  it('names a character without display_name, and a place without facts, by ID', () => {
    const s = { scenes: [{ location_ref: 'L_X', beats: [{ actor_refs: ['C_X'] }] }] };
    expect(glossaryGaps({ script: s, storyPack: {}, glossary: gloss })).toEqual([
      { kind: 'character', id: 'C_X', name: 'C_X', facts: '' },
      { kind: 'background', id: 'L_X', name: 'L_X', facts: '' },
    ]);
  });

  it('cuts a place name at 。 and keeps the whole text when nothing ends a sentence', () => {
    const s = { scenes: [{ location_ref: 'L_A', beats: [] }, { location_ref: 'L_B', beats: [] }] };
    const p = {
      locations: [
        { location_id: 'L_A', facts: '낡은 진료소。약 냄새가 난다' },
        { location_id: 'L_B', facts: '지붕 위' },
      ],
    };
    expect(glossaryGaps({ script: s, storyPack: p, glossary: gloss }).map((g) => g.name)).toEqual([
      '낡은 진료소。',
      '지붕 위',
    ]);
  });

  it('returns [] for a missing or empty glossary', () => {
    expect(glossaryGaps({ script: doctorScript, storyPack: pack, glossary: null })).toEqual([]);
    expect(glossaryGaps({ script: doctorScript, storyPack: pack, glossary: [] })).toEqual([]);
  });

  it('lists a reached item the (changed) glossary no longer has', () => {
    const s = { scenes: [{ location_ref: 'L_CAFE', beats: [{ actor_refs: [], source_refs: ['P1'] }] }] };
    const gaps = glossaryGaps({
      script: s,
      storyPack: {},
      glossary: [
        ...gloss,
        { name: 'Cafe', type: 'LOCATION', variants: [{ id: 'L_CAFE', description: '', tags: [] }] },
      ] as unknown as IdConverterEntity[],
      sourceItemRefs: { P1: ['I_ORB'] },
    });
    expect(gaps).toEqual([{ kind: 'item', id: 'I_ORB', name: 'I_ORB', facts: '' }]);
  });

  it('agrees with inGlossary on buildRc3SheetRows rows', () => {
    const args = { script: doctorScript, storyPack: pack, glossary: gloss };
    const flagged = buildRc3SheetRows({ ...args, props: [], backgrounds: [] })
      .filter((r) => r.inGlossary === false)
      .map((r) => r.id);
    expect(flagged).toEqual(glossaryGaps(args).map((g) => g.id));
  });

  it('flags an L_NEW_ place (#1016) as a gap and a not-in-glossary row, named from its facts', () => {
    const s = {
      scenes: [
        { location_ref: 'L_HOME', beats: [] },
        { location_ref: 'L_NEW_ALLEY_NEAR_HOME', beats: [] },
      ],
    };
    const p = {
      locations: [
        { location_id: 'L_HOME', facts: 'The newlywed home.' },
        { location_id: 'L_NEW_ALLEY_NEAR_HOME', facts: '집 앞 골목. 가로등이 고장 나 어둡다.' },
      ],
    };
    const g = [
      ...gloss,
      { name: 'Home', type: 'LOCATION', variants: [{ id: 'L_HOME', description: 'Home.', tags: [] }] },
    ] as unknown as IdConverterEntity[];
    const args = { script: s, storyPack: p, glossary: g };

    expect(glossaryGaps(args)).toEqual([
      {
        kind: 'background',
        id: 'L_NEW_ALLEY_NEAR_HOME',
        name: '집 앞 골목.',
        facts: '집 앞 골목. 가로등이 고장 나 어둡다.',
      },
    ]);
    const rows = buildRc3SheetRows({ ...args, props: [], backgrounds: [] });
    expect(rows.map((r) => [r.id, r.inGlossary])).toEqual([
      ['L_HOME', true],
      ['L_NEW_ALLEY_NEAR_HOME', false],
    ]);
  });

  it('flags no row when the glossary is empty', () => {
    const rows = buildRc3SheetRows({
      script: doctorScript,
      storyPack: pack,
      glossary: [],
      props: [],
      backgrounds: [],
    });
    expect(rows.every((r) => r.inGlossary)).toBe(true);
  });
});

// ---------------------------------------------------------------------------------------------------------------------
// Step 3 M1-8 (S3-103 part a): the glossary facts a card shows, and the keywords it shows.

const STORED = path.join(process.cwd(), 'mithril-backend/tests/fixtures/rc3_source_checks');
const storedRun = (file: string) => JSON.parse(fs.readFileSync(path.join(STORED, file), 'utf8'));

describe('M1-8 glossaryFactsOf', () => {
  const glossary = [
    {
      name: 'Mina', type: 'CHARACTER', role: 'main',
      variants: [
        { id: 'C_MINA_PRESENT', description: '', tags: ['umbrella'], ageCategory: 'young_adult' },
        { id: 'C_MINA_CHILD', description: '', tags: [], ageCategory: 'pre_teen' },
      ],
    },
    { name: 'Jun', type: 'CHARACTER', role: 'boss', variants: [{ id: 'C_JUN', description: '', tags: [], ageCategory: 'ancient' }] },
    { name: 'Ghost', type: 'CHARACTER', variants: [{ id: 'C_GHOST', description: '', tags: [] }] },
    { name: 'Phone', type: 'ITEM', role: 'extra', variants: [{ id: 'I_PHONE', description: '', tags: ['black'], ageCategory: 'elderly' }] },
    { name: 'Cafe', type: 'LOCATION', variants: [{ id: 'L_CAFE', description: '', tags: [] }] },
    // A second record listing an ID: the first record wins, as for the card's name.
    { name: 'Other Mina', type: 'CHARACTER', role: 'extra', variants: [{ id: 'C_MINA_CHILD', description: '', tags: ['x'], ageCategory: 'elderly' }] },
  ] as unknown as IdConverterEntity[];

  it('gives role and age only for a character card of a CHARACTER record', () => {
    expect(glossaryFactsOf(glossary, 'character', 'C_MINA_PRESENT')).toEqual({ role: 'main', ageCategory: 'young_adult', tags: ['umbrella'], name: 'Mina' });
    expect(glossaryFactsOf(glossary, 'item', 'I_PHONE')).toEqual({ role: null, ageCategory: null, tags: ['black'], name: 'Phone' });
    // An item card of a CHARACTER record (an actor the glossary types as a person): no role, no age.
    expect(glossaryFactsOf(glossary, 'item', 'C_MINA_PRESENT')).toEqual({ role: null, ageCategory: null, tags: ['umbrella'], name: 'Mina' });
  });

  it('drops values that are not one of the known ones, and is null when nothing is left', () => {
    expect(glossaryFactsOf(glossary, 'character', 'C_JUN')).toBeNull();
    expect(glossaryFactsOf(glossary, 'character', 'C_GHOST')).toBeNull();
    expect(glossaryFactsOf(glossary, 'background', 'L_CAFE')).toBeNull();
  });

  it('takes the first record that lists the ID, the one whose name the card shows', () => {
    expect(glossaryFactsOf(glossary, 'character', 'C_MINA_CHILD')).toEqual({ role: 'main', ageCategory: 'pre_teen', tags: [], name: 'Mina' });
  });

  it('is null with no glossary, an empty one, or an ID it does not list', () => {
    expect(glossaryFactsOf(null, 'character', 'C_MINA_PRESENT')).toBeNull();
    expect(glossaryFactsOf([], 'character', 'C_MINA_PRESENT')).toBeNull();
    expect(glossaryFactsOf(glossary, 'character', 'C_NOBODY')).toBeNull();
  });

  it('on the three stored glossaries: the expected role and age per card, from the record whose name the card shows', () => {
    const expected: Record<string, Record<string, [string | null, string | null] | null>> = {
      'sabangsin_paid_check.json': {
        C_NARIN_CHILD: ['main', 'pre_teen'], C_NARIN_PRESENT: ['main', 'young_adult'], C_EUNHO_CHILD: ['main', 'pre_teen'],
        C_EUNHO_PRESENT: ['main', 'young_adult'], C_BOYS_BROTHER_CHILD: ['extra', 'pre_teen'],
        L_NARIN_STUDIO_APARTMENT: null, L_DREAM_OUTDOORS: null, I_NARIN_CELLPHONE: null,
      },
      'sabangsin_runtime_444b36b9.json': {
        C_NARIN_PRETEEN: ['main', 'pre_teen'], C_NARIN_PRESENT: ['main', 'young_adult'], C_BAEK_EUNHO_PRETEEN: ['main', 'pre_teen'],
        C_BAEK_EUNHO_PRESENT: ['main', 'young_adult'], I_NARIN_CELLPHONE: null,
      },
      'rain_station_trailer_paid_check.json': {
        C_SEOYOON_PRESENT: ['main', null], C_MINJAE_PRESENT: ['main', 'teenager'],
        C_MINJAE_FATHER_PRESENT: ['supporting', 'young_adult'], I_PAPER_NOTE: null,
      },
    };
    for (const [file, cards] of Object.entries(expected)) {
      const run = storedRun(file);
      const rows = buildRc3SheetRows({
        script: run.script, storyPack: run.storyPack, glossary: run.glossary, props: [], backgrounds: [], allStoryCharacters: true,
      });
      for (const [id, want] of Object.entries(cards)) {
        const row = rows.find((r) => r.id === id);
        expect(row, `${file} ${id}`).toBeTruthy();
        const facts = glossaryFactsOf(run.glossary, row!.kind, id);
        expect(facts ? [facts.role, facts.ageCategory] : null, `${file} ${id}`).toEqual(want);
        if (facts) expect(facts.name, `${file} ${id}`).toBe(row!.label);
        // No stored glossary has keywords.
        expect(facts?.tags ?? [], `${file} ${id}`).toEqual([]);
      }
    }
  });
});

describe('M1-8 keywordsToShow (OQ-4, K-3)', () => {
  it('trims, drops empty values, and keeps the order', () => {
    expect(keywordsToShow(['  umbrella ', '', '   ', 'student'], [])).toEqual({ shown: ['umbrella', 'student'], more: 0 });
  });

  it('keeps 20 characters and leaves 21 out, never cut short; Korean counts one per syllable', () => {
    const twenty = 'a'.repeat(20);
    expect(keywordsToShow([twenty, 'b'.repeat(21)], [])).toEqual({ shown: [twenty], more: 0 });
    const hangul20 = '가'.repeat(20);
    expect(keywordsToShow([hangul20, '나'.repeat(21)], [])).toEqual({ shown: [hangul20], more: 0 });
    expect(keywordsToShow(['  ' + twenty + '  '], []).shown).toEqual([twenty]);
  });

  it('drops ID-like values', () => {
    expect(keywordsToShow(['C_NARIN', 'I_PHONE_2', 'L_CAFE', 'NARIN', 'c_narin', 'umbrella'], [])).toEqual({
      shown: ['NARIN', 'c_narin', 'umbrella'],
      more: 0,
    });
  });

  it('drops the name and the version word, ignoring spaces, in either language', () => {
    const exclude = ['나린', '나린 (어린 시절)', '어린 시절', 'child'];
    expect(keywordsToShow(['나 린', '나린', '어린시절', '어린 시절', 'child', ' c hild', '우산'], exclude)).toEqual({ shown: ['우산'], more: 0 });
  });

  it('drops repeats after trimming', () => {
    expect(keywordsToShow(['umbrella', ' umbrella', 'umbrella '], [])).toEqual({ shown: ['umbrella'], more: 0 });
  });

  it('shows 6 and counts the rest; dropped values are not counted', () => {
    const seven = ['a1', 'a2', 'a3', 'a4', 'a5', 'a6', 'a7'];
    expect(KEYWORDS_SHOWN).toBe(6);
    expect(keywordsToShow(seven, [])).toEqual({ shown: seven.slice(0, 6), more: 1 });
    expect(keywordsToShow([...seven, 'C_X', 'x'.repeat(21), '', 'a1'], [])).toEqual({ shown: seven.slice(0, 6), more: 1 });
    expect(keywordsToShow(['a1', 'a2'], [])).toEqual({ shown: ['a1', 'a2'], more: 0 });
  });

  it('applies the steps in order: a long ID-like value is left out as long, a repeat of a dropped value stays dropped', () => {
    expect(keywordsToShow(['C_' + 'X'.repeat(30), 'C_X', 'C_X'], [])).toEqual({ shown: [], more: 0 });
    expect(keywordsToShow(['Mina', ' Mina '], ['Mina'])).toEqual({ shown: [], more: 0 });
  });

  it('ignores values that are not text', () => {
    expect(keywordsToShow([1, null, { a: 1 }, 'ok'] as unknown[], [])).toEqual({ shown: ['ok'], more: 0 });
  });
});

describe('promptDescription (#1097 D2)', () => {
  const row = (extra: object) => ({ description: '붉은 머리', descriptionEn: null, descriptionEnBasis: null, ...extra });
  it('uses the copy while it was made from exactly this description', () => {
    expect(promptDescription(row({ descriptionEn: 'Red hair', descriptionEnBasis: '붉은 머리' }))).toBe('Red hair');
  });
  it('ignores spaces at the ends: a description saved with a newline still matches its trimmed reload', () => {
    expect(promptDescription(row({ description: '붉은 머리\n', descriptionEn: 'Red hair', descriptionEnBasis: '붉은 머리' }))).toBe('Red hair');
    expect(promptDescription(row({ descriptionEn: 'Red hair', descriptionEnBasis: '붉은 머리 ' }))).toBe('Red hair');
  });
  it('falls back to the description when the copy is outdated, missing or empty', () => {
    expect(promptDescription(row({ descriptionEn: 'Red hair', descriptionEnBasis: '푸른 머리' }))).toBe('붉은 머리');
    expect(promptDescription(row({}))).toBe('붉은 머리');
    expect(promptDescription(row({ descriptionEn: '', descriptionEnBasis: '붉은 머리' }))).toBe('붉은 머리');
    expect(promptDescription(row({ descriptionEn: 'Red hair', descriptionEnBasis: '' }))).toBe('붉은 머리');
  });
  it('rows read the copy from the doc, and only when both fields are there', () => {
    const rows = (props: object[]) =>
      buildRc3SheetRows({
        script: { scenes: [{ location_ref: 'L_X', beats: [{ actor_refs: ['C_A'] }] }] } as never,
        storyPack: {} as never, glossary: [], props: props as never, backgrounds: [], 
      });
    const withCopy = rows([{ id: 'p', name: 'C_A', category: 'character', description: 'd', descriptionEn: 'e', descriptionEnBasis: 'd' }]);
    expect(withCopy[0]).toMatchObject({ descriptionEn: 'e', descriptionEnBasis: 'd' });
    const half = rows([{ id: 'p', name: 'C_A', category: 'character', description: 'd', descriptionEn: 'e' }]);
    expect(half[0]).not.toHaveProperty('descriptionEn');
  });
});

describe('promptDescription and copyOutdated (#1121 D7, D13)', () => {
  const bg = (extra: object = {}) => ({
    kind: 'background' as const,
    description: '카페',
    descriptionEn: 'An empty cafe',
    descriptionEnBasis: '카페',
    ...extra,
  });

  it('promptDescription with no options is as before, whatever the mode', () => {
    expect(promptDescription(bg({ descriptionEnMode: 'set:v1' }))).toBe('An empty cafe');
    expect(promptDescription(bg({ descriptionEnMode: 'literal' }))).toBe('An empty cafe');
    expect(promptDescription(bg())).toBe('An empty cafe');
  });
  it('promptDescription skips a set copy only for a background with the switch off', () => {
    expect(promptDescription(bg({ descriptionEnMode: 'set:v1' }), { setText: false })).toBe('카페');
    expect(promptDescription(bg({ descriptionEnMode: 'set:v1' }), { setText: true })).toBe('An empty cafe');
    expect(promptDescription(bg({ descriptionEnMode: 'literal' }), { setText: false })).toBe('An empty cafe');
    expect(promptDescription(bg({ kind: 'item', descriptionEnMode: 'set:v1' }), { setText: false })).toBe('An empty cafe');
  });

  it('copyOutdated: a missing, empty or other-basis copy is outdated for every kind', () => {
    for (const kind of ['background', 'character', 'item'] as const) {
      for (const setText of [true, false]) {
        expect(copyOutdated(bg({ kind, descriptionEn: null }), { setText })).toBe(true);
        expect(copyOutdated(bg({ kind, descriptionEn: '' }), { setText })).toBe(true);
        expect(copyOutdated(bg({ kind, descriptionEnBasis: null }), { setText })).toBe(true);
        expect(copyOutdated(bg({ kind, descriptionEnBasis: '바 ' }), { setText })).toBe(true);
      }
    }
  });
  it('copyOutdated: ignores spaces at the ends of the description and the basis', () => {
    expect(copyOutdated(bg({ description: '카페\n', descriptionEnBasis: '카페 ', descriptionEnMode: 'set:v1' }), { setText: true })).toBe(false);
  });
  it('copyOutdated: a background wants set:v1 with the switch on, and anything else with it off', () => {
    expect(copyOutdated(bg(), { setText: true })).toBe(true);
    expect(copyOutdated(bg({ descriptionEnMode: 'literal' }), { setText: true })).toBe(true);
    expect(copyOutdated(bg({ descriptionEnMode: 'set:v1' }), { setText: true })).toBe(false);
    expect(copyOutdated(bg(), { setText: false })).toBe(false);
    expect(copyOutdated(bg({ descriptionEnMode: 'literal' }), { setText: false })).toBe(false);
    expect(copyOutdated(bg({ descriptionEnMode: 'set:v1' }), { setText: false })).toBe(true);
  });
  it('copyOutdated: characters and items follow the basis rule only', () => {
    for (const kind of ['character', 'item'] as const) {
      for (const setText of [true, false]) {
        expect(copyOutdated(bg({ kind }), { setText })).toBe(false);
        expect(copyOutdated(bg({ kind, descriptionEnMode: 'set:v1' }), { setText })).toBe(false);
      }
    }
  });

  it('rows read the mode and the Korean only when the doc has them', () => {
    const rows = (backgrounds: object[]) =>
      buildRc3SheetRows({
        script: { scenes: [{ location_ref: 'L_X', beats: [] }] } as never,
        storyPack: {} as never, glossary: [], props: [], backgrounds: backgrounds as never,
      });
    const bgDoc = { id: 'b', matchedLocationId: 'L_X', name: 'L_X', description: '카페', angles: [], descriptionEn: 'An empty cafe', descriptionEnBasis: '카페' };
    const plain = rows([bgDoc]).find((r) => r.kind === 'background')!;
    expect(plain).not.toHaveProperty('descriptionEnMode');
    expect(plain).not.toHaveProperty('descriptionSetKo');
    const set = rows([{ ...bgDoc, descriptionEnMode: 'set:v1', descriptionSetKo: '빈 카페' }]).find((r) => r.kind === 'background')!;
    expect(set).toMatchObject({ descriptionEnMode: 'set:v1', descriptionSetKo: '빈 카페' });
  });
});

// 12-17 (real-output proof): a place is part of another when its script ID extends the other's by `_<more>`.
describe('homePlaceOf', () => {
  const bg = (id: string) => ({ kind: 'background', id, label: id }) as unknown as Rc3SheetRow;
  const rows = [bg('L_HOME'), bg('L_HOME_ENTRY'), bg('L_HOME_ENTRY_SHOES'), bg('L_HOMEWARD'), bg('L_PARK'),
    { kind: 'character', id: 'L_HOME_X', label: 'x' } as unknown as Rc3SheetRow];
  it('finds the longest place this one extends, and nothing for a place of its own', () => {
    expect(homePlaceOf(bg('L_HOME_ENTRY'), rows)?.id).toBe('L_HOME');
    expect(homePlaceOf(bg('L_HOME_ENTRY_SHOES'), rows)?.id).toBe('L_HOME_ENTRY');
    expect(homePlaceOf(bg('L_HOME'), rows)).toBeNull();
    expect(homePlaceOf(bg('L_HOMEWARD'), rows)).toBeNull(); // a longer word is not a part
    expect(homePlaceOf(bg('L_PARK'), rows)).toBeNull();
    expect(homePlaceOf({ kind: 'character', id: 'L_HOME_X' }, rows)).toBeNull();
  });
});

describe('connectedPlacesOf: the places one opens onto (owner, 18 Dec 2026)', () => {
  const place = (id: string, connectedTo?: string[]) => ({ kind: 'background', id, label: id, connectedTo }) as unknown as Rc3SheetRow;
  const ids = (row: Rc3SheetRow, rows: Rc3SheetRow[]) => connectedPlacesOf(row, rows).map((r) => r.id);

  it('what the producer chose counts, and an id that is not a place here is left out', () => {
    const rows = [place('L_HALL', ['L_KITCHEN', 'L_GONE', 'L_HALL']), place('L_KITCHEN'), place('L_ROOF')];
    expect(ids(rows[0], rows)).toEqual(['L_KITCHEN']);
  });

  it('an emptied list stays empty, and a person is never connected', () => {
    const rows = [place('L_HALL', []), place('L_HALL_ENTRY')];
    expect(ids(rows[0], rows)).toEqual([]);
    expect(ids({ ...rows[0], kind: 'character' } as Rc3SheetRow, rows)).toEqual([]);
  });
});
