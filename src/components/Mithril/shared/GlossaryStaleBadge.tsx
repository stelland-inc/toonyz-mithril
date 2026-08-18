'use client';

import { useLanguage } from '@/contexts/LanguageContext';
import { phrase } from '@/utils/phrases';

/**
 * Advisory marker for a background whose matched glossary location has since
 * been removed (#771 B2-c). Non-blocking: the background still generates and
 * renders, this only tells the director the link went stale.
 */
export function GlossaryStaleBadge({ compact = false }: { compact?: boolean }) {
  const { dictionary, language } = useLanguage();

  return (
    <span
      className={
        compact
          ? 'inline-flex items-center rounded bg-amber-500/20 px-1 text-[7px] font-black uppercase text-amber-300 cursor-help'
          : 'inline-flex items-center rounded-full bg-amber-500/20 px-2 py-0.5 text-xs font-medium text-amber-300 cursor-help'
      }
      title={phrase(dictionary, 'bgsheet_glossary_stale_tooltip', language)}
    >
      ⚠ {phrase(dictionary, 'bgsheet_glossary_stale_badge', language)}
    </span>
  );
}
