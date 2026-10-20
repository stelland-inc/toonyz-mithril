// @vitest-environment jsdom
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { TRANSLATIONS } from '@/lib/i18n/translations.generated';
import type { Prop } from './types';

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
    render(<CharacterAttributeChips prop={{ ...base, gender: 'Female', genderSource: 'source', genderEvidence: '그녀는' }} />);
    expect(screen.getByText('Female')).toBeTruthy();
    expect(screen.getByTestId('gender-from-source').textContent).toBe('(원문 기준)');
    const evidence = screen.getByTestId('gender-evidence');
    expect(evidence.textContent).toBe('원문: "그녀는"');
    expect(evidence.getAttribute('title')).toBe('원문: "그녀는"');
  });

  it('is localized in English', () => {
    language = 'en';
    render(<CharacterAttributeChips prop={{ ...base, gender: 'Male', genderSource: 'source', genderEvidence: '그는' }} />);
    expect(screen.getByTestId('gender-from-source').textContent).toBe('(from source)');
    expect(screen.getByTestId('gender-evidence').textContent).toBe('Source: "그는"');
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
