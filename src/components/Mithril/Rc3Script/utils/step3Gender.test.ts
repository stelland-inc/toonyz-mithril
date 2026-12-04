/* eslint-disable mithril/no-raw-hangul -- Korean values stand in for record data and the stored gender texts, not UI copy */
import { describe, expect, it } from 'vitest';

import { GENDER_CHOICES, GENDER_FIELD, LOOK_FIELDS, REQUIRED_FIELDS, factRow, genderChoice, readinessOf, sharedRows, versionView } from './step3Records';
import { ageState, fact, person } from './step3RecordsFake.testkit';
import type { Step3PageRecord, Step3Record } from './step3RecordsApi';

/** Coordinator decision C4: the page's reading of a person's gender fact. */

const design = (text: { ko?: string; en?: string }) => fact('design', text, { by: 'owner:u1' });
const FEMALE = { ko: '여성', en: 'female' };
const MALE = { ko: '남성', en: 'male' };

function page(content: Step3Record): Step3PageRecord {
  return { recordKey: content.recordKey, readable: true, changeable: true, content, approvedVersion: null, pendingVersion: 1,
    decisions: 1, waiting: ['record'], approvedParts: [] };
}

describe('the gender fact on the page', () => {
  it('offers exactly the texts the server keeps (rc3_step3_records.GENDERS), in both languages', () => {
    expect(GENDER_FIELD).toBe('gender');
    expect(GENDER_CHOICES).toEqual([FEMALE, MALE]);
  });

  it('is not one of the look fields a drawing needs, and never makes a version less ready', () => {
    expect(LOOK_FIELDS).not.toContain('gender');
    expect((REQUIRED_FIELDS as ReadonlySet<string>).has('gender')).toBe(false);
    const row = factRow(GENDER_FIELD, 'shared.gender', undefined);
    expect(row).toMatchObject({ field: 'gender', required: false, kind: 'notStated', counts: false });
    expect(readinessOf([row]).readiness).toBe('ready');
  });

  it('is read on the person first, whatever origin it has', () => {
    const record = page(person('chr_a', { ko: 'a' }, [], { shared: { gender: design(MALE) } }));
    expect(sharedRows(record)[0]).toMatchObject({ field: 'gender', where: 'shared.gender', kind: 'design', value: MALE, counts: true });
  });

  it("is a row of a version only when the version has its own, which wins over the person's", () => {
    const without = page(person('chr_a', { ko: 'a' }, [ageState('st_now', 'teenager')], { shared: { gender: design(FEMALE) } }));
    expect(versionView(without.content!.states![0], without).rows.map((r) => r.field)).toEqual([...LOOK_FIELDS]);
    const own = page(person('chr_a', { ko: 'a' }, [ageState('st_now', 'teenager', { gender: design(MALE) })], { shared: { gender: design(FEMALE) } }));
    const rows = versionView(own.content!.states![0], own).rows;
    expect(rows.map((r) => r.field)).toEqual([...LOOK_FIELDS, 'gender']);
    expect(rows.at(-1)).toMatchObject({ where: 'states.st_now.gender', kind: 'design', value: MALE });
    const unknown = page(person('chr_a', { ko: 'a' }, [ageState('st_now', 'teenager', { gender: fact('unknown', null, { by: null, at: null }) })], { shared: { gender: design(FEMALE) } }));
    expect(versionView(unknown.content!.states![0], unknown).rows.at(-1)).toMatchObject({ where: 'states.st_now.gender', kind: 'shared', value: FEMALE });
  });

  it('finds the choice a text is by its English word, and none for anything else', () => {
    expect(genderChoice(FEMALE)).toEqual(FEMALE);
    expect(genderChoice({ en: 'male' })).toEqual(MALE);
    expect(genderChoice({ ko: '여성' })).toBeNull();
    expect(genderChoice({ en: 'woman' })).toBeNull();
    expect(genderChoice(null)).toBeNull();
    expect(genderChoice(undefined)).toBeNull();
  });
});
