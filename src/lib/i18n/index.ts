import type { Dictionary, Language } from '@/components/Types';
import { TRANSLATIONS, type TranslationKey } from './translations.generated';

export { TRANSLATIONS, TRANSLATION_LANGUAGES } from './translations.generated';
export type { TranslationKey } from './translations.generated';

/** Signature of the typed accessor handed out by `useLanguage()`. */
export type Translate = (key: TranslationKey) => string;

/**
 * Resolve a key against a language, falling back to English the same way `phrase()` does.
 * Returns `""` only when the key has no value in any shipped language, which the CSV
 * validator (`npm run i18n:check`) already makes impossible for `ko` and `en`.
 */
export function translate(key: TranslationKey, language: Language): string {
  const entry = TRANSLATIONS[key] as Record<string, string> | undefined;
  if (!entry) return '';
  return entry[language] || entry.en || '';
}

/**
 * The generated table in the shape `phrase(dictionary, key, language)` expects.
 * Built once at module load — this is what removes the runtime `fetch` and with it the
 * first-paint empty-string flash. The 526 consumer-site `phrase()` call sites are unaffected.
 */
export const DICTIONARY: Dictionary = TRANSLATIONS as unknown as Dictionary;
