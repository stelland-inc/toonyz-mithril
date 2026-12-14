/* eslint-disable mithril/no-raw-hangul -- Korean values stand in for record data (QA-S1 synthetic cast), not UI copy */
import fs from 'fs';
import path from 'path';
import { describe, expect, it } from 'vitest';

import required from '../../../../../mithril-backend/app/core/rc3_step3_required_fields.json';
import {
  LOOK_FIELDS,
  REQUIRED_FIELDS,
  acceptAllOps,
  addOutfitOp,
  ageOf,
  approvalNames,
  approvalOf,
  numberedNames,
  factRow,
  openConflicts,
  personName,
  personViews,
  questionOffers,
  readinessOf,
  rowActions,
  rowOps,
  sharedRows,
  statePart,
  textIn,
  typedText,
  versionView,
  HEIGHT_FIELD,
  heightLooksLikeMetres,
  heightText,
  type FactRow,
} from './step3Records';
import { ageState, fact, person, storyFact } from './step3RecordsFake.testkit';
import type { Step3Fact, Step3PageRecord, Step3Record } from './step3RecordsApi';

/** Stream G wave 1 (S3-201, M1-9): the page's reading of a Step 3 record. QA-S1's synthetic cast (하윤, 미라). */

const design = (ko: string) => fact('design', { ko }, { by: 'owner:u1' });
const suggestion = (ko: string) => fact('suggested', { ko });
const unknown = (): Step3Fact => fact('unknown', null, { by: null, at: null });
const conflicted = (): Step3Fact =>
  storyFact({ ko: '검은 머리' }, '긴 검은 머리', {
    others: [
      { kind: 'disagrees', value: { text: { ko: '갈색 머리' }, origin: 'source', evidence: null }, by: 'model:proposal', at: 'x', reason: '', settled: false },
      { kind: 'repeats', value: { text: { ko: '검은 머리' }, origin: 'source', evidence: null }, by: 'model:proposal', at: 'x', reason: '', settled: true },
    ],
  });

function page(content: Step3Record, given: Partial<Step3PageRecord> = {}): Step3PageRecord {
  return {
    recordKey: content.recordKey,
    readable: true,
    changeable: true,
    content,
    approvedVersion: null,
    pendingVersion: 1,
    decisions: 1,
    waiting: ['record', ...(content.states ?? []).map((s) => `state_${s.stateKey}`)],
    approvedParts: [],
    ...given,
  };
}

const complete = () => ({
  apparentAge: design('17세'),
  hairColour: storyFact({ ko: '검은 머리' }, '긴 검은 머리'),
  hairStyle: design('긴 생머리'),
  eyes: storyFact({ ko: '짙은 갈색 눈' }, '짙은 갈색 눈'),
  build: design('보통 체형'),
  outfit: design('교복'),
});

