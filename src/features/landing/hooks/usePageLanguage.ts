'use client';

import { useCallback, useEffect, useState } from 'react';
import type { Language } from '@/components/Types';
import { translate, type TranslationKey } from '@/lib/i18n';

const STORAGE_KEY = 'language_override';

/**
 * The homepage keeps its own EN/KO toggle instead of following the site-wide
 * auto-detected language (same as before the redesign): it starts in Korean,
 * adopts a saved en/ko choice on mount, and saves the user's choice under the
 * same localStorage key the rest of the site uses.
 */
export function usePageLanguage() {
  const [language, setLanguage] = useState<Language>('ko');

  useEffect(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved === 'en' || saved === 'ko') setLanguage(saved);
    } catch {
      // storage unavailable (private mode) — keep the default
    }
  }, []);

  const switchLanguage = useCallback((next: Language) => {
    setLanguage(next);
    try {
      localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // storage unavailable — the toggle still works for this visit
    }
  }, []);

  const t = useCallback((key: TranslationKey) => translate(key, language), [language]);

  return { language, switchLanguage, t };
}

export type PageT = ReturnType<typeof usePageLanguage>['t'];
