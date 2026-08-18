import { describe, expect, it } from 'vitest';
import { generateTranslationsModule, generatedFileIsCurrent } from '../lib/generateTranslations';
import { TRANSLATIONS, type TranslationKey } from '@/lib/i18n/translations.generated';
import { translate } from '@/lib/i18n';
import { PROJECT_TYPE_CONFIGS } from '@/components/Mithril/config/projectTypes';

const HEADER = 'tsx,ko,ja,en,zh-TW,zh-CN,th,id,vi,ar';

describe('generateTranslationsModule', () => {
  it('emits only the columns that carry a translation', () => {
    const out = generateTranslationsModule(`${HEADER}\nk,코,,English\n`);
    expect(out).toContain('k: { ko: "코", en: "English" },');
    expect(out).not.toContain('ja:');
  });

  it('quotes keys and language codes that are not identifiers', () => {
    const out = generateTranslationsModule(`${HEADER}\nsome-key,코,,En,繁,简\n`);
    expect(out).toContain('"some-key":');
    expect(out).toContain('"zh-TW": "繁"');
  });

  it('refuses to generate from an invalid CSV', () => {
    expect(() => generateTranslationsModule(`${HEADER}\ndup,코,,En\ndup,코,,En\n`)).toThrow(/duplicate key "dup"/);
    expect(() => generateTranslationsModule(`${HEADER}\nk,코,,\n`)).toThrow(/empty "en" value/);
    expect(() => generateTranslationsModule(`${HEADER}\nk,,,En\n`)).toThrow(/empty "ko" value/);
  });
});

describe('committed generated module', () => {
  it('is not stale — run `npm run i18n:generate` and commit if this fails', () => {
    expect(generatedFileIsCurrent()).toBe(true);
  });

  it('resolves every project type label through translate()', () => {
    for (const config of Object.values(PROJECT_TYPE_CONFIGS)) {
      expect(translate(config.labelKey as TranslationKey, 'ko'), config.labelKey).toBeTruthy();
      expect(translate(config.labelKey as TranslationKey, 'en'), config.labelKey).toBeTruthy();
    }
  });

  it('falls back to en for a language the CSV does not carry', () => {
    // storysplitter_* rows are ko/en only.
    expect(translate('storysplitter_genre_fantasy', 'fr')).toBe('Fantasy');
    expect(translate('storysplitter_genre_fantasy', 'ko')).toBe('판타지');
  });

  it('rejects an unknown key at compile time', () => {
    // @ts-expect-error — not a TranslationKey. If this line ever stops erroring,
    // `tsc` fails here, which is the point: typos must not compile.
    expect(translate('storysplitter_titel', 'en')).toBe('');
  });

  it('covers the whole CSV', () => {
    expect(Object.keys(TRANSLATIONS).length).toBeGreaterThan(1000);
  });
});
