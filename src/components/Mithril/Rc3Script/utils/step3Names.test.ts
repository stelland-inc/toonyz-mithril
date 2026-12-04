import fs from 'fs';
import path from 'path';
import { describe, expect, it } from 'vitest';
import { translate } from '@/lib/i18n';
import type { IdConverterEntity } from '../../services/firestore/types';
import { variantKeyOf, variantWord } from '../components/variantWord';
import { entityLabels, spellId } from './entityLabels';
import { buildRc3SheetRows, type Rc3SheetRow } from './sheets';
import {
  step3CardNames,
  step3ColourDetail,
  step3IdName,
  step3IdNames,
  step3LanguageName,
  step3NamesDetail,
  step3SpelledName,
  step3VersionWord,
} from './step3Names';

/**
 * Step 3 raw-ID follow-up (plan STEP3_RAW_ID_FOLLOWUP_PLAN_2026-11-26, section 7.1): Step 3's own names, and the proof
 * that the shared `variantWord` is unchanged for every other step.
 */

const ko = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const en = (key: Parameters<typeof translate>[0]) => translate(key, 'en');

const ID_PATTERN = /\b[CILP]_[A-Z0-9_]+\b/;
const RAW_ENDINGS_KO = /\b(preteen|teen|elder|accident)\b/;

const FIX = path.join(process.cwd(), 'mithril-backend/tests/fixtures/rc3_source_checks');
type Stored = { glossary: IdConverterEntity[]; storyPack: unknown; script: unknown };
const stored = (file: string): Stored => JSON.parse(fs.readFileSync(path.join(FIX, file), 'utf8'));
const RUNS: Record<string, Stored> = {
  runA: stored('sabangsin_paid_check.json'),
  runB: stored('sabangsin_runtime_444b36b9.json'),
  rain: stored('rain_station_trailer_paid_check.json'),
};
const rowsOf = (run: Stored): Rc3SheetRow[] =>
  buildRc3SheetRows({ script: run.script as never, storyPack: run.storyPack as never, glossary: run.glossary, props: [], backgrounds: [] });

// Plan 7.1 (review L4): the recorded live runs of 2026-11-20 too, built as the S3-005 tests build them (`sameEntity.test.ts`).
const recorded = JSON.parse(
  fs.readFileSync(path.join(process.cwd(), 'mithril-backend/tests/fixtures/rc3_step3_regression/recorded_2026-11-20.json'), 'utf8')
);
function entitiesFromRows(rows: Array<{ id: string; name: string; type: string; description?: string }>): IdConverterEntity[] {
  const out: IdConverterEntity[] = [];
  for (const row of rows) {
    const last = out[out.length - 1];
    const variant = { id: row.id, description: row.description ?? '', tags: [] };
    if (last && last.name === row.name && last.type === row.type) last.variants.push(variant as never);
    else out.push({ name: row.name, type: row.type, variants: [variant] } as unknown as IdConverterEntity);
  }
  return out;
}
const recordedRows = (name: 'run1' | 'run2'): Rc3SheetRow[] => {
  const run = recorded[name];
  return buildRc3SheetRows({
    script: run.scriptAsStored ?? run.scriptReply, storyPack: run.storyPack, glossary: entitiesFromRows(run.glossaryRowsAsSent),
    props: [], backgrounds: [], allStoryCharacters: true,
  });
};
const STORED_ROWS: Record<string, () => Rc3SheetRow[]> = {
  ...Object.fromEntries(Object.entries(RUNS).map(([name, data]) => [name, () => rowsOf(data)])),
  recordedRun1: () => recordedRows('run1'),
  recordedRun2: () => recordedRows('run2'),
};

const card = (id: string, label: string): Rc3SheetRow => ({ kind: 'character', id, label }) as Rc3SheetRow;