describe('a row says where its value came from', () => {
  it('a story fact shows its value and quote and counts', () => {
    const row = factRow('hairColour', 'states.st_now.hairColour', storyFact({ ko: '검은 머리' }, '긴 검은 머리'));
    expect(row).toEqual({
      field: 'hairColour', where: 'states.st_now.hairColour', required: true, kind: 'stated', value: { ko: '검은 머리' },
      story: null, quote: '긴 검은 머리', reason: null, choices: [], counts: true,
    });
  });

  it('a design counts; a suggestion is shown and does not count', () => {
    expect(factRow('outfit', 'w', design('교복'))).toMatchObject({ kind: 'design', value: { ko: '교복' }, counts: true, quote: null });
    expect(factRow('outfit', 'w', suggestion('교복'))).toMatchObject({ kind: 'suggestion', value: { ko: '교복' }, counts: false });
  });

  it('nothing, or a fact that is not known, is "not stated"', () => {
    for (const f of [undefined, unknown()]) {
      expect(factRow('build', 'w', f)).toMatchObject({ kind: 'notStated', value: null, counts: false, required: true });
    }
  });

  it('a design over a story fact differs from the story: the design counts, the story value and the reason stay shown', () => {
    const over = { ...storyFact({ ko: '검은 머리' }, '긴 검은 머리'), override: { text: { ko: '은발' }, by: 'owner:u1', at: 'x', reason: '시리즈 설정' } };
    expect(factRow('hairColour', 'w', over)).toMatchObject({
      kind: 'differs', value: { ko: '은발' }, story: { ko: '검은 머리' }, quote: '긴 검은 머리', reason: '시리즈 설정', counts: true,
    });
    const noReason = { ...over, override: { ...over.override, reason: '' } };
    expect(factRow('hairColour', 'w', noReason).reason).toBeNull();
  });

  it('two story statements not settled are a conflict: both to choose from, and it does not count', () => {
    const row = factRow('hairColour', 'w', conflicted());
    expect(row).toMatchObject({ kind: 'conflict', value: null, counts: false, quote: '긴 검은 머리' });
    expect(row.choices).toEqual([{ ko: '검은 머리' }, { ko: '갈색 머리' }]);
    expect(openConflicts(conflicted())).toEqual([{ ko: '갈색 머리' }]);
  });

  it('an override wins over an open conflict (the PD decided the field)', () => {
    const both = { ...conflicted(), override: { text: { ko: '은발' }, by: 'owner:u1', at: 'x', reason: 'r' } };
    expect(factRow('hairColour', 'w', both).kind).toBe('differs');
  });

  it('a version with no value of its own takes a shared story fact or design, labelled as shared, and it counts', () => {
    expect(factRow('eyes', 'w', undefined, design('짙은 갈색 눈'))).toMatchObject({ kind: 'shared', value: { ko: '짙은 갈색 눈' }, counts: true });
    expect(factRow('eyes', 'w', unknown(), storyFact({ ko: '갈색 눈' }, '갈색 눈'))).toMatchObject({ kind: 'shared', counts: true });
    const over = { ...design('x'), origin: 'source' as const, override: { text: { ko: '푸른 눈' }, by: 'owner:u1', at: 'x', reason: 'r' } };
    expect(factRow('eyes', 'w', undefined, over).value).toEqual({ ko: '푸른 눈' });
  });

  it('a shared suggestion, a shared trait not known, or a shared conflict is not taken', () => {
    expect(factRow('eyes', 'w', undefined, suggestion('갈색 눈')).kind).toBe('notStated');
    expect(factRow('eyes', 'w', undefined, unknown()).kind).toBe('notStated');
    expect(factRow('eyes', 'w', undefined, conflicted()).kind).toBe('notStated');
  });

  it("a version's own value wins over a shared trait, whatever its origin", () => {
    expect(factRow('eyes', 'w', suggestion('검은 눈'), design('갈색 눈')).kind).toBe('suggestion');
    expect(factRow('eyes', 'w', design('검은 눈'), design('갈색 눈')).value).toEqual({ ko: '검은 눈' });
  });

  it('only the fields of section 5.5 are needed for a drawing', () => {
    expect([...REQUIRED_FIELDS].sort()).toEqual(['apparentAge', 'build', 'eyes', 'hairColour', 'hairStyle', 'outfit']);
    for (const field of ['face', 'skin', 'marks', 'accessories'] as const) expect(factRow(field, 'w', undefined).required).toBe(false);
  });
});

describe('readiness', () => {
  const rows = (kinds: Partial<Record<(typeof LOOK_FIELDS)[number], Step3Fact>>) =>
    LOOK_FIELDS.map((f) => factRow(f, `states.s.${f}`, kinds[f]));

  it('a version with a required field missing needs information, and says which, in the page order', () => {
    const { outfit: _o, apparentAge: _a, ...rest } = complete();
    expect(readinessOf(rows(rest))).toEqual({ readiness: 'needsInformation', missing: ['apparentAge', 'outfit'] });
  });

  it('a required field that only holds a suggestion is still missing', () => {
    expect(readinessOf(rows({ ...complete(), outfit: suggestion('교복') }))).toEqual({ readiness: 'needsInformation', missing: ['outfit'] });
  });

  it('a required field in conflict is missing', () => {
    expect(readinessOf(rows({ ...complete(), hairColour: conflicted() })).missing).toEqual(['hairColour']);
  });

  it('everything needed, and a suggestion or a conflict elsewhere, is a proposal to review', () => {
    expect(readinessOf(rows({ ...complete(), skin: suggestion('흰 피부') }))).toEqual({ readiness: 'toReview', missing: [] });
    expect(readinessOf(rows({ ...complete(), face: conflicted() })).readiness).toBe('toReview');
    const list: FactRow[] = [factRow('marks', 'states.s.marks[0]', suggestion('점'))];
    expect(readinessOf(rows(complete()), list).readiness).toBe('toReview');
    expect(readinessOf(rows(complete()), [factRow('marks', 'm', design('점'))]).readiness).toBe('ready');
  });

  it('everything needed and nothing waiting is ready to draw', () => {
    expect(readinessOf(rows(complete()))).toEqual({ readiness: 'ready', missing: [] });
    expect(readinessOf(rows({ ...complete(), skin: design('흰 피부') }))).toEqual({ readiness: 'ready', missing: [] });
  });
});

