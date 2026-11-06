/* eslint-disable mithril/no-raw-hangul -- Korean fixtures standing in for PD input and glossary text, not UI copy */
import { describe, expect, it } from 'vitest';

import { FLAG_SHARE, hangulShare, providerTextCheck, sheetPromptCheck } from './language';
import type { Rc3SheetRow } from './sheets';

// The same cases as mithril-backend/tests/test_rc3_language_core.py: the two sides must agree.
describe('hangulShare / providerTextCheck (twin of the backend check, #1010 D5)', () => {
  it('pure English is 0, pure Korean is 1, mixed is in between', () => {
    expect(hangulShare('A knight draws a sword in the hall.')).toBe(0);
    expect(hangulShare('기사가 홀에서 검을 뽑는다')).toBe(1);
    expect(hangulShare('knight 기사')).toBe(2 / 8);
  });

  it('empty text and text with no letters are 0', () => {
    expect(hangulShare('')).toBe(0);
    expect(hangulShare('12 ... !!')).toBe(0);
  });

  it('quoted dialogue is excluded', () => {
    expect(hangulShare('She whispers "안녕하세요, 엘리사" and turns away.')).toBe(0);
    expect(hangulShare('He says “안녕” softly')).toBe(0);
    expect(hangulShare('The sign reads 「출입금지」 on the door')).toBe(0);
  });

  it('names are excluded, longest first', () => {
    expect(hangulShare('엘리사 stands beside 카이 in the hall')).toBeGreaterThan(0);
    expect(hangulShare('엘리사 stands beside 카이 in the hall', ['엘리사', '카이'])).toBe(0);
    expect(hangulShare('엘리사 waves', ['엘리', '엘리사'])).toBe(0);
  });

  it('flags only above the 0.05 boundary', () => {
    expect(providerTextCheck('가'.repeat(5) + 'a'.repeat(95))).toEqual({ hangulShare: FLAG_SHARE, flagged: false });
    expect(providerTextCheck('가'.repeat(6) + 'a'.repeat(94)).flagged).toBe(true);
    expect(providerTextCheck('기사가 검을 뽑는다')).toEqual({ hangulShare: 1, flagged: true });
  });
});

describe('sheetPromptCheck', () => {
  const row = (extra: Partial<Rc3SheetRow> = {}) =>
    ({
      kind: 'character',
      id: 'C_ELISA',
      label: '엘리사 오베른',
      docId: 'p1',
      prompt: null,
      promptBasis: null,
      ...extra,
    }) as unknown as Rc3SheetRow;

  it('measures the default prompt when the PD has not edited, leaving the name out', () => {
    const english = () => 'Character reference sheet for 엘리사 오베른, silver hair, blue eyes.';
    expect(sheetPromptCheck(row(), english)?.flagged).toBe(false);
    const korean = () => 'Character reference sheet. 은빛 머리카락과 푸른 눈을 가진 소녀.';
    expect(sheetPromptCheck(row(), korean)?.flagged).toBe(true);
  });

  it('measures the stored edit, not the default, once the PD edited', () => {
    const edited = row({ prompt: '은빛 머리카락의 소녀', promptBasis: 'desc' });
    expect(sheetPromptCheck(edited, () => 'All English default.')?.flagged).toBe(true);
    const fixed = row({ prompt: 'A girl with silver hair.', promptBasis: 'desc' });
    expect(sheetPromptCheck(fixed, () => '기본 한국어')?.flagged).toBe(false);
  });

  it('says nothing for a row with no entry or an empty prompt', () => {
    expect(sheetPromptCheck(row({ docId: null }), () => 'x')).toBeUndefined();
    expect(sheetPromptCheck(row(), () => '  ')).toBeUndefined();
  });
});
