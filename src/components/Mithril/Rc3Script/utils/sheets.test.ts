import { describe, expect, it } from 'vitest';
import type { BackgroundDocument, IdConverterEntity, PropDocument } from '../../services/firestore/types';
import { buildRc3SheetRows, scriptRefs } from './sheets';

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

describe('scriptRefs', () => {
  it('lists actors and places once, in first-seen order', () => {
    expect(scriptRefs(script)).toEqual({
      characters: ['C_MINA', 'C_JUN', 'C_SORA'],
      locations: ['L_CAFE', 'L_ROOF'],
    });
  });

  it('tolerates a missing or malformed script', () => {
    expect(scriptRefs(null)).toEqual({ characters: [], locations: [] });
    expect(scriptRefs({ scenes: [{ beats: 'x' }, null] } as never)).toEqual({ characters: [], locations: [] });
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