describe('a version of a person', () => {
  const record = (given: Partial<Step3PageRecord> = {}) =>
    page(person('chr_hayun', { ko: '하윤', en: 'Hayun' }, [ageState('st_now', 'teenager', complete()), ageState('st_child', 'young_child')], {
      shared: { eyes: design('짙은 갈색 눈') },
    }), given);

  it('reads its rows in the order of section 5.5, each at its place', () => {
    const view = versionView(record().content!.states![0], record());
    expect(view.rows.map((r) => r.field)).toEqual([...LOOK_FIELDS]);
    expect(view.rows.map((r) => r.where)).toEqual(LOOK_FIELDS.map((f) => `states.st_now.${f}`));
    expect(view.part).toBe('state_st_now');
    expect(view.readiness).toBe('ready');
  });

  it('takes shared traits where it has none of its own', () => {
    const view = versionView(record().content!.states![1], record());
    expect(view.rows.find((r) => r.field === 'eyes')).toMatchObject({ kind: 'shared', where: 'states.st_child.eyes' });
    expect(view.readiness).toBe('needsInformation');
    expect(view.missing).toEqual(['apparentAge', 'hairColour', 'hairStyle', 'build', 'outfit']);
  });

  it('lists each mark and accessory as its own row, by its place in the list', () => {
    const state = ageState('st_now', 'teenager', { ...complete(), marks: [design('왼쪽 뺨의 점'), suggestion('흉터')], accessories: [design('머리핀')] });
    const view = versionView(state, record());
    expect(view.lists.map((r) => [r.field, r.where, r.kind])).toEqual([
      ['marks', 'states.st_now.marks[0]', 'design'],
      ['marks', 'states.st_now.marks[1]', 'suggestion'],
      ['accessories', 'states.st_now.accessories[0]', 'design'],
    ]);
    expect(view.readiness).toBe('toReview');
    expect(versionView(ageState('s', null, { marks: 'not a list' as never }), record()).lists).toEqual([]);
  });

  it('says whether it is approved, changed since, or not approved, and whether it can be approved now', () => {
    const state = record().content!.states![0];
    expect(versionView(state, record())).toMatchObject({ approval: 'notApproved', canApprove: true });
    expect(versionView(state, record({ approvedParts: ['state_st_now'], waiting: ['state_st_now'] }))).toMatchObject({ approval: 'changedSinceApproval', canApprove: true });
    expect(versionView(state, record({ approvedParts: ['state_st_now'], waiting: [], pendingVersion: null }))).toMatchObject({ approval: 'approved', canApprove: false });
    expect(versionView(state, record({ waiting: ['state_st_now'], pendingVersion: null })).canApprove).toBe(false);
    expect(versionView(state, record({ waiting: ['state_st_child'] })).canApprove).toBe(false);
    expect(approvalOf('state_x', { approvedParts: [], waiting: ['state_x'] })).toBe('notApproved');
    expect(statePart('st_now')).toBe('state_st_now');
  });
});

