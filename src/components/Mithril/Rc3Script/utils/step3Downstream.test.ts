/* eslint-disable mithril/no-raw-hangul -- Korean values stand in for record data (synthetic cast), not UI copy */
import { describe, expect, it } from 'vitest';
import type { PicturePin, PinCrops } from '@/lib/rc4/picturePins';
import { FakeStep3Store, ageState, fact, person } from './step3RecordsFake.testkit';
import { personViews, type PersonView } from './step3Records';
import { approvalWaits, approvedLookCount, lookTodos, newerApprovedVersion, sheetOfOtherVersion } from './step3Downstream';

/** CC-14: which approved looks still need the writer, and when a sheet was drawn from an older approved version. */

const design = (ko: string) => fact('design', { ko }, { by: 'owner:u1' });
const look = () => ({
  apparentAge: design('20세'), hairColour: design('검은 머리'), hairStyle: design('짧은 머리'),
  eyes: design('검은 눈'), build: design('보통 체형'), outfit: design('코트'),
});

function people(approved = true): { store: FakeStep3Store; views: PersonView[] } {
  const store = new FakeStep3Store('u1');
  store.add(
    person('chr_mira', { ko: '미라', en: 'Mira' }, [ageState('st_child', 'child', look(), 'card_c'), ageState('st_adult', 'adult', look(), 'card_a')]),
    { approved }
  );
  store.add(person('chr_noa', { ko: '노아', en: 'Noa' }, [ageState('st_now', 'adult', look(), null)]), { approved });
  return { store, views: personViews([store.pageRecord('chr_mira'), store.pageRecord('chr_noa')]) };
}

const pictures: Record<string, string> = { card_c: 'https://cdn/c.png', card_a: 'https://cdn/a.png' };
const pictureOf = (cardId: string) => pictures[cardId] ?? null;
const pin = (stateKey: string, imageRef: string, crops?: PinCrops, version = 1): PicturePin => ({
  recordKey: 'chr_mira', stateKey, version, cardId: 'x', imageRef, crops,
});
const decided = (status: 'approved' | 'rejected' | 'whole', usable = true): PinCrops => ({
  cut: { cutId: 'k1', imageRef: 'i', refs: {} },
  decision: { status, cutId: status === 'whole' ? null : 'k1', imageRef: 'i', refs: {} },
  usable,
});
const brief = (todos: ReturnType<typeof lookTodos>) => todos.map((t) => `${t.person.record.recordKey}/${t.view.state.stateKey}:${t.need}`);

describe('lookTodos', () => {
  it('with pins off nothing is listed', () => {
    expect(brief(lookTodos(people().views, null, pictureOf, true))).toEqual([]);
  });

  it('every approved look without a current pin needs its picture, in the page order', () => {
    expect(brief(lookTodos(people().views, [], pictureOf, false))).toEqual([
      'chr_mira/st_child:picture', 'chr_mira/st_adult:picture', 'chr_noa/st_now:picture',
    ]);
  });

  it('a look not approved yet is not listed', () => {
    expect(brief(lookTodos(people(false).views, [], pictureOf, true))).toEqual([]);
  });

  it('a current pin is enough without crops; an old pin or another picture still needs the picture', () => {
    const pins = [pin('st_child', 'https://cdn/c.png'), pin('st_adult', 'https://cdn/old.png')];
    expect(brief(lookTodos(people().views, pins, pictureOf, false))).toEqual(['chr_mira/st_adult:picture', 'chr_noa/st_now:picture']);
    const old = [pin('st_child', 'https://cdn/c.png', undefined, 0)];
    expect(brief(lookTodos(people().views, old, pictureOf, false))[0]).toBe('chr_mira/st_child:picture');
  });

  it('with crops on, a pinned look needs approved crops or the whole picture', () => {
    const views = people().views;
    const at = (crops?: PinCrops) => brief(lookTodos(views, [pin('st_child', 'https://cdn/c.png', crops)], pictureOf, true))[0];
    expect(at(undefined)).toBe('chr_mira/st_child:crops');
    expect(at(decided('rejected'))).toBe('chr_mira/st_child:crops');
    expect(at(decided('approved', false))).toBe('chr_mira/st_child:crops');
    expect(at(decided('approved'))).toBe('chr_mira/st_adult:picture');
    expect(at(decided('whole'))).toBe('chr_mira/st_adult:picture');
    // A newer cut waits beside approved crops: a draw still uses the approved ones.
    const newCut: PinCrops = { ...decided('approved'), cut: { cutId: 'k2', imageRef: 'i', refs: {} } };
    expect(at(newCut)).toBe('chr_mira/st_adult:picture');
  });

  it('without a picture reader every linked look still needs its picture', () => {
    expect(brief(lookTodos(people().views, [pin('st_child', 'https://cdn/c.png')], undefined, false))[0]).toBe('chr_mira/st_child:picture');
  });
});

