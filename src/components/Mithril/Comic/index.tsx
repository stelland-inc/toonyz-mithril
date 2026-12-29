'use client';

import { useLanguage } from '@/contexts/LanguageContext';
import { phrase } from '@/utils/phrases';

/** The Comic step (#1209). Placeholder until the pages and Check views are built. */
export default function ComicStep() {
  const { language, dictionary } = useLanguage();
  return <p className="p-6 text-sm">{phrase(dictionary, 'rc3_comic_coming', language)}</p>;
}