describe('the shared variantWord is unchanged (every other step keeps its words)', () => {
  // Today's output, pinned: the 7 words with keys, and the raw lower-case word for anything else.
  const TODAY: Record<string, [string, string]> = {
    CHILD: ['어린 시절', 'child'],
    YOUNG: ['어린 시절', 'young'],
    PRESENT: ['현재', 'present'],
    ADULT: ['성인', 'adult'],
    PAST: ['과거', 'past'],
    FUTURE: ['미래', 'future'],
    OLD: ['노년', 'old'],
    PRETEEN: ['preteen', 'preteen'],
    TEEN: ['teen', 'teen'],
    ELDER: ['elder', 'elder'],
    ACCIDENT: ['accident', 'accident'],
  };
  it.each(Object.entries(TODAY))('%s', (token, [koWord, enWord]) => {
    expect(variantWord(ko, token)).toBe(koWord);
    expect(variantWord(en, token)).toBe(enWord);
  });
  it('variantKeyOf is the same lookup: a key exactly for the 7 words, in any case', () => {
    for (const token of ['CHILD', 'YOUNG', 'PRESENT', 'ADULT', 'PAST', 'FUTURE', 'OLD']) {
      expect(variantKeyOf(token)).not.toBeNull();
      expect(variantKeyOf(token.toLowerCase())).toBe(variantKeyOf(token));
      expect(ko(variantKeyOf(token)!)).toBe(variantWord(ko, token));
    }
    for (const token of ['PRETEEN', 'TEEN', 'ELDER', 'ACCIDENT', 'A', '30', '']) expect(variantKeyOf(token)).toBeNull();
  });
  it('entityLabels, as the other steps call it, still gives the English ending (unchanged)', () => {
    const labels = entityLabels(
      [
        { entity_id: 'C_NARIN_PRETEEN', display_name: '나린' },
        { entity_id: 'C_NARIN_PRESENT', display_name: '나린' },
      ],
      (token) => variantWord(ko, token)
    );
    expect(labels).toEqual({ C_NARIN_PRETEEN: '나린 (preteen)', C_NARIN_PRESENT: '나린 (현재)' });
    expect(spellId('C_NARIN_PRETEEN')).toBe('Narin Preteen');
  });
});

describe('step3VersionWord', () => {
  it('gives the 7 shared words exactly as variantWord does', () => {
    for (const token of ['CHILD', 'YOUNG', 'PRESENT', 'ADULT', 'PAST', 'FUTURE', 'OLD']) {
      expect(step3VersionWord(ko, token)).toBe(variantWord(ko, token));
      expect(step3VersionWord(en, token)).toBe(variantWord(en, token));
    }
  });
  it('gives the approved words for PRETEEN, TEEN and ELDER (Q2)', () => {
    expect([step3VersionWord(ko, 'PRETEEN'), step3VersionWord(ko, 'TEEN'), step3VersionWord(ko, 'ELDER')]).toEqual([
      '초등학생 무렵',
      '10대',
      '노년',
    ]);
    expect([step3VersionWord(en, 'PRETEEN'), step3VersionWord(en, 'TEEN'), step3VersionWord(en, 'ELDER')]).toEqual([
      'pre-teen',
      'teen',
      'elderly',
    ]);
    expect(step3VersionWord(ko, 'preteen')).toBe('초등학생 무렵');
  });
  it('gives no word for an unknown ending', () => {
    for (const token of ['ACCIDENT', 'A', 'B', '30', '']) {
      expect(step3VersionWord(ko, token)).toBeNull();
      expect(step3VersionWord(en, token)).toBeNull();
    }
  });
});