describe('what "Approve this version" names (M1-3 RECORD_FIRST)', () => {
  const record = (given: Partial<Step3PageRecord> = {}) =>
    page(person('chr_a', { ko: 'a' }, [ageState('st_now', 'teenager', complete())]), given);
  const view = (r: Step3PageRecord) => versionView(r.content!.states![0], r);

  it("with the person's own part while it was never approved, and says so", () => {
    const r = record();
    expect(approvalNames(view(r), r)).toEqual({ named: ['record', 'state_st_now'], withPerson: true });
  });

  it('the version alone once the person was approved, even when its own part waits again', () => {
    for (const given of [{ approvedParts: ['record'], waiting: ['state_st_now'] }, { approvedParts: ['record'], waiting: ['record', 'state_st_now'] }]) {
      const r = record(given);
      expect(approvalNames(view(r), r)).toEqual({ named: ['state_st_now'], withPerson: false });
    }
  });

  it("the version alone when the person's own part does not wait", () => {
    const r = record({ approvedParts: [], waiting: ['state_st_now'] });
    expect(approvalNames(view(r), r)).toEqual({ named: ['state_st_now'], withPerson: false });
  });
});

describe('one card per person', () => {
  it('shows persons only, each with its versions; the card reads as its least ready version', () => {
    const hayun = page(person('chr_hayun', { ko: '하윤' }, [ageState('st_now', 'teenager', complete()), ageState('st_child', 'young_child')]));
    const mira = page(person('chr_mira', { ko: '미라' }, [ageState('st_now', 'middle_aged', { ...complete(), skin: suggestion('x') })]));
    const ready = page(person('chr_ready', { ko: '도겸' }, [ageState('st_now', 'young_adult', complete())]));
    const crowd = page({ ...person('grp_1', { ko: '군중' }, []), kind: 'group' });
    const prop = page({ ...person('itm_1', { ko: '지도' }, []), kind: 'prop' });
    const broken = { ...page(person('chr_x', { ko: 'x' }, [])), readable: false, content: null };
    const unreadableWithContent = { ...page(person('chr_y', { ko: 'y' }, [])), readable: false };
    const views = personViews([hayun, mira, ready, crowd, prop, broken, unreadableWithContent]);
    expect(views.map((v) => v.record.recordKey)).toEqual(['chr_hayun', 'chr_mira', 'chr_ready']);
    expect(views.map((v) => v.readiness)).toEqual(['needsInformation', 'toReview', 'ready']);
    expect(views[0].versions.map((v) => v.readiness)).toEqual(['ready', 'needsInformation']);
    const creature = page({ ...person('chr_c', { ko: 'c' }, [ageState('s', null, complete())]), kind: 'creature' });
    const unnamed = page({ ...person('chr_p', { ko: 'p' }, [ageState('s', null, complete())]), kind: 'placeholder' });
    expect(personViews([creature, unnamed]).map((v) => v.readiness)).toEqual(['ready', 'ready']);
  });

  it('a person with no version needs information', () => {
    expect(personViews([page(person('chr_a', { ko: '엘리엇' }, []))])[0].readiness).toBe('needsInformation');
  });

  it("says when the person's own part waits", () => {
    const record = page(person('chr_a', { ko: 'a' }, []));
    expect(personViews([record])[0].recordWaits).toBe(true);
    expect(personViews([{ ...record, waiting: [] }])[0].recordWaits).toBe(false);
  });

  it('lists what is the same at every age once, on the person', () => {
    const record = page(person('chr_a', { ko: 'a' }, [], { shared: { eyes: design('갈색 눈'), skin: suggestion('흰 피부'), marks: [design('점')] } }));
    // C4: the gender row comes first and is always there, so it can be chosen before anything is stated.
    // World builder (W6): the height row follows it, always there too.
    expect(sharedRows(record).map((r) => [r.where, r.kind])).toEqual([
      ['shared.gender', 'notStated'],
      ['shared.height', 'notStated'],
      ['shared.eyes', 'design'],
      ['shared.skin', 'suggestion'],
      ['shared.marks[0]', 'design'],
    ]);
    expect(sharedRows({ ...record, content: { ...record.content!, shared: undefined } }).map((r) => [r.where, r.kind])).toEqual([
      ['shared.gender', 'notStated'],
      ['shared.height', 'notStated'],
    ]);
  });
});

