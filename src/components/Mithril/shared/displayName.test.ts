import { describe, it, expect } from 'vitest';
import { shortDisplayName } from './displayName';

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
