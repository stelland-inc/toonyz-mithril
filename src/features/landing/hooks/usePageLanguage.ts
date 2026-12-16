'use client';

import type { Language } from '@/components/Types';
import { useLanguage } from '@/contexts/LanguageContext';
import type { Translate } from '@/lib/i18n';

interface PageLanguage {
  language: Language;
  switchLanguage: (next: Language) => void;
  t: Translate;
}

/**
 * The homepage's EN/KO toggle. It is the site-wide language (#1150): a choice made here holds in the studio and the
 * other way round, and with nothing chosen it follows the browser as every other page does.
 */
export function usePageLanguage(): PageLanguage {
  const { language, setLanguageOverride, t } = useLanguage();
  return { language, switchLanguage: setLanguageOverride, t };
}

export type PageT = Translate;