describe('words and values', () => {
  it('a text in the page language, else the other one, never a key', () => {
    expect(textIn({ ko: '하윤', en: 'Hayun' }, 'ko')).toBe('하윤');
    expect(textIn({ ko: '하윤', en: 'Hayun' }, 'en')).toBe('Hayun');
    expect(textIn({ en: ' Hayun ' }, 'ko')).toBe('Hayun');
    expect(textIn({ ko: '하윤' }, 'en')).toBe('하윤');
    expect(textIn({}, 'en')).toBe('');
    expect(textIn(null, 'ko')).toBe('');
    expect(textIn({ ko: '하윤' }, 'ja')).toBe('하윤');
  });

  it('versions of one name are numbered by their place; a name that does not repeat is left as it is', () => {
    expect(numberedNames(['10대', '어린아이', '10대', '10대'])).toEqual(['10대 (1)', '어린아이', '10대 (2)', '10대 (3)']);
    expect(numberedNames(['a', 'b'])).toEqual(['a', 'b']);
    expect(numberedNames([])).toEqual([]);
  });

  it('a typed value is kept in the language it was typed in; a blank one is nothing', () => {
    expect(typedText('  교복 ', 'ko')).toEqual({ ko: '교복' });
    expect(typedText('uniform', 'en')).toEqual({ en: 'uniform' });
    expect(typedText('uniform', 'ja')).toEqual({ en: 'uniform' });
    expect(typedText('   ', 'ko')).toBeNull();
  });

  it("a person's name in the page language", () => {
    expect(personName(page(person('chr_a', { ko: '하윤', en: 'Hayun' }, [])), 'en')).toBe('Hayun');
    expect(personName({ ...page(person('chr_a', { ko: '하윤' }, [])), content: null }, 'ko')).toBe('');
  });
});

describe('what each button sends', () => {
  const row = factRow('outfit', 'states.st_now.outfit', suggestion('교복'));

  it('only the PD\'s own operations, at the row\'s place', () => {
    expect(rowOps.decide(row, { ko: '체육복' })).toEqual({ op: 'design', where: 'states.st_now.outfit', text: { ko: '체육복' } });
    expect(rowOps.accept(row)).toEqual({ op: 'accept', where: 'states.st_now.outfit' });
    expect(rowOps.edit(row, { ko: '체육복' })).toEqual({ op: 'accept', where: 'states.st_now.outfit', text: { ko: '체육복' } });
    expect(rowOps.reject(row)).toEqual({ op: 'reject', where: 'states.st_now.outfit' });
    expect(rowOps.differ(row, { ko: '은발' }, '시리즈')).toEqual({ op: 'override', where: 'states.st_now.outfit', text: { ko: '은발' }, reason: '시리즈' });
    expect(rowOps.choose(row, { ko: '검은 머리' })).toEqual({ op: 'choose', where: 'states.st_now.outfit', text: { ko: '검은 머리' } });
    expect(rowOps.add('marks', 'states.st_now', { ko: '점' })).toEqual({ op: 'design', where: 'states.st_now.marks[+]', text: { ko: '점' } });
  });

  it('a story fact is never edited in place; each kind of row offers its own buttons', () => {
    const of = (f: Step3Fact | undefined, shared?: Step3Fact) => rowActions(factRow('outfit', 'w', f, shared));
    expect(of(suggestion('x'))).toEqual(['accept', 'edit', 'reject']);
    expect(of(undefined)).toEqual(['decide']);
    expect(of(undefined, design('x'))).toEqual(['decide']);
    expect(of(design('x'))).toEqual(['change']);
    expect(of(storyFact({ ko: 'x' }, 'x'))).toEqual(['differ']);
    expect(of(conflicted())).toEqual(['choose']);
    expect(of({ ...storyFact({ ko: 'x' }, 'x'), override: { text: { ko: 'y' }, by: 'owner:u1', at: 'x', reason: 'r' } })).toEqual([]);
  });

  it("accepting all of a version's suggestions accepts those of that version only", () => {
    const record = page(person('chr_a', { ko: 'a' }, [
      ageState('st_now', 'teenager', { ...complete(), skin: suggestion('흰 피부'), marks: [suggestion('점'), design('흉터')] }),
      ageState('st_child', 'young_child', { skin: suggestion('x') }),
    ]));
    const view = versionView(record.content!.states![0], record);
    expect(acceptAllOps(view)).toEqual([
      { op: 'accept', where: 'states.st_now.skin' },
      { op: 'accept', where: 'states.st_now.marks[0]' },
    ]);
    expect(acceptAllOps(versionView(ageState('s', null, complete()), record))).toEqual([]);
  });
});

