"use client"
// contexts/LanguageContext.tsx
import React, { createContext, useState, useContext, ReactNode, useEffect } from 'react';
import { Language, Dictionary } from "@/components/Types"
import phrases from '@/utils/phrases';

interface LanguageContextType {
  language: Language;
  setLanguage: (language: Language) => void;
  dictionary: Dictionary;
  isRtl: string;
  setLanguageOverride: (language: Language) => void;
  clearLanguageOverride: () => void;
}

const LanguageContext = createContext<LanguageContextType | undefined>(undefined);

const DEFAULT_LANGUAGE: Language = 'ko';
const RTL_LANGUAGES: Language[] = ['ar'];

export const LanguageProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const [language, setLanguage] = useState<Language>(DEFAULT_LANGUAGE);
  const [dictionary, setDictionary] = useState<Dictionary>({});

  const isRtl = RTL_LANGUAGES.includes(language) ? "rtl" : "ltr";

  useEffect(() => {
    const fetchPhrases = async () => {
      const dictionary = await phrases();
      setDictionary(dictionary);
    }
    fetchPhrases();
    const override = localStorage.getItem('language_override');
    if (override) {
      setLanguage(override as Language);
    }
  }, []);

  const setLanguageOverride = (language: Language) => {
    setLanguage(language);
    localStorage.setItem('language_override', language);
  }

  const clearLanguageOverride = () => {
    localStorage.removeItem('language_override');
    setLanguage(DEFAULT_LANGUAGE);
  }

return (
  <LanguageContext.Provider value={{ language, setLanguage, dictionary, isRtl, setLanguageOverride, clearLanguageOverride }}>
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