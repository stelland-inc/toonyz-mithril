import { describe, expect, it } from 'vitest';
import { characterNames, checkSetOutput, findCharacterName } from '../backgroundSet';

const glossary = (...chars: Array<[string, string[]]>) =>
  chars.map(([name, ids]) => ({ name, type: 'CHARACTER', variants: ids.map((id) => ({ id })) }));

const KO = '빈 카페';
const OK_EN = 'An empty beach pub with ivy, empty stools, deserted';

describe('checkSetOutput (#1121 R2)', () => {
  const names = characterNames(glossary(['Suah', ['C_SUAH_ADULT']], ['민희', []]));

  it.each([
    ['Hangul in en', { en: '빈 카페', ko: KO }, 'invalid'],
    ['empty ko', { en: OK_EN, ko: '' }, 'invalid'],
    ['empty en', { en: '', ko: KO }, 'invalid'],
    ['801 characters', { en: 'a'.repeat(801), ko: KO }, 'invalid'],
    ['a person word', { en: 'a man waits by the bar', ko: KO }, 'person_word'],
    ['a name in en', { en: "Suah's favourite table", ko: KO }, 'character_name'],
    ['a variant ID in other case', { en: 'the c_suah_adult chair', ko: KO }, 'character_name'],
    ['a name in ko', { en: OK_EN, ko: '민희가 앉던 자리' }, 'character_name'],
  ])('rejects %s', (_label, out, reason) => {
    expect(checkSetOutput(out, names)).toBe(reason);
  });

  it('accepts exactly 800 characters', () => {
    expect(checkSetOutput({ en: 'a'.repeat(800), ko: KO }, names)).toBeNull();
  });

  it('accepts a clean set', () => {
    expect(checkSetOutput({ en: OK_EN, ko: KO }, names)).toBeNull();
  });

  it('keeps case-sensitive Latin names and whole words only', () => {
    expect(checkSetOutput({ en: 'ivy vines over the bar', ko: KO }, characterNames(glossary(['Ivy', []])))).toBeNull();
    expect(checkSetOutput({ en: "Ivy's table", ko: KO }, characterNames(glossary(['Ivy', []])))).toBe('character_name');
    expect(checkSetOutput({ en: 'a sunset sky', ko: KO }, characterNames(glossary(['Sun', []])))).toBeNull();
  });

  it('treats 민희진 as another word than 민희', () => {
    expect(checkSetOutput({ en: OK_EN, ko: '민희진 거리' }, names)).toBeNull();
  });
});

describe('characterNames', () => {
  it('takes CHARACTER entities only, sorts by script, skips empty and one-character names', () => {
    const n = characterNames([
      { name: 'Suah', type: 'CHARACTER', variants: [{ id: 'C_SUAH' }, { id: '' }] },
      { name: '민희', type: 'CHARACTER', variants: [] },
      { name: 'X', type: 'CHARACTER', variants: [] },
      { name: '', type: 'CHARACTER', variants: [] },
      { name: 'Cafe', type: 'LOCATION', variants: [{ id: 'L_CAFE' }] },
    ]);
    expect(n).toEqual({ latin: ['Suah'], hangul: ['민희'], ids: ['C_SUAH'] });
  });

  it('reads a missing glossary as no names', () => {
    expect(characterNames(null)).toEqual({ latin: [], hangul: [], ids: [] });
  });
});

describe('findCharacterName', () => {
  const names = characterNames(glossary(['민희', []]));
  it.each(['민희', '민희가 왔다', '민희와 수아', '민희랑', '민희에서', '민희이랑 갔다', '민희, 수아', '옆의 민희.'])(
    'finds in %s',
    (text) => expect(findCharacterName(text, names)).toBe('민희'),
  );
  it.each(['민희진', '그민희', '민희들'])('does not find in %s', (text) =>
    expect(findCharacterName(text, names)).toBeNull(),
  );
});