describe('questions', () => {
  const hayun = page(person('chr_hayun', { ko: '하윤' }, [ageState('st_now', 'teenager'), ageState('st_child', 'young_child')]));
  const question = {
    name: '하윤', type: 'CHARACTER', role: 'main', from: 'glossary',
    ids: [
      { id: 'C_HAYUN_CHILD', ageCategory: 'young_child', why: 'SAME_ID_OTHER_NAME', candidates: [
        { recordKey: 'chr_hayun', stateKey: 'st_child', why: 'same_name' },
        { recordKey: 'chr_gone', stateKey: null, why: 'same_name' },
      ] },
      { id: 'C_HAYUN_TEEN', ageCategory: null, why: 'AGE_NO_STATE', candidates: [{ recordKey: 'chr_hayun', stateKey: null, why: 'same_name' }] },
      { id: 'C_HAYUN_X', ageCategory: null, why: 'NO_MATCH', candidates: [{ recordKey: 'chr_hayun', stateKey: 'st_missing', why: 'same_name' }] },
    ],
  };

  it('one offer per ID, with the persons it may be that this page has, and the version each is', () => {
    const offers = questionOffers([question], [hayun]);
    expect(offers.map((o) => o.id)).toEqual(['C_HAYUN_CHILD', 'C_HAYUN_TEEN', 'C_HAYUN_X']);
    expect(offers[0].ageCategory).toBe('young_child');
    expect(offers[0].candidates).toHaveLength(1);
    expect(offers[0].candidates[0].record).toBe(hayun);
    expect(offers[0].candidates[0].state?.stateKey).toBe('st_child');
    expect(offers[1].candidates[0]).toMatchObject({ stateKey: null, state: null });
    expect(offers[2].candidates[0]).toMatchObject({ stateKey: 'st_missing', state: null });
    expect(offers[0].question).toBe(question);
    expect(questionOffers([], [hayun])).toEqual([]);
  });
});

describe('world builder: the approved height (W6)', () => {
  it('a height is centimetres, the same in both languages, and nothing else', () => {
    expect(heightText('158')).toEqual({ ko: '158 cm', en: '158 cm' });
    expect(heightText(' 15,5 ')).toEqual({ ko: '15.5 cm', en: '15.5 cm' });
    for (const bad of ['', 'tall', '0', '-3', '1000']) expect(heightText(bad)).toBeNull();
    // review Low: a height in metres ("1.58") is never read as 1.6 cm; a whole small number stays centimetres
    for (const metres of ['1.58', '1,9', '0.5']) {
      expect(heightText(metres)).toBeNull();
      expect(heightLooksLikeMetres(metres)).toBe(true);
    }
    expect(heightText('12')).toEqual({ ko: '12 cm', en: '12 cm' });
    expect(heightLooksLikeMetres('158')).toBe(false);
  });

  it('a transformation version is always offered its own height; another version only shows one it has', () => {
    const tiny = { ...ageState('st_tiny', null), kind: 'transformation' as const };
    const record = page(person('chr_a', { ko: 'a' }, [tiny], { shared: { height: design('158 cm') } }));
    const view = versionView(tiny, record);
    expect(view.rows.find((r) => r.field === HEIGHT_FIELD)?.kind).toBe('shared');
    const own = { ...tiny, appearance: { height: design('12 cm') } };
    expect(versionView(own, page(person('chr_a', { ko: 'a' }, [own]))).rows.find((r) => r.field === HEIGHT_FIELD)?.kind).toBe('design');
    const plain = ageState('st_age', 'child');
    expect(versionView(plain, page(person('chr_a', { ko: 'a' }, [plain]))).rows.some((r) => r.field === HEIGHT_FIELD)).toBe(false);
  });
});