describe('step3NamesDetail: the plan rules A1 to A5', () => {
  const names = (cards: Array<{ id: string; displayName?: string }>, t = ko) => step3NamesDetail(cards, t).names;

  it('A1: PRETEEN, TEEN and ELDER take the approved words when names are shared', () => {
    const cards = [
      { id: 'C_NARIN_PRETEEN', displayName: '나린' },
      { id: 'C_NARIN_TEEN', displayName: '나린' },
      { id: 'C_NARIN_ELDER', displayName: '나린' },
    ];
    expect(names(cards)).toEqual({ C_NARIN_PRETEEN: '나린 (초등학생 무렵)', C_NARIN_TEEN: '나린 (10대)', C_NARIN_ELDER: '나린 (노년)' });
    expect(names(cards, en)).toEqual({ C_NARIN_PRETEEN: '나린 (pre-teen)', C_NARIN_TEEN: '나린 (teen)', C_NARIN_ELDER: '나린 (elderly)' });
  });

  it('A2: an unknown ending is numbered, never shown', () => {
    const cards = [
      { id: 'C_HANYEOREUM_BEFORE_ACCIDENT', displayName: '한여름' },
      { id: 'C_HANYEOREUM_AFTER', displayName: '한여름' },
    ];
    expect(names(cards)).toEqual({ C_HANYEOREUM_BEFORE_ACCIDENT: '한여름 (모습 1)', C_HANYEOREUM_AFTER: '한여름 (모습 2)' });
    expect(names(cards, en)).toEqual({ C_HANYEOREUM_BEFORE_ACCIDENT: '한여름 (version 1)', C_HANYEOREUM_AFTER: '한여름 (version 2)' });
    expect(names([{ id: 'C_ELISA_BEFORE_30', displayName: '엘리사' }, { id: 'C_ELISA_PRESENT', displayName: '엘리사' }])).toEqual({
      C_ELISA_BEFORE_30: '엘리사 (모습 1)',
      C_ELISA_PRESENT: '엘리사 (현재)',
    });
  });

  it('A3: a name that already ends with its ending is numbered', () => {
    const cards = [
      { id: 'C_LEON_YOUNG', displayName: 'Leon Young' },
      { id: 'C_LEON_X', displayName: 'Leon Young' },
    ];
    expect(names(cards)).toEqual({ C_LEON_YOUNG: 'Leon Young (모습 1)', C_LEON_X: 'Leon Young (모습 2)' });
  });

  it('A4: in Korean CHILD and YOUNG read the same, so they are numbered; English keeps its words', () => {
    const cards = [
      { id: 'C_LEON_CHILD', displayName: '레온' },
      { id: 'C_LEON_YOUNG', displayName: '레온' },
      { id: 'C_LEON_PRESENT', displayName: '레온' },
    ];
    expect(names(cards)).toEqual({ C_LEON_CHILD: '레온 (모습 1)', C_LEON_YOUNG: '레온 (모습 2)', C_LEON_PRESENT: '레온 (현재)' });
    expect(names(cards, en)).toEqual({ C_LEON_CHILD: '레온 (child)', C_LEON_YOUNG: '레온 (young)', C_LEON_PRESENT: '레온 (present)' });
    // A4 (b): two records of one name with the same ending.
    expect(names([{ id: 'C_GUARD_A_PRESENT', displayName: '경비병' }, { id: 'C_GUARD_B_PRESENT', displayName: '경비병' }])).toEqual({
      C_GUARD_A_PRESENT: '경비병 (모습 1)',
      C_GUARD_B_PRESENT: '경비병 (모습 2)',
    });
  });

  it('A5: a card with no name is spelled out, with its version word in the page language', () => {
    expect(step3SpelledName('C_NARIN_PRETEEN', ko)).toBe('Narin (초등학생 무렵)');
    expect(step3SpelledName('C_NARIN_PRETEEN', en)).toBe('Narin (pre-teen)');
    expect(step3SpelledName('C_NARIN_CHILD', ko)).toBe('Narin (어린 시절)');
    expect(step3SpelledName('L_CAPITAL_CITY', ko)).toBe('Capital City');
    expect(step3SpelledName('C_NARIN', ko)).toBe('Narin');
    expect(step3SpelledName('C_CHILD', ko)).toBe('Child');
    expect(names([{ id: 'C_NARIN_PRETEEN' }])).toEqual({ C_NARIN_PRETEEN: 'Narin (초등학생 무렵)' });
  });

  it('A5 is for characters only: a place or a prop with no name is spelled as before (review M1)', () => {
    expect(step3SpelledName('L_NEW_DREAMSCAPE_PAST', ko, 'background')).toBe('New Dreamscape Past');
    expect(step3SpelledName('L_TOWN_OLD', ko, 'background')).toBe('Town Old');
    expect(step3SpelledName('I_WATCH_OLD', ko, 'item')).toBe('Watch Old');
    expect(step3SpelledName('L_CLUB_TEEN', en, 'background')).toBe(spellId('L_CLUB_TEEN'));
    expect(step3NamesDetail([{ id: 'L_TOWN_OLD' }], ko, 'background').names).toEqual({ L_TOWN_OLD: 'Town Old' });
  });

  it('a name told apart already keeps it; a single card keeps its name', () => {
    expect(names([{ id: 'C_A', displayName: '가' }, { id: 'C_B', displayName: '나' }])).toEqual({ C_A: '가', C_B: '나' });
  });

  it('rule 4 numbers names still equal, never with an ID', () => {
    const detail = step3NamesDetail(
      [
        { id: 'C_LEON_PRESENT', displayName: '레온' },
        { id: 'C_LEON_CHILD', displayName: '레온' },
        { id: 'C_OTHER', displayName: '레온 (현재)' },
      ],
      ko
    );
    expect(detail.names).toEqual({ C_LEON_PRESENT: '레온 (현재)', C_LEON_CHILD: '레온 (어린 시절)', C_OTHER: '레온 (현재) (모습 2)' });
    expect(detail.guarded).toEqual(['C_OTHER']);
  });
});

