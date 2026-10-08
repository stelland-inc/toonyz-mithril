import { describe, it, expect } from 'vitest';
import { characterBaseKey, matchSheetsForPrompt, missingCharacterSheets } from './sheetMatching';

const sheet = (id: string, name = id) => ({ id, name });

describe('characterBaseKey', () => {
  it('drops state tags and keeps the character name', () => {
    expect(characterBaseKey('C_설용호_ADULT_BEFORE_REGRESSION')).toBe('설용호');
    expect(characterBaseKey('C_설용호_YOUNG_ADULT_AFTER_REGRESSION')).toBe('설용호');
    expect(characterBaseKey('C_SEOLYONGHO_BEFORE_ADULT')).toBe('SEOLYONGHO');
    expect(characterBaseKey('C_WICHEOLYONG_CONST_ADULT')).toBe('WICHEOLYONG');
    expect(characterBaseKey('C_멸망을_노래하는_고룡_부활')).toBe('멸망을_노래하는_고룡_부활');
  });
  it('ignores items and backgrounds', () => {
    expect(characterBaseKey('I_진홍빛_바위_심장')).toBeNull();
    expect(characterBaseKey('B_신전')).toBeNull();
  });
});

describe('matchSheetsForPrompt', () => {
  const youngSheet = sheet('C_설용호_YOUNG_ADULT_AFTER_REGRESSION');
  const item = sheet('I_진홍빛_바위_심장');
  const woodSword = sheet('I_훈련용_목검_S급');
  const woodSpear = sheet('I_훈련용_나무_창_S급');

  it('still matches exact tokens', () => {
    expect(matchSheetsForPrompt('Close-up of C_설용호_YOUNG_ADULT_AFTER_REGRESSION smiling', [youngSheet, item])).toEqual([youngSheet]);
  });
  it('matches another state of the same character by base name', () => {
    expect(matchSheetsForPrompt('C_설용호_ADULT_BEFORE_REGRESSION screams', [youngSheet, item])).toEqual([youngSheet]);
  });
  it('prefers the exact variant and does not add a second sheet for the same character', () => {
    const adult = sheet('C_설용호_ADULT_BEFORE_REGRESSION');
    expect(matchSheetsForPrompt('C_설용호_ADULT_BEFORE_REGRESSION screams', [youngSheet, adult])).toEqual([adult]);
  });
  it('keeps items exact: a shared first word does not pull in other items', () => {
    expect(matchSheetsForPrompt('he holds I_훈련용_목검_S급', [woodSword, woodSpear])).toEqual([woodSword]);
  });
});

describe('missingCharacterSheets', () => {
  it('lists character tokens without any sheet', () => {
    const missing = missingCharacterSheets(
      ['C_설용호_ADULT_BEFORE_REGRESSION and C_신지현_YOUNG_ADULT meet', 'C_신지현_TEEN smiles'],
      [sheet('C_설용호_YOUNG_ADULT_AFTER_REGRESSION')],
    );
    expect(missing).toEqual(['C_신지현_YOUNG_ADULT']);
  });
});