describe('CC-5: outfits of an age (D-CC-1)', () => {
  const outfit = (appearance: Step3Record['shared'] = {}, modifies = 'st_now') => ({
    stateKey: 'out_1',
    kind: 'outfit' as const,
    label: { ko: '비옷' },
    ageCategory: null,
    modifies,
    appearance: appearance ?? {},
    appliesTo: 'ids',
    sheet: null,
  });
  const ofAge = (age: Step3Record['shared'], own: Step3Record['shared'] = {}, shared: Step3Record['shared'] = {}) =>
    page(person('chr_a', { ko: '하윤' }, [ageState('st_now', 'teenager', age ?? {}), outfit(own)], { shared }));
  const rowOf = (view: ReturnType<typeof versionView>, field: string) => view.rows.find((r) => r.field === field)!;

  it('the required fields are the one list the server reads, with no second copy on the page', () => {
    expect([...REQUIRED_FIELDS]).toEqual(required.required);
    const source = fs.readFileSync(path.join(process.cwd(), 'src/components/Mithril/Rc3Script/utils/step3Records.ts'), 'utf8');
    expect(source).toContain("from '../../../../../mithril-backend/app/core/rc3_step3_required_fields.json'");
    expect(source).toContain('new Set(required.required as LookField[])');
    expect(source).not.toContain("'apparentAge',\n  'hairColour'");
  });

  it('with the switch an outfit takes what it does not say from its age, then from the shared traits', () => {
    const record = ofAge({ ...complete(), eyes: undefined as never }, { outfit: design('노란 비옷') }, { eyes: design('갈색 눈') });
    const view = versionView(record.content!.states![1], record, { outfits: true });
    expect(rowOf(view, 'hairStyle')).toMatchObject({ kind: 'fromAge', counts: true, value: { ko: '긴 생머리' } });
    expect(rowOf(view, 'hairColour')).toMatchObject({ kind: 'fromAge', counts: true });
    expect(rowOf(view, 'eyes')).toMatchObject({ kind: 'shared', counts: true, value: { ko: '갈색 눈' } });
    expect(rowOf(view, 'outfit')).toMatchObject({ kind: 'design', counts: true, value: { ko: '노란 비옷' } });
    expect(view.readiness).toBe('ready');
    expect(view.age?.stateKey).toBe('st_now');
  });

  it("an age's suggestion or disagreement does not count for its outfit, and the shared trait is not read past it", () => {
    const record = ofAge({ ...complete(), eyes: suggestion('갈색 눈'), build: conflicted() }, { outfit: design('비옷') }, {
      eyes: design('검은 눈'),
      build: design('보통'),
    });
    const view = versionView(record.content!.states![1], record, { outfits: true });
    expect(rowOf(view, 'eyes')).toMatchObject({ kind: 'notStated', counts: false });
    expect(rowOf(view, 'build')).toMatchObject({ kind: 'notStated', counts: false });
    expect(view.missing).toEqual(['eyes', 'build']);
    expect(rowActions(rowOf(versionView(ofAge(complete()).content!.states![1], ofAge(complete()), { outfits: true }), 'eyes'))).toEqual(['decide']);
  });

  it("an age's not-known fact reads the shared trait for its outfit", () => {
    const record = ofAge({ ...complete(), eyes: unknown() }, {}, { eyes: design('갈색 눈') });
    expect(rowOf(versionView(record.content!.states![1], record, { outfits: true }), 'eyes')).toMatchObject({ kind: 'shared', counts: true });
  });

  it('review H-1: an outfit that takes a required field from an age with changes waiting is approved after its age', () => {
    const base = ofAge(complete(), { outfit: design('비옷') });
    const at = (waiting: string[]) => versionView(base.content!.states![1], { ...base, waiting }, { outfits: true });
    expect(at(['state_out_1', 'state_st_now']).ageFirst).toBe(true);
    expect(at(['state_out_1']).ageFirst).toBe(false);
    // an outfit that says every required field itself does not wait for its age
    const own = ofAge(complete(), complete());
    expect(versionView(own.content!.states![1], { ...own, waiting: ['state_out_1', 'state_st_now'] }, { outfits: true }).ageFirst).toBe(false);
    // off, and for an age: never
    expect(versionView(base.content!.states![1], { ...base, waiting: ['state_out_1', 'state_st_now'] }).ageFirst).toBe(false);
    expect(versionView(base.content!.states![0], { ...base, waiting: ['state_st_now'] }, { outfits: true }).ageFirst).toBe(false);
  });

  it("spot-check: a version that takes a required field from shared traits with changes waiting waits for the person's approval", () => {
    const withShared = page(person('chr_a', { ko: '하윤' }, [ageState('st_now', 'teenager', { ...complete(), eyes: undefined as never })],
      { shared: { eyes: design('갈색 눈') } }));
    const at = (approvedParts: string[], waiting: string[], outfits = true) =>
      versionView(withShared.content!.states![0], { ...withShared, approvedParts, waiting }, { outfits }).personFirst;
    expect(at(['record'], ['record', 'state_st_now'])).toBe(true);
    expect(at(['record'], ['state_st_now'])).toBe(false); // the shared traits are as approved
    expect(at([], ['record', 'state_st_now'])).toBe(false); // never approved: approved together with the version
    expect(at(['record'], ['record', 'state_st_now'], false)).toBe(false); // off
    const own = ofAge(complete());
    expect(versionView(own.content!.states![0], { ...own, approvedParts: ['record'], waiting: ['record', 'state_st_now'] },
      { outfits: true }).personFirst).toBe(false); // says everything itself
  });

  it('off, an outfit reads only its own facts and the shared traits, as before', () => {
    const record = ofAge(complete(), { outfit: design('비옷') });
    const view = versionView(record.content!.states![1], record);
    expect(rowOf(view, 'hairStyle')).toMatchObject({ kind: 'notStated', counts: false });
    expect(view.age).toBeNull();
    expect(personViews([record])[0].versions[1].age).toBeNull();
    expect(personViews([record], { outfits: true })[0].versions[1].age?.stateKey).toBe('st_now');
  });

  it('an age has no age of its own, and an outfit of no age it names has none', () => {
    const record = ofAge(complete());
    expect(ageOf(record.content!.states![0], record)).toBeNull();
    const lost = page(person('chr_a', { ko: 'a' }, [ageState('st_now', null), outfit({}, 'st_gone')]));
    expect(ageOf(lost.content!.states![1], lost)).toBeNull();
    const ofOutfit = page(person('chr_a', { ko: 'a' }, [ageState('st_now', null), outfit({}), { ...outfit({}, 'out_1'), stateKey: 'out_2' }]));
    expect(ageOf(ofOutfit.content!.states![2], ofOutfit)).toBeNull();
    // an age that names another age is still no outfit of it
    const twoAges = page(person('chr_a', { ko: 'a' }, [ageState('st_now', null), { ...ageState('st_old', 'adult'), modifies: 'st_now' }]));
    expect(ageOf(twoAges.content!.states![1], twoAges)).toBeNull();
  });

  it("an outfit's own not-known fact is no value of its own: it takes its age's", () => {
    const record = ofAge(complete(), { hairStyle: unknown() });
    expect(rowOf(versionView(record.content!.states![1], record, { outfits: true }), 'hairStyle')).toMatchObject({
      kind: 'fromAge',
      counts: true,
      value: { ko: '긴 생머리' },
    });
  });

  it('adding an outfit sends its age, its name and what is worn, and never a key', () => {
    const age = ageState('st_now', 'teenager');
    expect(addOutfitOp(age, { ko: '비옷' }, { ko: '노란 비옷' })).toEqual({ op: 'addState', kind: 'outfit', modifies: 'st_now', label: { ko: '비옷' }, outfit: { ko: '노란 비옷' } });
    expect(addOutfitOp(age, { en: 'pyjamas' }, null)).toEqual({ op: 'addState', kind: 'outfit', modifies: 'st_now', label: { en: 'pyjamas' } });
  });
});
