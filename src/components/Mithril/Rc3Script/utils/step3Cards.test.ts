import { describe, expect, it } from 'vitest';

import { approvalPlan, cardOps, cardsByScriptId, drawOrder, openFields, readableQuote, versionOf, writtenText, type CharacterCard } from './step3Cards';
import { personViews } from './step3Records';
import { FakeStep3Store, ageState, fact, person, storyFact } from './step3RecordsFake.testkit';
import type { Step3RecordList } from './step3RecordsApi';

/** Owner decisions 2026-12-19: one card per person and version, filled in and approved before that person is drawn. */

const design = (en: string) => fact('design', { en }, { by: 'owner:u1' });
const look = {
  apparentAge: design('17'),
  hairColour: storyFact({ en: 'black' }, 'black hair'),
  hairStyle: design('long'),
  eyes: design('brown'),
  build: design('slim'),
  outfit: design('uniform'),
};

function listed(store: FakeStep3Store): Step3RecordList {
  return store.list() as unknown as Step3RecordList;
}

describe('cardsByScriptId', () => {
  it('finds the version each script ID stands for; an ID nobody has is left out', () => {
    const store = new FakeStep3Store();
    store.add(person('chr_a', { en: 'Ana' }, [ageState('st_kid', 'pre_teen'), ageState('st_now', 'young_adult', look)]), { approved: true });
    store.uses = { chr_a: { st_kid: ['A_KID'], st_now: ['A_NOW', 'A_NOW_2'] }, chr_gone: { st_x: ['X'] } };
    const cards = cardsByScriptId(listed(store));
    expect([...cards.keys()]).toEqual(['A_KID', 'A_NOW', 'A_NOW_2']);
    expect(cards.get('A_NOW')?.view.state.stateKey).toBe('st_now');
    expect(cards.get('A_NOW')?.done).toBe(true);
    expect(openFields(cards.get('A_KID')!.view)).toEqual(['apparentAge', 'hairColour', 'hairStyle', 'eyes', 'build', 'outfit']);
  });

  it('a full card is done only once approved, and where nobody can approve, once it is full', () => {
    const store = new FakeStep3Store();
    store.add(person('chr_a', { en: 'Ana' }, [ageState('st_now', 'young_adult', look)]));
    store.uses = { chr_a: { st_now: ['A'] } };
    expect(cardsByScriptId(listed(store)).get('A')?.done).toBe(false);
    store.phase5 = false;
    expect(cardsByScriptId(listed(store)).get('A')?.done).toBe(true);
  });

  it('a story sentence names the person, never their script ID; an ID nobody has stays', () => {
    const store = new FakeStep3Store();
    store.add(person('chr_a', { en: 'Ana' }, [ageState('st_kid', 'pre_teen')]));
    store.uses = { chr_a: { st_kid: ['C_ANA_CHILD'] } };
    const cards = cardsByScriptId(listed(store));
    expect(readableQuote("C_ANA_CHILD's dress, seen by C_BEN", cards, 'en')).toBe("Ana's dress, seen by C_BEN");
  });

  it('an older server that does not say which version is used gives no cards', () => {
    const store = new FakeStep3Store();
    store.add(person('chr_a', { en: 'Ana' }, [ageState('st_now', 'young_adult', look)]));
    expect(cardsByScriptId(listed(store)).size).toBe(0);
    expect(cardsByScriptId(null).size).toBe(0);
  });
});

describe('approving a card', () => {
  it('takes every suggestion of the card first, then names the person and the version', () => {
    const store = new FakeStep3Store();
    store.add(person('chr_a', { en: 'Ana' }, [ageState('st_now', 'young_adult', { ...look, eyes: fact('suggested', { en: 'green' }) }), ageState('st_old', 'elderly')]));
    const record = store.pageRecord('chr_a');
    expect(cardOps(record, 'st_now')).toEqual([{ op: 'accept', where: 'states.st_now.eyes' }]);
    expect(approvalPlan(record, 'st_now')).toEqual(['record', 'state_st_now']);
    expect(approvalPlan(record, 'st_none')).toEqual([]);
  });
});

describe('a new version of the same person', () => {
  const view = (extra = {}) => personViews([{ ...new FakeStep3Store().add(person('chr_a', { en: 'Ana' }, [ageState('st_now', 'young_adult', { ...look, ...extra })]), { approved: true }).pageRecord('chr_a') }], { outfits: true })[0].versions[0];

  it('a haircut is a condition and other clothes are an outfit, each on the same age', () => {
    expect(versionOf(view(), [{ op: 'design', where: 'states.st_now.hairStyle', text: { en: 'short' } }], { en: 'After the haircut' })).toEqual({
      op: 'addState', kind: 'condition', modifies: 'st_now', label: { en: 'After the haircut' }, look: { hairStyle: { en: 'short' } },
    });
    expect(versionOf(view(), [{ op: 'design', where: 'states.st_now.outfit', text: { en: 'pyjamas' } }], { en: 'Night' })?.kind).toBe('outfit');
    expect(versionOf(view(), [{ op: 'design', where: 'states.st_now.marks[+]', text: { en: 'bandaged leg' } }], { en: 'Hurt' })).toMatchObject({ kind: 'condition', look: { marks: { en: 'bandaged leg' } } });
  });

  it('what is the same at every age, and a suggestion taken, belong on the card itself', () => {
    expect(versionOf(view(), [{ op: 'design', where: 'shared.gender', text: { en: 'female' } }], { en: 'x' })).toBeNull();
    expect(versionOf(view(), [{ op: 'accept', where: 'states.st_now.eyes' }], { en: 'x' })).toBeNull();
  });
});

describe('drawOrder', () => {
  it('draws each person oldest first, on their own line', () => {
    const card = (key: string, ageCategory: string) =>
      ({ person: { record: { recordKey: key } }, view: { state: { ageCategory } } }) as unknown as CharacterCard;
    const cards: Record<string, CharacterCard> = { kid: card('a', 'pre_teen'), now: card('a', 'young_adult'), old: card('a', 'elderly'), other: card('b', 'teenager') };
    expect(drawOrder(['kid', 'now', 'other', 'old', 'nobody'], (id) => cards[id])).toEqual([['old', 'now', 'kid'], ['other'], ['nobody']]);
  });
});

it('a typed value keeps the language it is written in', () => {
  expect(writtenText('  short hair ')).toEqual({ en: 'short hair' });
  expect(writtenText('\uC9E7\uC740 \uBA38\uB9AC')).toEqual({ ko: '\uC9E7\uC740 \uBA38\uB9AC' });
  expect(writtenText('  ')).toBeNull();
});
