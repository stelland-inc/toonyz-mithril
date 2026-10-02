import { describe, it, expect } from 'vitest';
import { shortDisplayName, humanizeIdTokens, formatDialogue } from './displayName';

describe('shortDisplayName', () => {
  it('cuts at the first colon', () => {
    expect(shortDisplayName("C_한세훈_PRESENT: The handsome but incompetent hunter who stole Seol Yong-ho'")).toBe('C_한세훈_PRESENT');
  });
  it('also handles a full-width colon and surrounding spaces', () => {
    expect(shortDisplayName('C_한세훈_PRESENT ：설명')).toBe('C_한세훈_PRESENT');
  });
  it('leaves names without a colon untouched', () => {
    expect(shortDisplayName('한세훈')).toBe('한세훈');
    expect(shortDisplayName('  한세훈  ')).toBe('한세훈');
  });
  it('never returns an empty label', () => {
    expect(shortDisplayName(': only description')).toBe(': only description');
    expect(shortDisplayName(undefined)).toBe('');
  });
});

describe('humanizeIdTokens', () => {
  it('turns ID tokens into readable names and drops state tags', () => {
    expect(humanizeIdTokens('A man, C_WICHEOLYONG_CONST_ADULT, smiles at [C_SEOLYONGHO_BEFORE_ADULT].')).toBe(
      'A man, Wicheolyong, smiles at Seolyongho.',
    );
    expect(humanizeIdTokens('C_한세훈_PRESENT 가 웃는다')).toBe('한세훈 가 웃는다');
  });
  it('leaves ordinary text alone', () => {
    expect(humanizeIdTokens('A_B is not an id, nor is CAR_PARK')).toBe('A_B is not an id, nor is CAR_PARK');
    expect(humanizeIdTokens('')).toBe('');
  });
});

describe('formatDialogue', () => {
  it('turns C_ID[emotion](line) into a readable speaker line', () => {
    expect(formatDialogue('C_설용호_ADULT_BEFORE_REGRESSION[절규](부서져라! 제발!)')).toBe('설용호 (절규): 부서져라! 제발!');
    expect(formatDialogue('C_위철용_성좌[열정적](본존은 말이다!)')).toBe('위철용 성좌 (열정적): 본존은 말이다!');
  });
  it('leaves plain lines alone', () => {
    expect(formatDialogue('공격대 우두머리 공략에 실패했습니다.')).toBe('공격대 우두머리 공략에 실패했습니다.');
  });
  it('keeps only the Korean name part of a Korean ID token', () => {
    expect(humanizeIdTokens('C_설용호_ADULT_BEFORE_REGRESSION')).toBe('설용호');
  });
});