describe('step3CardNames on the stored runs', () => {
  it('run B: 나린 and 백은호 read with the approved words, KO and EN', () => {
    const rows = rowsOf(RUNS.runB);
    const koNames = step3CardNames(rows, ko);
    expect(koNames['character:C_NARIN_PRETEEN']).toBe('나린 (초등학생 무렵)');
    expect(koNames['character:C_NARIN_PRESENT']).toBe('나린 (현재)');
    expect(koNames['character:C_BAEK_EUNHO_PRETEEN']).toBe('백은호 (초등학생 무렵)');
    expect(koNames['character:C_BAEK_EUNHO_PRESENT']).toBe('백은호 (현재)');
    const enNames = step3CardNames(rows, en);
    expect(enNames['character:C_NARIN_PRETEEN']).toBe('나린 (pre-teen)');
    expect(enNames['character:C_NARIN_PRESENT']).toBe('나린 (present)');
  });

  for (const [run, rowsFor] of Object.entries(STORED_ROWS)) {
    it(`${run}: every name is readable and unique within its kind, KO and EN; rule 4 never fires`, () => {
      const rows = rowsFor();
      expect(rows.length).toBeGreaterThan(0);
      for (const t of [ko, en]) {
        const all = step3CardNames(rows, t);
        expect(Object.keys(all).length).toBe(rows.length);
        for (const kind of ['character', 'background', 'item'] as const) {
          const kindRows = rows.filter((r) => r.kind === kind);
          const kindNames = kindRows.map((r) => all[`${kind}:${r.id}`]);
          expect(new Set(kindNames).size, `${run} ${kind}`).toBe(kindNames.length);
          const detail = step3NamesDetail(
            kindRows.map((r) => ({ id: r.id, displayName: r.label === r.id ? undefined : r.label })),
            t,
            kind
          );
          expect(detail.guarded).toEqual([]);
        }
        for (const name of Object.values(all)) {
          expect(name, name).not.toMatch(ID_PATTERN);
          expect(name, name).not.toContain(' · ');
          if (t === ko) expect(name, name).not.toMatch(RAW_ENDINGS_KO);
        }
        // Review M1: a place or a prop with no name of its own is spelled exactly as before.
        for (const row of rows.filter((r) => r.kind !== 'character' && r.label === r.id)) {
          expect(all[`${row.kind}:${row.id}`]).toBe(spellId(row.id));
        }
      }
    });
  }

  it('recorded 2026-11-20: the unnamed place keeps its spelled name (review M1)', () => {
    const rows = recordedRows('run1');
    expect(rows.some((r) => r.id === 'L_NEW_DREAMSCAPE_PAST' && r.label === r.id)).toBe(true);
    expect(step3CardNames(rows, ko)['background:L_NEW_DREAMSCAPE_PAST']).toBe('New Dreamscape Past');
    expect(step3CardNames(rows, en)['background:L_NEW_DREAMSCAPE_PAST']).toBe('New Dreamscape Past');
  });

  it('a label equal to the ID is no name (as before), and kinds are named apart', () => {
    const rows = [card('C_NARIN_PRETEEN', 'C_NARIN_PRETEEN'), { ...card('L_HOME', '집'), kind: 'background' } as Rc3SheetRow];
    expect(step3CardNames(rows, ko)).toEqual({ 'character:C_NARIN_PRETEEN': 'Narin (초등학생 무렵)', 'background:L_HOME': '집' });
  });
});

