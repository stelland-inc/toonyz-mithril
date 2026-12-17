"use client"
// contexts/LanguageContext.tsx
import React, { createContext, useState, useContext, ReactNode, useEffect, useCallback } from 'react';
import { setActiveLanguage } from '@/lib/i18n/activeLanguage';
import { Language, Dictionary } from "@/components/Types"
import { DICTIONARY, translate, type Translate, type TranslationKey } from '@/lib/i18n';

interface LanguageContextType {
  language: Language;
  setLanguage: (language: Language) => void;
  dictionary: Dictionary;
  /** Typed accessor — a misspelled key is a `tsc` error, not an empty string. */
  t: Translate;
  isRtl: string;
  setLanguageOverride: (language: Language) => void;
  clearLanguageOverride: () => void;
  /**
   * `LanguageContext` defaults to `'ko'` on first paint before the
   * localStorage override effect runs — consumers that gate a side effect
   * (e.g. #804 reading-layer translation requests) on `language === 'ko'`
   * must also wait for this to be `true`, or they fire during that window
   * for English users.
   */
  isLanguageResolved: boolean;
}

const LanguageContext = createContext<LanguageContextType | undefined>(undefined);

const DEFAULT_LANGUAGE: Language = 'ko';
const RTL_LANGUAGES: Language[] = ['ar'];

export const LanguageProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const [language, setLanguage] = useState<Language>(DEFAULT_LANGUAGE);
  const [isLanguageResolved, setIsLanguageResolved] = useState(false);

  // The dictionary is generated from public/translations.csv at build time and imported,
  // so it is fully populated on first paint — no fetch, no "" flash.
  const dictionary = DICTIONARY;

  const isRtl = RTL_LANGUAGES.includes(language) ? "rtl" : "ltr";

  const t = useCallback<Translate>((key: TranslationKey) => translate(key, language), [language]);

  // Text built outside React (hook error lines) follows the page's language, not only a stored override.
  useEffect(() => {
    setActiveLanguage(language);
  }, [language]);

  useEffect(() => {
    const override = localStorage.getItem('language_override');
    if (override) {
      setLanguage(override as Language);
    }
    setIsLanguageResolved(true);
  }, []);

  const setLanguageOverride = (language: Language) => {
    setLanguage(language);
    try {
      localStorage.setItem('language_override', language);
    } catch {
      // storage unavailable (private mode): the choice still holds until a reload
    }
  }

  const clearLanguageOverride = () => {
    localStorage.removeItem('language_override');
    setLanguage(DEFAULT_LANGUAGE);
  }

return (
  <LanguageContext.Provider value={{ language, setLanguage, dictionary, t, isRtl, setLanguageOverride, clearLanguageOverride, isLanguageResolved }}>
    {children}
  </LanguageContext.Provider>
);
};

export const useLanguage = () => {
  const context = useContext(LanguageContext);
  if (context === undefined) {
    throw new Error('useLanguage must be used within a LanguageProvider');
  }
  return context;
};

/** Like useLanguage, but undefined outside a LanguageProvider (for app-wide layers such as toasts). */
export const useOptionalLanguage = () => useContext(LanguageContext);
