/* eslint-disable mithril/no-raw-hangul -- Korean values stand in for record data (synthetic cast), not UI copy */
import { describe, expect, it } from 'vitest';

import { personViews, type PersonView } from './step3Records';
import { ageState, fact, person, storyFact } from './step3RecordsFake.testkit';
import type { Step3Facts, Step3PageRecord, Step3Record, Step3State } from './step3RecordsApi';
import {
  ALIKE_FACTS,
  castSides,
  comparePlain,
  lookAlikes,
  markRows,
  marksOf,
  notesFor,
  plain,
  referenceVersion,
  valueOf,
  type CastScene,
} from './step3Cast';

/** S3-207 (G-03): the look-alike rule of the cast side by side. Pure; every case is a deterministic answer. */

const design = (ko: string, en?: string) => fact('design', en ? { ko, en } : { ko }, { by: 'owner:u1' });
const suggestion = (ko: string) => fact('suggested', { ko });

function page(content: Step3Record): Step3PageRecord {
  return {
    recordKey: content.recordKey,
    readable: true,
    changeable: true,
    content,
    approvedVersion: null,
    pendingVersion: 1,
    decisions: 1,
    waiting: [],
    approvedParts: [],
  };
}

/** The same look on both: black hair, long straight hair, slim, a teenager; no outfit, no mark. */
const LOOK: Step3Facts = {
  hairColour: design('검은 머리'),
  hairStyle: design('긴 생머리'),
  build: design('마른 체형'),
  eyes: design('갈색 눈'),
};

function cast(...people: Array<[string, Step3State[], Partial<Step3Record>?]>): PersonView[] {
  return personViews(people.map(([key, states, extra]) => page(person(key, { ko: key }, states, extra ?? {}))));
}

const teen = (appearance: Step3Facts = LOOK, key = 'st_now') => ageState(key, 'teenager', appearance);
const scene = (sceneId: string, number: number, ...members: Array<[string, string[]?]>): CastScene => ({
  sceneId,
  number,
  cast: members.map(([recordKey, stateKeys]) => ({ recordKey, stateKeys: stateKeys ?? [] })),
});

describe('plain: how two values are compared', () => {
  it('ignores case, spaces, punctuation and width, and nothing else', () => {
    expect(plain(' Long, Black  hair. ')).toBe('longblackhair');
    expect(plain('긴 생머리')).toBe(plain('긴생머리'));
    expect(plain('ＢＬＡＣＫ')).toBe('black');
    expect(plain('검은 머리')).not.toBe(plain('검은색 머리'));
    // S207-R-L6: symbols are folded away too.
    expect(plain('black★')).toBe(plain('black'));
    expect(plain('긴 생머리 ♡')).toBe(plain('긴생머리'));
  });

  it('two values are the same only in a language both have, and in every language both have', () => {
    expect(comparePlain({ ko: '검은 머리' }, { ko: '검은머리' })).toBe('same');
    expect(comparePlain({ ko: '검은 머리', en: 'black hair' }, { en: 'Black hair' })).toBe('same');
    expect(comparePlain({ ko: '검은 머리', en: 'black hair' }, { ko: '검은 머리', en: 'dark hair' })).toBe('different');
    expect(comparePlain({ ko: '검은 머리' }, { ko: '갈색 머리' })).toBe('different');
    // No language in common: nothing is translated, so they cannot be compared.
    expect(comparePlain({ ko: '검은 머리' }, { en: 'black hair' })).toBe('unknown');
    expect(comparePlain(null, { ko: '검은 머리' })).toBe('unknown');
    expect(comparePlain({ ko: '  ' }, { ko: '  ' })).toBe('unknown');
    expect(comparePlain({ ko: '' }, { ko: '검은 머리' })).toBe('unknown');
  });
});

