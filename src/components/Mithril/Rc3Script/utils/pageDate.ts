import { getActiveLanguage } from '@/lib/i18n/activeLanguage';

/** A date and time in the language the page shows, not the computer's: an English page read "오후 3:00" on a Korean one. */
export function pageDateTime(date: Date): string {
  return date.toLocaleString(getActiveLanguage() ?? undefined);
}