describe('approvedLookCount and approvalWaits', () => {
  it('counts the looks the page offers a picture for', () => {
    expect(approvedLookCount(people().views)).toBe(3);
    expect(approvedLookCount(people(false).views)).toBe(0);
    expect(approvedLookCount([])).toBe(0);
  });

  it('an approval waits for a person with a pending version, not for one fully approved', () => {
    expect(people().views.map(approvalWaits)).toEqual([false, false]);
    expect(people(false).views.map(approvalWaits)).toEqual([true, true]);
  });

  it("the person's own part waiting counts only with a pending version", () => {
    const [view] = people().views;
    expect(approvalWaits({ ...view, recordWaits: true })).toBe(false);
    expect(approvalWaits({ ...view, recordWaits: true, record: { ...view.record, pendingVersion: 2 } })).toBe(true);
  });
});

describe('newerApprovedVersion', () => {
  const records = [
    { recordKey: 'chr_a', readable: true, approvedVersion: 3 },
    { recordKey: 'chr_x', readable: false, approvedVersion: 9 },
    { recordKey: 'chr_n', readable: true, approvedVersion: null },
  ];
  const from = (recordKey: string, version: number | null) => ({ recordKey, version });

  it('says the version approved now when the picture was drawn from an older one', () => {
    expect(newerApprovedVersion(records, from('chr_a', 2))).toBe(3);
  });

  it('nothing for the same or a newer version, another record, an unreadable or unapproved record, or no source', () => {
    expect(newerApprovedVersion(records, from('chr_a', 3))).toBeNull();
    expect(newerApprovedVersion(records, from('chr_a', 4))).toBeNull();
    expect(newerApprovedVersion(records, from('chr_z', 1))).toBeNull();
    expect(newerApprovedVersion(records, from('chr_x', 1))).toBeNull();
    expect(newerApprovedVersion(records, from('chr_n', 1))).toBeNull();
    expect(newerApprovedVersion(records, from('chr_a', null))).toBeNull();
    expect(newerApprovedVersion(records, null)).toBeNull();
    expect(newerApprovedVersion(records, undefined)).toBeNull();
  });

  it('review L-5: a version that is not a whole number is never compared', () => {
    expect(newerApprovedVersion(records, from('chr_a', 1.5))).toBeNull();
    expect(newerApprovedVersion(records, from('chr_a', Number.NaN))).toBeNull();
    expect(newerApprovedVersion([{ recordKey: 'chr_a', readable: true, approvedVersion: 2.5 }], from('chr_a', 1))).toBeNull();
  });
});

describe('a version and its sheet (G2)', () => {
  const short = { ...ageState('st_short', null, {}, null), kind: 'condition' as const, modifies: 'st_adult', label: { ko: '짧은 머리', en: 'Short hair' } };
  const withVersion = (sheet: string | null = null) => {
    const store = new FakeStep3Store('u1');
    store.add(
      person('chr_mira', { ko: '미라', en: 'Mira' }, [
        ageState('st_adult', 'adult', look(), 'card_a'),
        { ...short, sheet: sheet ? { cardId: sheet } : null },
      ]),
      { approved: true }
    );
    return [store.pageRecord('chr_mira')];
  };
  const cast = (...stateKeys: string[]) => ({ scenes: [{ sceneId: 'SC1', number: 1, cast: [{ recordKey: 'chr_mira', stateKeys }] }] });
  const from = (stateKey: string | null, recordKey = 'chr_mira') => ({ recordKey, stateKey });

  it('takes the picture of the age it changes', () => {
    const views = personViews(withVersion());
    const pins = [pin('st_adult', pictures.card_a), pin('st_short', pictures.card_a)];
    expect(brief(lookTodos(views, pins, pictureOf, false))).toEqual([]);
  });

  it('flags a picture of another version than the episode uses', () => {
    const found = sheetOfOtherVersion(withVersion(), cast('st_short'), 'card_a', from('st_adult'));
    expect([found?.used.stateKey, found?.drawn?.stateKey]).toEqual(['st_short', 'st_adult']);
    expect(sheetOfOtherVersion(withVersion(), cast('st_short'), 'card_a', null)).toMatchObject({ used: { stateKey: 'st_short' }, drawn: null });
    expect(sheetOfOtherVersion(withVersion(), cast('st_adult'), 'card_a', from('st_short'))?.used.stateKey).toBe('st_adult');
  });

  it('says nothing for the version the episode uses, another card, or a person not in it', () => {
    expect(sheetOfOtherVersion(withVersion(), cast('st_short'), 'card_a', from('st_short'))).toBeNull();
    expect(sheetOfOtherVersion(withVersion(), cast('st_adult', 'st_short'), 'card_a', from('st_adult'))).toBeNull();
    expect(sheetOfOtherVersion(withVersion(), cast('st_adult'), 'card_a', null)).toBeNull();
    expect(sheetOfOtherVersion(withVersion('card_s'), cast('st_short'), 'card_a', from('st_adult'))).toBeNull();
    expect(sheetOfOtherVersion(withVersion(), cast(), 'card_a', from('st_adult'))).toBeNull();
    expect(sheetOfOtherVersion(withVersion(), null, 'card_a', from('st_adult'))).toBeNull();
  });
});
