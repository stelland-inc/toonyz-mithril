/* eslint-disable mithril/no-raw-hangul -- Korean fixtures standing in for PD input and glossary text, not UI copy */
import { describe, expect, it } from 'vitest';

import { FLAG_SHARE, hangulShare, providerTextCheck } from './language';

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
