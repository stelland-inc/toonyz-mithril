// @vitest-environment jsdom
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { TRANSLATIONS, type TranslationKey } from '@/lib/i18n/translations.generated';
import { interpolate } from '@/lib/i18n';
import type { Prop } from './types';

// Expected UI text comes from the dictionary, not from literals, so this file holds no raw
// Korean (mithril/no-raw-hangul) and the assertions follow the copy if it is reworded.
const copy = (key: TranslationKey, lang: 'ko' | 'en') => TRANSLATIONS[key][lang];
const QUOTE_F = 'SOURCE QUOTE F';
const QUOTE_M = 'SOURCE QUOTE M';

let language: 'ko' | 'en' = 'en';
vi.mock('@/contexts/LanguageContext', () => ({
  useLanguage: () => ({
    t: (key: string) => (TRANSLATIONS as Record<string, Record<string, string>>)[key]?.[language] ?? key,
  }),
}));

import { CharacterAttributeChips } from './CharacterAttributeChips';

const base: Prop = {
  id: 'p1',
  name: 'C_ELISA_PRESENT',
  category: 'character',
  description: 'd',
  descriptionKo: '',
  appearingClips: [],
  designSheetPrompt: '',
  role: 'Protagonist',
  age: '20',
  personality: 'Calm',
} as unknown as Prop;

describe('CharacterAttributeChips gender basis (#968)', () => {
  it('source gender shows the value, the qualifier and the quote', () => {
    language = 'ko';
    render(<CharacterAttributeChips prop={{ ...base, gender: 'Female', genderSource: 'source', genderEvidence: QUOTE_F }} />);
    expect(screen.getByText('Female')).toBeTruthy();
    expect(screen.getByTestId('gender-from-source').textContent).toBe(`(${copy('propdesigner_gender_from_source', 'ko')})`);
    const expected = interpolate(copy('propdesigner_gender_evidence', 'ko'), { quote: QUOTE_F });
    const evidence = screen.getByTestId('gender-evidence');
    expect(evidence.textContent).toBe(expected);
    expect(evidence.getAttribute('title')).toBe(expected);
  });

  it('is localized in English', () => {
    language = 'en';
    render(<CharacterAttributeChips prop={{ ...base, gender: 'Male', genderSource: 'source', genderEvidence: QUOTE_M }} />);
    expect(screen.getByTestId('gender-from-source').textContent).toBe('(from source)');
    expect(screen.getByTestId('gender-evidence').textContent).toBe(`Source: "${QUOTE_M}"`);
  });

  it('unset gender is an empty value with no qualifier and no quote', () => {
    language = 'en';
    const { container } = render(<CharacterAttributeChips prop={{ ...base, gender: '', genderSource: 'unset' }} />);
    expect(screen.queryByTestId('gender-from-source')).toBeNull();
    expect(screen.queryByTestId('gender-evidence')).toBeNull();
    expect(container.textContent).toContain('Gender: ');
  });

  it('an old prop (no genderSource) renders as before, even with a guessed gender', () => {
    language = 'en';
    render(<CharacterAttributeChips prop={{ ...base, gender: 'Female' }} />);
    expect(screen.getByText('Female')).toBeTruthy();
    expect(screen.queryByTestId('gender-from-source')).toBeNull();
    expect(screen.queryByTestId('gender-evidence')).toBeNull();
  });

  it('source gender without a quote shows the qualifier only', () => {
    language = 'en';
    render(<CharacterAttributeChips prop={{ ...base, gender: 'Female', genderSource: 'source' }} />);
    expect(screen.getByTestId('gender-from-source')).toBeTruthy();
    expect(screen.queryByTestId('gender-evidence')).toBeNull();
  });

  it('renders nothing without a role, as before', () => {
    const { container } = render(<CharacterAttributeChips prop={{ ...base, role: undefined, gender: 'Female' }} />);
    expect(container.textContent).toBe('');
  });
});
