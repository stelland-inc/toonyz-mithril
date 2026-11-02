import { describe, it, expect } from 'vitest';
import { getCharacterDesignSheetPrompt, getEasyModeCharacterPrompt, withSourceGender } from './types';

describe('withSourceGender (#968)', () => {
  it('prepends Female / Male when the description names no gender', () => {
    expect(withSourceGender('Silver long hair.', 'Female')).toBe('Female. Silver long hair.');
    expect(withSourceGender('20세, 긴 흑발.', 'Male')).toBe('Male. 20세, 긴 흑발.');
  });

  it('skips when a gender word is already there, and never matches inside other words', () => {
    expect(withSourceGender('A young woman with silver hair.', 'Female')).toBe('A young woman with silver hair.');
    expect(withSourceGender('The boy is tall.', 'Male')).toBe('The boy is tall.');
    expect(withSourceGender('A human warrior.', 'Male')).toBe('Male. A human warrior.');
    expect(withSourceGender('Mandatory armor.', 'Male')).toBe('Male. Mandatory armor.');
  });

  it('does nothing for empty, unknown or other values', () => {
    expect(withSourceGender('Hair.', '')).toBe('Hair.');
    expect(withSourceGender('Hair.', undefined)).toBe('Hair.');
    expect(withSourceGender('Hair.', 'Other')).toBe('Hair.');
  });
});

describe('sheet prompt builders carry a source gender (#968)', () => {
  const base = { name: 'C_ELISA_PRESENT', description: 'Silver long hair', csvDescription: '20세, 회귀 후' };

  it('getCharacterDesignSheetPrompt: source gender reaches the prompt with csvDescription', () => {
    const withGender = getCharacterDesignSheetPrompt({ ...base, gender: 'Female', genderSource: 'source' }, 'Fantasy', 'anime');
    expect(withGender).toContain('Female. 20세, 회귀 후.');
  });

  it('getCharacterDesignSheetPrompt: a non-source prop is unchanged', () => {
    const plain = getCharacterDesignSheetPrompt(base, 'Fantasy', 'anime');
    expect(getCharacterDesignSheetPrompt({ ...base, gender: 'Female' }, 'Fantasy', 'anime')).toBe(plain);
    expect(getCharacterDesignSheetPrompt({ ...base, gender: 'Female', genderSource: 'unset' }, 'Fantasy', 'anime')).toBe(plain);
  });

  it('getEasyModeCharacterPrompt csvDescription branch: source gender reaches the prompt', () => {
    const withGender = getEasyModeCharacterPrompt({ ...base, gender: 'Male', genderSource: 'source' }, 'Fantasy');
    expect(withGender).toContain('Male. 20세, 회귀 후.');
  });

  it('getEasyModeCharacterPrompt: a non-source prop is unchanged', () => {
    const plain = getEasyModeCharacterPrompt(base, 'Fantasy');
    expect(getEasyModeCharacterPrompt({ ...base, gender: 'Male' }, 'Fantasy')).toBe(plain);
  });

  it('getEasyModeCharacterPrompt without csvDescription keeps using gender as before', () => {
    const a = getEasyModeCharacterPrompt({ name: 'X', description: 'd', age: '25', gender: 'Female' }, 'Fantasy');
    const b = getEasyModeCharacterPrompt({ name: 'X', description: 'd', age: '25', gender: 'Female', genderSource: 'source' }, 'Fantasy');
    expect(b).toBe(a);
  });
});
