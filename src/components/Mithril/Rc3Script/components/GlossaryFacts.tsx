'use client';

import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import { stageKey } from '@/lib/rc3/voiceStages';
import type { Rc3GlossaryFacts } from '../utils/sheets';

/**
 * Step 3 M1-8 (S3-103 part a): what the story glossary says about a card, shown for information only. Nothing here is
 * sent anywhere; the page shows it only while the M1-8 switch is on.
 */

const ROLE_KEYS: Record<NonNullable<Rc3GlossaryFacts['role']>, TranslationKey> = {
  main: 'rc3_sheets_role_main',
  supporting: 'rc3_sheets_role_supporting',
  extra: 'rc3_sheets_role_extra',
};

const MARK = 'rounded-full px-2 py-0.5 text-xs font-medium bg-white/[0.06] text-ink-muted';

/** The role and age group marks, beside the card's name. Nothing for a value the glossary does not state. */
export function GlossaryFactMarks({ rowId, facts }: { rowId: string; facts: Rc3GlossaryFacts }) {
  const { t } = useLanguage();
  const hint = t('rc3_sheets_glossary_fact_hint');
  return (
    <>
      {facts.role && (
        <span className={MARK} title={hint} data-testid={`row-role-${rowId}`}>
          {t(ROLE_KEYS[facts.role])}
        </span>
      )}
      {facts.ageCategory && (
        // The Voice Bible's own words for the age group (OQ-5), so one card never says one age in two ways.
        <span className={MARK} title={hint} data-testid={`row-age-${rowId}`}>
          {t(stageKey(facts.ageCategory))}
        </span>
      )}
    </>
  );
}

/** The keyword line under the card's status: up to six, then how many more. Nothing when none is left to show. */
export function GlossaryKeywords({ rowId, keywords }: { rowId: string; keywords: { shown: string[]; more: number } }) {
  const { t } = useLanguage();
  if (keywords.shown.length === 0) return null;
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs text-ink-muted" title={t('rc3_sheets_glossary_fact_hint')} data-testid={`row-keywords-${rowId}`}>
      <span className="text-ink-subtle" id={`row-keywords-label-${rowId}`}>
        {t('rc3_sheets_keywords')}
      </span>
      {/* A list, so each keyword is read on its own. */}
      <ul className="flex flex-wrap items-center gap-1.5" aria-labelledby={`row-keywords-label-${rowId}`}>
        {keywords.shown.map((keyword) => (
          <li key={keyword} className="rounded-md bg-white/[0.04] px-1.5 py-0.5">
            {keyword}
          </li>
        ))}
        {keywords.more > 0 && <li className="text-ink-subtle">{interpolate(t('rc3_sheets_keywords_more'), { count: keywords.more })}</li>}
      </ul>
    </div>
  );
}
