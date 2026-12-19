'use client';

import { Loader2, TriangleAlert } from 'lucide-react';
import { useLanguage } from '@/contexts/LanguageContext';
import type { TranslationKey } from '@/lib/i18n';
import type { ReadState } from '../../services/firestore/liveList';

/**
 * In place of a section's "none yet" while its list is still being read, and when it cannot be read: an empty list is
 * not "there is none" before the answer is in (a paid button beside it would be pressed twice). Nothing once read.
 */
export function ReadStateBox({ state, loadingKey }: { state: ReadState; loadingKey: TranslationKey }) {
  const { t } = useLanguage();
  if (state === 'ready') return null;
  const failed = state === 'error';
  return (
    <div
      role={failed ? 'alert' : 'status'}
      data-testid="read-state"
      data-state={state}
      className={
        failed
          ? 'flex items-center gap-3 rounded-2xl border border-status-failed/30 bg-status-failed/10 px-4 py-3 text-sm text-status-failed'
          : 'flex min-h-[14rem] flex-col items-center justify-center gap-3 rounded-3xl border border-dashed border-line-strong bg-white/[0.015] px-6 py-10 text-center text-sm text-ink-muted'
      }
    >
      {failed ? (
        <TriangleAlert aria-hidden className="size-4 shrink-0" />
      ) : (
        <Loader2 aria-hidden className="size-8 animate-spin text-brand-strong motion-reduce:animate-none" />
      )}
      <p>{t(failed ? 'rc3_read_failed' : loadingKey)}</p>
    </div>
  );
}
