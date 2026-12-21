import type { Language } from '@/components/Types';

/**
 * The language the page is showing right now, for text built outside React (hooks' error lines).
 * `LanguageProvider` keeps it current; the language can come from the user's profile without
 * ever being stored, so localStorage alone is not enough.
 */
let active: Language | null = null;

export function setActiveLanguage(language: Language): void {
  active = language;
}

export function getActiveLanguage(): Language | null {
  return active;
}
