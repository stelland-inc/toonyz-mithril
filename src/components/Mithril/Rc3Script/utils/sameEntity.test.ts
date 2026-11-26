import fs from 'fs';
import path from 'path';
import { describe, expect, it } from 'vitest';

import type { IdConverterEntity } from '../../services/firestore/types';
import { distinctNames, libraryEntries, sameEntityFor, sameEntitySuggestions } from './sameEntity';
import { buildRc3SheetRows, type Rc3SheetRow } from './sheets';

const FIX = path.join(process.cwd(), 'mithril-backend/tests/fixtures');
const recorded = JSON.parse(fs.readFileSync(path.join(FIX, 'rc3_step3_regression/recorded_2026-11-20.json'), 'utf8'));
const storedA = JSON.parse(fs.readFileSync(path.join(FIX, 'rc3_source_checks/sabangsin_paid_check.json'), 'utf8'));
const storedB = JSON.parse(fs.readFileSync(path.join(FIX, 'rc3_source_checks/sabangsin_runtime_444b36b9.json'), 'utf8'));

/** The live run kept the rows call 01 was sent; consecutive rows of one name and type are one entity. */
function entitiesFromRows(rows: Array<Record<string, any>>): IdConverterEntity[] {
  const out: IdConverterEntity[] = [];
  for (const row of rows) {
    const last = out[out.length - 1];
    const variant = { id: row.id, description: row.description ?? '', tags: [] };
    if (last && last.name === row.name && last.type === row.type) last.variants.push(variant);
    else out.push({ name: row.name, type: row.type, variants: [variant] });
  }
  return out;
}

function suggestionsFor(glossary: IdConverterEntity[], script: any, storyPack: any, descriptions?: Record<string, string>) {
  const rows = buildRc3SheetRows({ script, storyPack, glossary, props: [], backgrounds: [], allStoryCharacters: true }).map(
    (row): Rc3SheetRow => (descriptions?.[row.id] ? { ...row, description: descriptions[row.id] } : row)
  );
  return sameEntitySuggestions({ glossary, rows });
}

describe("S3-005: the recorded glossaries group each person's versions (no base is ranked or suggested)", () => {
  it('live runs of 2026-11-20, with the card descriptions as they were sent', () => {
    const cards = Object.fromEntries(recorded.cards.map((c: any) => [c.id, c.description]));
    for (const name of ['run1', 'run2']) {
      const run = recorded[name];
      expect(suggestionsFor(entitiesFromRows(run.glossaryRowsAsSent), run.scriptAsStored ?? run.scriptReply, run.storyPack, cards)).toEqual([
        { entityName: '나린', memberIds: ['C_NARIN_CHILD', 'C_NARIN_PRESENT'] },
        { entityName: '백은호', memberIds: ['C_EUNHO_CHILD', 'C_EUNHO_PRESENT'] },
      ]);
    }
  });

  it('stored runs A and B', () => {
    expect(suggestionsFor(storedA.glossary, storedA.script, storedA.storyPack)).toEqual([
      { entityName: '나린', memberIds: ['C_NARIN_PRESENT', 'C_NARIN_CHILD'] },
      { entityName: '백은호', memberIds: ['C_EUNHO_PRESENT', 'C_EUNHO_CHILD'] },
    ]);
    expect(suggestionsFor(storedB.glossary, storedB.script, storedB.storyPack)).toEqual([
      { entityName: '나린', memberIds: ['C_NARIN_PRESENT', 'C_NARIN_PRETEEN'] },
      { entityName: '백은호', memberIds: ['C_BAEK_EUNHO_PRESENT', 'C_BAEK_EUNHO_PRETEEN'] },
    ]);
  });
});