describe('valueOf: what counts as a key fact', () => {
  it('a story fact, a design, a different design, a shared trait and a suggestion count; nothing else does', () => {
    const [p] = cast([
      'a',
      [
        teen({
          hairColour: storyFact({ ko: '검은 머리' }, '검은 머리'),
          hairStyle: suggestion('긴 생머리'),
          build: { ...storyFact({ ko: '마른' }, '마른'), override: { text: { ko: '큰 키' }, by: 'owner:u1', at: 'x', reason: 'r' } },
          eyes: { ...storyFact({ ko: '갈색 눈' }, '갈색 눈'), others: [{ kind: 'source', value: { text: { ko: '검은 눈' }, origin: 'source', evidence: null }, by: 'm', at: 'x', reason: '', settled: false }] },
        }),
      ],
      { shared: { outfit: design('교복') } },
    ]);
    const rows = Object.fromEntries(p.versions[0].rows.map((r) => [r.field, r]));
    expect(valueOf(rows.hairColour)).toEqual({ ko: '검은 머리' });
    expect(valueOf(rows.hairStyle)).toEqual({ ko: '긴 생머리' });
    expect(valueOf(rows.build)).toEqual({ ko: '큰 키' });
    expect(valueOf(rows.outfit)).toEqual({ ko: '교복' });
    expect(valueOf(rows.eyes)).toBeNull(); // the story says two things
    expect(valueOf(rows.face)).toBeNull(); // not stated
    expect(valueOf(undefined)).toBeNull();
  });
});

describe('referenceVersion: the version a card shows first', () => {
  it('is the visual reference when it names a version, else the first version, else none', () => {
    const [a, b, c, d] = cast(
      ['a', [teen(LOOK, 'st_one'), teen(LOOK, 'st_two')], { visualReference: 'st_two' }],
      ['b', [teen(LOOK, 'st_one'), teen(LOOK, 'st_two')]],
      ['c', []],
      ['d', [teen(LOOK, 'st_one')], { visualReference: 'st_gone' }]
    );
    expect(referenceVersion(a)?.state.stateKey).toBe('st_two');
    expect(referenceVersion(b)?.state.stateKey).toBe('st_one');
    expect(referenceVersion(c)).toBeNull();
    expect(referenceVersion(d)?.state.stateKey).toBe('st_one');
  });
});

