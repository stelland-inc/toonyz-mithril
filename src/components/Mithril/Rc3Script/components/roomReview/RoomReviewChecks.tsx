'use client';

import { useLanguage } from '@/contexts/LanguageContext';
import type { TranslationKey } from '@/lib/i18n';
import type { Rc3BibleCheck } from '@/lib/rc3/rc3Bible';
import { checkReason, checkStatusKey } from '../../utils/roomReview';

const TONE: Record<Rc3BibleCheck['status'], string> = {
  clear: 'bg-green-100 text-green-800 dark:bg-green-900/40 dark:text-green-300',
  open: 'bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300',
  not_computable: 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200',
};

/** RC4 E2-3: the approval checks as the server computed them (E2-D3): a check it could not run says so, with why. */
export function RoomReviewChecks({ titleKey, checks, testId }: { titleKey: TranslationKey; checks: Rc3BibleCheck[]; testId: string }) {
  const { t, language } = useLanguage();
  return (
    <div className="space-y-1" data-testid={testId}>
      <div className="font-semibold">{t(titleKey)}</div>
      <ul className="space-y-1">
        {checks.map((check) => {
          // RC4 E2-4.2: the reason in the reader's language, or the backend's sentence as sent.
          const reason = check.status === 'clear' ? '' : checkReason(language, check);
          return (
            <li key={check.code} className="flex flex-col gap-0.5 sm:flex-row sm:flex-wrap sm:items-center sm:gap-2">
              <span className="font-mono">{check.code}</span>
              <span className={`w-fit rounded-full px-2 py-0.5 text-xs font-semibold ${TONE[check.status] ?? TONE.not_computable}`}>
                {t(checkStatusKey(check.status))}
              </span>
              {reason && <span className="text-gray-600 dark:text-gray-400">{reason}</span>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
