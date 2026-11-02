import { describe, it, expect } from 'vitest';
import { enforceSourceGender, hasGenderCue, quoteInSource } from '../sourceGender';

describe('hasGenderCue (mirrors the backend table)', () => {
  it.each([
    ['그녀는', 'female', true],
    ['그는', 'male', true],
    ['그가', 'male', true],
    ['그를', 'male', true],
    ['아가씨', 'female', true],
    ['오빠가', 'male', true],
    ['나는', 'female', false], // first person is not a cue
    ['나는', 'male', false],
    ['김 검사님', 'male', false], // neutral job title
    ['민 박사', 'male', false],
    ['그 사람은', 'male', false], // 그 + noun
    ['그녀는', 'male', false],
    ['그는', 'female', false],
    ['그녀는 오빠를', 'female', true],
    ['그녀는 오빠를', 'male', false],
    ['그녀석이', 'female', false], // 그 + 녀석, not 그녀
    ['그녀석이', 'male', false],
    ['그녀석은 그녀를', 'female', true],
    ['그는', 'unknown', false],
    ['', 'female', false],
    [null, 'male', false],
  ])('%j as %s -> %s', (quote, gender, ok) => {
    expect(hasGenderCue(quote as string | null, gender as string)).toBe(ok);
  });
});

describe('quoteInSource', () => {
  const text = '수아는 창가에 앉았다.  그녀는 웃었다.';
  it('finds a verbatim quote, ignoring whitespace', () => {
    expect(quoteInSource('그녀는 웃었다', text)).toBe(true);
    expect(quoteInSource('앉았다. 그녀는', text)).toBe(true);
  });
  it('rejects a quote that is absent, empty or over 40 characters', () => {
    expect(quoteInSource('그는 웃었다', text)).toBe(false);
    expect(quoteInSource('', text)).toBe(false);
    expect(quoteInSource('가'.repeat(41), '가'.repeat(60))).toBe(false);
  });
});

describe('enforceSourceGender', () => {
  const text = '수아는 창가에 앉았다. 그녀는 웃었다. 윤재가 말했다. 그는 담배를 꺼냈다. 김 검사님이 왔다.';
  it('keeps a gender backed by a real quote with a cue', () => {
    expect(enforceSourceGender('female', '그녀는 웃었다', text)).toBe('female');
    expect(enforceSourceGender('male', '그는 담배를', text)).toBe('male');
  });
  it('unsets a quote with no cue, a quote not in the source, a wrong-gender cue or no quote', () => {
    expect(enforceSourceGender('male', '김 검사님이 왔다', text)).toBe('');
    expect(enforceSourceGender('female', '그녀는 문을 열었다', text)).toBe('');
    expect(enforceSourceGender('male', '그녀는 웃었다', text)).toBe('');
    expect(enforceSourceGender('female', '', text)).toBe('');
    expect(enforceSourceGender('female', undefined, text)).toBe('');
  });
  it('unsets anything that is not female or male', () => {
    expect(enforceSourceGender('unknown', '그녀는', text)).toBe('');
    expect(enforceSourceGender('non-binary', '그녀는', text)).toBe('');
    expect(enforceSourceGender(undefined, '그녀는', text)).toBe('');
  });
});