describe('lookAlikes: two characters in one scene who look alike', () => {
  it('same hair colour, hairstyle, build and age group, in a shared scene, with no outfit or mark: a note naming the scenes and the facts', () => {
    const people = cast(['a', [teen()]], ['b', [teen()]]);
    const found = lookAlikes(people, [scene('S1', 1, ['a', ['st_now']], ['b', ['st_now']]), scene('S2', 2, ['a']), scene('S3', 3, ['b'], ['a'])]);
    expect(found).toEqual([
      {
        a: { recordKey: 'a', stateKey: 'st_now' },
        b: { recordKey: 'b', stateKey: 'st_now' },
        scenes: [
          { sceneId: 'S1', number: 1 },
          { sceneId: 'S3', number: 3 },
        ],
        same: [...ALIKE_FACTS],
        outfit: 'notDecided',
        marks: 'none',
      },
    ]);
  });

  it('the same outfit and the same mark do not tell them apart either, and the note says so', () => {
    const scar = [design('왼쪽 뺨의 흉터')];
    const look = { ...LOOK, outfit: design('교복'), marks: scar };
    const [found] = lookAlikes(cast(['a', [teen(look)]], ['b', [teen({ ...look, outfit: design(' 교 복 ') })]]), [scene('S1', 1, ['a'], ['b'])]);
    expect(found.outfit).toBe('same');
    expect(found.marks).toBe('same');
  });

  it('outfits written in languages with none in common may differ: no note; an accessory is no mark', () => {
    const korean = cast(['a', [teen({ ...LOOK, outfit: design('교복') })]], ['b', [teen({ ...LOOK, outfit: fact('design', { en: 'apron' }) })]]);
    expect(lookAlikes(korean, [scene('S1', 1, ['a'], ['b'])])).toEqual([]);
    // Marks with no language in common may differ, so they tell the two apart.
    const marked = cast(['a', [teen({ ...LOOK, marks: [design('흉터')] })]], ['b', [teen({ ...LOOK, marks: [fact('design', { en: 'scar' })] })]]);
    expect(lookAlikes(marked, [scene('S1', 1, ['a'], ['b'])])).toEqual([]);
    const glasses = cast(['a', [teen({ ...LOOK, accessories: [design('안경')] })]], ['b', [teen()]]);
    expect(marksOf(glasses[0], glasses[0].versions[0])).toEqual([]);
    expect(lookAlikes(glasses, [scene('S1', 1, ['a'], ['b'])])).toMatchObject([{ marks: 'none' }]);
  });

  it('S207-R-M1: a mark that is not known (stated two ways, or not stated) is no "no mark": no note follows from it', () => {
    const twoWays = {
      ...storyFact({ ko: '흉터' }, '흉터'),
      others: [{ kind: 'source', value: { text: { ko: '점' }, origin: 'source' as const, evidence: null }, by: 'm', at: 'x', reason: '', settled: false }],
    };
    const notStated = fact('unknown', null);
    for (const unknown of [twoWays, notStated]) {
      const people = cast(['a', [teen({ ...LOOK, marks: [unknown] })]], ['b', [teen()]]);
      expect(marksOf(people[0], people[0].versions[0])).toEqual([]);
      expect(markRows(people[0], people[0].versions[0]).map((r) => r.kind)).toEqual([unknown === notStated ? 'notStated' : 'conflict']);
      expect(lookAlikes(people, [scene('S1', 1, ['a'], ['b'])])).toEqual([]);
      // On the other side too, and as a shared mark.
      expect(lookAlikes(cast(['a', [teen()]], ['b', [teen()], { shared: { marks: [unknown] } }]), [scene('S1', 1, ['a'], ['b'])])).toEqual([]);
    }
    // A known mark beside an unknown one on both sides: still not known as a whole, so no note.
    const both = { ...LOOK, marks: [design('흉터'), twoWays] };
    expect(lookAlikes(cast(['a', [teen(both)]], ['b', [teen(both)]]), [scene('S1', 1, ['a'], ['b'])])).toEqual([]);
  });

  it('two people who look alike but never share a scene get no note', () => {
    const people = cast(['a', [teen()]], ['b', [teen()]]);
    expect(lookAlikes(people, [scene('S1', 1, ['a']), scene('S2', 2, ['b'])])).toEqual([]);
    expect(lookAlikes(people, [])).toEqual([]);
  });

  it.each([
    ['a different outfit', { outfit: design('교복') }, { outfit: design('앞치마') }],
    ['a mark on one of them', { marks: [design('흉터')] }, {}],
    ['different marks', { marks: [design('흉터')] }, { marks: [design('점')] }],
    ['a second mark on one of them', { marks: [design('흉터')] }, { marks: [design('흉터'), design('점')] }],
    ['a different hair colour', {}, { hairColour: design('갈색 머리') }],
    ['a different hairstyle', {}, { hairStyle: design('짧은 머리') }],
    ['a different build', {}, { build: design('큰 키') }],
  ] as Array<[string, Step3Facts, Step3Facts]>)('%s tells them apart', (_name, own, other) => {
    const people = cast(['a', [teen({ ...LOOK, ...own })]], ['b', [teen({ ...LOOK, ...other })]]);
    expect(lookAlikes(people, [scene('S1', 1, ['a'], ['b'])])).toEqual([]);
  });

  it('a different age group tells them apart, by the life stage or else by the stated age', () => {
    const adult = ageState('st_now', 'young_adult', LOOK);
    expect(lookAlikes(cast(['a', [teen()]], ['b', [adult]]), [scene('S1', 1, ['a'], ['b'])])).toEqual([]);
    const noStage = (age: string) => ({ ...ageState('st_now', null, { ...LOOK, apparentAge: design(age) }) });
    expect(lookAlikes(cast(['a', [noStage('17세')]], ['b', [noStage('40대')]]), [scene('S1', 1, ['a'], ['b'])])).toEqual([]);
    expect(lookAlikes(cast(['a', [noStage('17세')]], ['b', [noStage('17 세')]]), [scene('S1', 1, ['a'], ['b'])])).toHaveLength(1);
    // A life stage on one only: the stated ages are compared.
    const mixed = cast(['a', [ageState('st_now', 'teenager', { ...LOOK, apparentAge: design('17세') })]], ['b', [noStage('17세')]]);
    expect(lookAlikes(mixed, [scene('S1', 1, ['a'], ['b'])])).toHaveLength(1);
  });

  it('a key fact not decided on either side is no likeness: unknown values never make a note', () => {
    for (const field of ['hairColour', 'hairStyle', 'build'] as const) {
      const { [field]: _gone, ...rest } = LOOK;
      expect(lookAlikes(cast(['a', [teen(rest)]], ['b', [teen()]]), [scene('S1', 1, ['a'], ['b'])])).toEqual([]);
      expect(lookAlikes(cast(['a', [teen()]], ['b', [teen(rest)]]), [scene('S1', 1, ['a'], ['b'])])).toEqual([]);
    }
    const unknownAge = ageState('st_now', null, LOOK);
    expect(lookAlikes(cast(['a', [unknownAge]], ['b', [unknownAge]]), [scene('S1', 1, ['a'], ['b'])])).toEqual([]);
    // Written in two languages with none in common: not comparable, so no note.
    const english = { ...LOOK, hairColour: fact('design', { en: 'black hair' }) };
    expect(lookAlikes(cast(['a', [teen(english)]], ['b', [teen()]]), [scene('S1', 1, ['a'], ['b'])])).toEqual([]);
    // The story says two things about the hair colour: not decided.
    const conflict = { ...LOOK, hairColour: { ...storyFact({ ko: '검은 머리' }, '검은 머리'), others: [{ kind: 'source', value: { text: { ko: '갈색 머리' }, origin: 'source' as const, evidence: null }, by: 'm', at: 'x', reason: '', settled: false }] } };
    expect(lookAlikes(cast(['a', [teen(conflict)]], ['b', [teen()]]), [scene('S1', 1, ['a'], ['b'])])).toEqual([]);
  });

  it('proposed facts (suggestions) count as well as approved ones, and the eyes do not tell people apart', () => {
    const proposed = { hairColour: suggestion('검은 머리'), hairStyle: suggestion('긴 생머리'), build: suggestion('마른 체형'), eyes: design('파란 눈') };
    expect(lookAlikes(cast(['a', [teen(proposed)]], ['b', [teen()]]), [scene('S1', 1, ['a'], ['b'])])).toHaveLength(1);
  });

  it('a shared trait and a shared lasting mark count for every version', () => {
    const sharedLook = { shared: { hairColour: design('검은 머리'), marks: [design('흉터')] } };
    const { hairColour: _h, ...rest } = LOOK;
    const people = cast(['a', [teen(rest)], sharedLook], ['b', [teen()]]);
    expect(marksOf(people[0], people[0].versions[0])).toEqual([{ ko: '흉터' }]);
    expect(lookAlikes(people, [scene('S1', 1, ['a'], ['b'])])).toEqual([]); // the mark sets 'a' apart
    const both = cast(['a', [teen(rest)], sharedLook], ['b', [teen(rest)], sharedLook]);
    expect(lookAlikes(both, [scene('S1', 1, ['a'], ['b'])])).toMatchObject([{ marks: 'same' }]);
  });

  it('more than two alike in one scene: a note for every pair, in the order of the cards', () => {
    const people = cast(['a', [teen()]], ['b', [teen()]], ['c', [teen()]], ['d', [teen({ ...LOOK, build: design('큰 키') })]]);
    const found = lookAlikes(people, [scene('S1', 1, ['c'], ['b'], ['a'], ['d'])]);
    expect(found.map((f) => `${f.a.recordKey}-${f.b.recordKey}`)).toEqual(['a-b', 'a-c', 'b-c']);
    expect(notesFor('b', found).map((n) => n.other.recordKey)).toEqual(['a', 'c']);
    expect(notesFor('d', found)).toEqual([]);
  });

  it('the versions compared are the ones the scene names; a scene that names none compares the version the card shows', () => {
    const child = ageState('st_child', 'young_child', { ...LOOK });
    const people = cast(['a', [teen(), child]], ['b', [ageState('st_kid', 'young_child', LOOK), teen(LOOK, 'st_teen')], { visualReference: 'st_teen' }]);
    // In S1 'a' is a child and 'b' is a child: alike. In S2 'a' is a teenager and 'b' is named with no version (its card's: a teenager).
    const found = lookAlikes(people, [scene('S1', 1, ['a', ['st_child']], ['b', ['st_kid']]), scene('S2', 2, ['a', ['st_now']], ['b'])]);
    expect(found).toMatchObject([
      { a: { recordKey: 'a', stateKey: 'st_now' }, b: { recordKey: 'b', stateKey: 'st_teen' }, scenes: [{ number: 2 }] },
      { a: { recordKey: 'a', stateKey: 'st_child' }, b: { recordKey: 'b', stateKey: 'st_kid' }, scenes: [{ number: 1 }] },
    ]);
    // A child in a scene with a teenager: different age groups, no note.
    expect(lookAlikes(people, [scene('S1', 1, ['a', ['st_child']], ['b', ['st_teen']])])).toEqual([]);
    // S207-R-L4: a scene that names versions the person does not have compares none of the person's versions; only a
    // scene that names no version at all falls back to the card's version.
    expect(castSides(people[0], ['st_gone'])).toEqual([]);
    expect(castSides(people[0], []).map((v) => v.state.stateKey)).toEqual(['st_now']);
    expect(lookAlikes(people, [scene('S1', 1, ['a', ['st_gone']], ['b'])])).toEqual([]);
    expect(castSides(people[0], ['st_child', 'st_now', 'st_child']).map((v) => v.state.stateKey)).toEqual(['st_now', 'st_child']);
  });

  it('one person is never compared with themself, and records with no card or no version are skipped', () => {
    const people = cast(['a', [teen(), teen(LOOK, 'st_two')]], ['e', []]);
    expect(lookAlikes(people, [scene('S1', 1, ['a', ['st_now', 'st_two']], ['e'], ['ghost'])])).toEqual([]);
  });

  it('a scene listed twice or out of order still reads once each, in the scenes\' order', () => {
    const people = cast(['a', [teen()]], ['b', [teen()]]);
    const s2 = scene('S2', 2, ['a'], ['b']);
    const [found] = lookAlikes(people, [s2, scene('S1', 1, ['b'], ['a']), s2, scene('S1', 1, ['a'], ['b', ['st_now']])]);
    expect(lookAlikes(people, [scene('S1', 1, ['a'], ['a', ['st_now']], ['b'], ['b'])])[0].scenes).toEqual([{ sceneId: 'S1', number: 1 }]);
    expect(found.scenes).toEqual([
      { sceneId: 'S1', number: 1 },
      { sceneId: 'S2', number: 2 },
    ]);
  });

  it('gives the same answer for the same input, and changes nothing it is given', () => {
    const people = cast(['a', [teen()]], ['b', [teen()]]);
    const scenes = [scene('S1', 1, ['a'], ['b'])];
    const before = JSON.stringify([people, scenes]);
    expect(lookAlikes(people, scenes)).toEqual(lookAlikes(people, scenes));
    expect(JSON.stringify([people, scenes])).toBe(before);
  });
});

describe('notesFor: a pair, read from either card', () => {
  it('each card reads the other person as "other" and its own version as "own"', () => {
    const found = lookAlikes(cast(['a', [teen()]], ['b', [teen()]]), [scene('S1', 1, ['a'], ['b'])]);
    expect(notesFor('a', found)).toEqual([{ own: found[0].a, other: found[0].b, alike: found[0] }]);
    expect(notesFor('b', found)).toEqual([{ own: found[0].b, other: found[0].a, alike: found[0] }]);
  });
});
