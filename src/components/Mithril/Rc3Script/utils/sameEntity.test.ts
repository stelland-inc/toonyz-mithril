import fs from 'fs';
import path from 'path';
import { describe, expect, it } from 'vitest';

import type { IdConverterEntity } from '../../services/firestore/types';
import { distinctNames, sameEntityFor, sameEntitySuggestions } from './sameEntity';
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