describe('step3IdName and step3IdNames (the old-sheet options)', () => {
  const glossary = [
    { name: '나린', type: 'CHARACTER', variants: [{ id: 'C_NARIN_CHILD' }, { id: 'C_NARIN_PRESENT' }] },
    { name: '집', type: 'LOCATION', variants: [{ id: 'L_HOME' }] },
  ] as unknown as IdConverterEntity[];

  it('a glossary ID: the record name with its version word; else the spelled form', () => {
    expect(step3IdName('C_NARIN_CHILD', glossary, ko)).toBe('나린 (어린 시절)');
    expect(step3IdName('C_NARIN_CHILD', glossary, en)).toBe('나린 (child)');
    expect(step3IdName('L_HOME', glossary, ko)).toBe('집');
    expect(step3IdName('C_MINA_PRETEEN', glossary, ko)).toBe('Mina (초등학생 무렵)');
    expect(step3IdName('C_MINA_PRETEEN', null, en)).toBe('Mina (pre-teen)');
  });

  it('a place or a prop takes no version word (review M1): its glossary name, else spelled as before', () => {
    const places = [{ name: '마을', type: 'LOCATION', variants: [{ id: 'L_TOWN_OLD' }] }] as unknown as IdConverterEntity[];
    expect(step3IdName('L_TOWN_OLD', places, ko, 'background')).toBe('마을');
    expect(step3IdName('L_CLUB_PAST', places, ko, 'background')).toBe('Club Past');
    expect(step3IdName('I_WATCH_OLD', null, ko, 'item')).toBe('Watch Old');
    expect(step3IdNames(['L_TOWN_OLD', 'L_TOWN_OLD'], places, ko, 'background')).toEqual(['마을 (모습 1)', '마을 (모습 2)']);
  });

  it('options that read the same are numbered, never given an ID', () => {
    const names = step3IdNames(['C_NARIN_X', 'C_NARIN_Y', 'C_NARIN_CHILD'], [
      { name: '나린', type: 'CHARACTER', variants: [{ id: 'C_NARIN_X' }, { id: 'C_NARIN_Y' }, { id: 'C_NARIN_CHILD' }] },
    ] as unknown as IdConverterEntity[], ko);
    expect(names).toEqual(['나린 (모습 1)', '나린 (모습 2)', '나린 (어린 시절)']);
    for (const name of names) expect(name).not.toMatch(ID_PATTERN);
  });
});

describe('step3LanguageName (I4) and step3ColourDetail (E3)', () => {
  it('names the four voice languages; another code stays as it is', () => {
    expect(['ko', 'en', 'ja', 'zh'].map((c) => step3LanguageName(ko, c))).toEqual(['한국어', '영어', '일본어', '중국어']);
    expect(['ko', 'en', 'ja', 'zh'].map((c) => step3LanguageName(en, c))).toEqual(['Korean', 'English', 'Japanese', 'Chinese']);
    expect(step3LanguageName(ko, 'fr')).toBe('fr');
  });

  it('translates the backend colour change; anything else is left as sent', () => {
    expect(step3ColourDetail(ko, 'black → brown')).toBe('검은색 → 갈색');
    expect(step3ColourDetail(en, 'black → brown')).toBe('black → brown');
    // Every value of the backend's closed lists (rc3_identity.py HAIR_COLOURS, EYE_COLOURS) but "other".
    for (const colour of ['black', 'brown', 'blonde', 'red', 'light', 'blue', 'green', 'purple', 'pink', 'grey', 'gold']) {
      expect(step3ColourDetail(ko, `${colour} → ${colour}`)).not.toContain(colour);
      expect(step3ColourDetail(en, `${colour} → ${colour}`)).toBe(`${colour} → ${colour}`);
    }
    for (const odd of ['black', 'black → silver', 'other → brown', 'black -> brown', 'a → b → c', '']) {
      expect(step3ColourDetail(ko, odd)).toBe(odd);
    }
    // Review N2: a finding with no detail is passed through, never a crash.
    expect(step3ColourDetail(ko, undefined as unknown as string)).toBeUndefined();
  });
});