describe('sameEntitySuggestions', () => {
  const row = (id: string, description = ''): Rc3SheetRow =>
    ({ kind: 'character', id, label: id, description, referenceImageRefs: [] }) as unknown as Rc3SheetRow;
  const variant = (id: string, description = '') => ({ id, description, tags: [] });
  const glossary: IdConverterEntity[] = [
    { name: 'Mina', type: 'CHARACTER', variants: [variant('C_MINA'), variant('C_MINA_CHILD')] },
    { name: 'Orb', type: 'ITEM', variants: [variant('I_ORB'), variant('I_ORB_BROKEN')] },
    { name: 'Solo', type: 'CHARACTER', variants: [variant('C_SOLO')] },
  ];

  it('ranks nothing: a masked version never outranks a clearly described one, whatever the descriptions say', () => {
    const masked = '가면으로 얼굴을 가린 소년, 검은 망토, 키가 작은';
    const clear = '흑발에 푸른 눈, 뺨에 흉터';
    for (const [first, second] of [[masked, clear], [clear, masked]]) {
      const out = sameEntitySuggestions({ glossary, rows: [row('C_MINA', first), row('C_MINA_CHILD', second)] });
      // Glossary order, nothing more: no reference, no reason, no score.
      expect(out).toEqual([{ entityName: 'Mina', memberIds: ['C_MINA', 'C_MINA_CHILD'] }]);
      expect(Object.keys(out[0]).sort()).toEqual(['entityName', 'memberIds']);
    }
  });

  it('groups by entity record, never by name: two entities with one name stay two groups', () => {
    const twins: IdConverterEntity[] = [
      { name: 'Kim', type: 'CHARACTER', variants: [variant('C_KIM_A'), variant('C_KIM_A_CHILD')] },
      { name: 'Kim', type: 'CHARACTER', variants: [variant('C_KIM_B'), variant('C_KIM_B_CHILD')] },
    ];
    const rows = ['C_KIM_A', 'C_KIM_A_CHILD', 'C_KIM_B', 'C_KIM_B_CHILD'].map((id) => row(id));
    expect(sameEntitySuggestions({ glossary: twins, rows })).toEqual([
      { entityName: 'Kim', memberIds: ['C_KIM_A', 'C_KIM_A_CHILD'] },
      { entityName: 'Kim', memberIds: ['C_KIM_B', 'C_KIM_B_CHILD'] },
    ]);
  });

  it('an ID listed by two entities belongs to the first only', () => {
    const shared: IdConverterEntity[] = [
      { name: 'A', type: 'CHARACTER', variants: [variant('C_X'), variant('C_Y')] },
      { name: 'B', type: 'CHARACTER', variants: [variant('C_Y'), variant('C_Z')] },
    ];
    expect(sameEntitySuggestions({ glossary: shared, rows: ['C_X', 'C_Y', 'C_Z'].map((id) => row(id)) })).toEqual([
      { entityName: 'A', memberIds: ['C_X', 'C_Y'] },
    ]);
  });

  it('needs two character rows of one entity; never an item, never one version alone', () => {
    expect(sameEntitySuggestions({ glossary, rows: [row('C_MINA'), row('C_SOLO')] })).toEqual([]);
    const items = [{ ...row('I_ORB'), kind: 'item' }, { ...row('I_ORB_BROKEN'), kind: 'item' }] as Rc3SheetRow[];
    expect(sameEntitySuggestions({ glossary, rows: items })).toEqual([]);
    expect(sameEntitySuggestions({ glossary: null, rows: [row('C_MINA'), row('C_MINA_CHILD')] })).toEqual([]);
  });

  it('finds the group of a row', () => {
    const list = sameEntitySuggestions({ glossary, rows: [row('C_MINA', 'black hair'), row('C_MINA_CHILD')] });
    expect(sameEntityFor(list, 'C_MINA_CHILD')?.memberIds).toEqual(['C_MINA', 'C_MINA_CHILD']);
    expect(sameEntityFor(list, 'C_SOLO')).toBeNull();
  });

  it('reads no look classification at all (the classifier only feeds the "No look stated" badge)', () => {
    const source = fs.readFileSync(path.join(process.cwd(), 'src/components/Mithril/Rc3Script/utils/sameEntity.ts'), 'utf8');
    expect(source).not.toMatch(/sheetLook|lookOf|categories/);
  });
});

describe('distinctNames (S3-005 card names)', () => {
  it('keeps a display name that is already apart, and adds the ID where versions still share one', () => {
    expect(
      distinctNames([
        { id: 'C_NARIN_CHILD', label: '나린 (어린 시절)' },
        { id: 'C_NARIN_PRESENT', label: '나린 (현재)' },
        { id: 'C_EUNHO_CHILD', label: '백은호' },
        { id: 'C_EUNHO_PRESENT', label: '백은호' },
      ])
    ).toEqual({
      C_NARIN_CHILD: '나린 (어린 시절)',
      C_NARIN_PRESENT: '나린 (현재)',
      C_EUNHO_CHILD: '백은호 · C_EUNHO_CHILD',
      C_EUNHO_PRESENT: '백은호 · C_EUNHO_PRESENT',
    });
  });
});

// ---------------------------------------------------------------------------------------------------------------------
// Step 3 M1-8 (S3-103 part a): the list grouped by person.

describe('M1-8 libraryEntries', () => {
  const row = (kind: Rc3SheetRow['kind'], id: string, label = id) => ({ kind, id, label }) as unknown as Rc3SheetRow;
  const ids = (entries: ReturnType<typeof libraryEntries>) =>
    entries.map((e) => (e.kind === 'card' ? e.row.id : `${e.name}[${e.rows.map((r) => r.id).join(',')}]`));

  it('with no group, gives today\'s list unchanged', () => {
    const rows = [row('character', 'C_A'), row('character', 'C_B'), row('background', 'L_X'), row('item', 'I_Y')];
    expect(ids(libraryEntries(rows, []))).toEqual(['C_A', 'C_B', 'L_X', 'I_Y']);
  });

  it('puts a person where its first card stands, its cards in today\'s order; the first entry is today\'s first card', () => {
    const rows = [row('character', 'C_A_CHILD'), row('character', 'C_B'), row('character', 'C_A_ADULT'), row('character', 'C_C')];
    // Glossary order is ADULT then CHILD; the list keeps today's order.
    const groups = [{ entityName: 'A', memberIds: ['C_A_ADULT', 'C_A_CHILD'] }];
    const entries = libraryEntries(rows, groups);
    expect(ids(entries)).toEqual(['A[C_A_CHILD,C_A_ADULT]', 'C_B', 'C_C']);
    const first = entries[0];
    expect(first.kind === 'person' ? first.rows[0] : first.row).toBe(rows[0]);
  });

  it('never groups by name: two records with the same name are two entries', () => {
    const rows = [row('character', 'C_A1', 'Same'), row('character', 'C_A2', 'Same')];
    expect(ids(libraryEntries(rows, []))).toEqual(['C_A1', 'C_A2']);
    const glossary = [
      { name: 'Same', type: 'CHARACTER', variants: [{ id: 'C_A1', description: '', tags: [] }] },
      { name: 'Same', type: 'CHARACTER', variants: [{ id: 'C_A2', description: '', tags: [] }] },
    ] as unknown as IdConverterEntity[];
    expect(ids(libraryEntries(rows, sameEntitySuggestions({ glossary, rows })))).toEqual(['C_A1', 'C_A2']);
  });

  it('an ID listed by two records goes to the first (sameEntitySuggestions\' rule)', () => {
    const rows = [row('character', 'C_X'), row('character', 'C_Y'), row('character', 'C_Z')];
    const glossary = [
      { name: 'First', type: 'CHARACTER', variants: [{ id: 'C_X', description: '', tags: [] }, { id: 'C_Y', description: '', tags: [] }] },
      { name: 'Second', type: 'CHARACTER', variants: [{ id: 'C_Y', description: '', tags: [] }, { id: 'C_Z', description: '', tags: [] }] },
    ] as unknown as IdConverterEntity[];
    expect(ids(libraryEntries(rows, sameEntitySuggestions({ glossary, rows })))).toEqual(['First[C_X,C_Y]', 'C_Z']);
  });

  it('groups that share an ID: the first keeps it, and a group left with one card is a single card (review L5)', () => {
    const rows = [row('character', 'C_X'), row('character', 'C_Y'), row('character', 'C_Z')];
    const groups = [
      { entityName: 'A', memberIds: ['C_X', 'C_Y'] },
      { entityName: 'B', memberIds: ['C_Y', 'C_Z'] },
    ];
    expect(ids(libraryEntries(rows, groups))).toEqual(['A[C_X,C_Y]', 'C_Z']);
  });

  it('never groups places or props, and a group with one card here is a single card', () => {
    const rows = [row('background', 'L_A'), row('background', 'L_B'), row('item', 'I_A'), row('character', 'C_ONLY')];
    const groups = [
      { entityName: 'Places', memberIds: ['L_A', 'L_B'] },
      { entityName: 'Lonely', memberIds: ['C_ONLY', 'C_ELSEWHERE'] },
    ];
    expect(ids(libraryEntries(rows, groups))).toEqual(['L_A', 'L_B', 'I_A', 'C_ONLY']);
  });

  it('on the three stored runs: the people grouped as the glossary records them', () => {
    const storedRain = JSON.parse(fs.readFileSync(path.join(FIX, 'rc3_source_checks/rain_station_trailer_paid_check.json'), 'utf8'));
    const characterIds = (run: { script: unknown; storyPack: unknown; glossary: IdConverterEntity[] }, all: boolean) => {
      const rows = buildRc3SheetRows({
        script: run.script as never, storyPack: run.storyPack as never, glossary: run.glossary, props: [], backgrounds: [], allStoryCharacters: all,
      }).filter((r) => r.kind === 'character');
      return ids(libraryEntries(rows, sameEntitySuggestions({ glossary: run.glossary, rows })));
    };
    expect(characterIds(storedA, false)).toEqual(['나린[C_NARIN_CHILD,C_NARIN_PRESENT]', '백은호[C_EUNHO_CHILD,C_EUNHO_PRESENT]']);
    expect(characterIds(storedA, true)).toEqual([
      '나린[C_NARIN_CHILD,C_NARIN_PRESENT]', '백은호[C_EUNHO_CHILD,C_EUNHO_PRESENT]', 'C_BOYS_BROTHER_CHILD',
    ]);
    expect(characterIds(storedB, false)).toEqual([
      '나린[C_NARIN_PRETEEN,C_NARIN_PRESENT]', '백은호[C_BAEK_EUNHO_PRETEEN,C_BAEK_EUNHO_PRESENT]',
    ]);
    expect(characterIds(storedRain, false)).toEqual(['C_SEOYOON_PRESENT', 'C_MINJAE_PRESENT', 'C_MINJAE_FATHER_PRESENT']);
  });
});
