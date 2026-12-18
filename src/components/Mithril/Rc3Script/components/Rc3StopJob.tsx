'use client';

import { useState } from 'react';
import { Loader2, Square } from 'lucide-react';

import { Button } from '@/features/studio/StudioButton';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import { actionFailureText } from '@/lib/credits/refusal';

const IN_FLIGHT = new Set(['pending', 'running']);

interface Rc3StopJobProps {
  /** The job the control is about: the running one, else the newest (so "Stopped" stays after it stopped). */
  jobId: string | null;
  /** That job's status as its doc says now. */
  status: string | null;
  /** The button's text, e.g. "Cancel export". */
  label: string;
  onStop: (jobId: string) => Promise<{ success: boolean; error?: string }>;
  testId: string;
}

/**
 * The stop control of a running export or music job. It says "Stopping…" while the request is out and until the job's
 * doc says it stopped, "Stopped" only once the server took the request and the doc reads `cancelled`, and the server's
 * reason when the request is refused (the button comes back).
 */
export function Rc3StopJob({ jobId, status, label, onStop, testId }: Rc3StopJobProps) {
  const { t, language } = useLanguage();
  const [asked, setAsked] = useState<{ jobId: string; phase: 'sending' | 'accepted' | 'failed'; error?: string } | null>(
    null
  );
  if (!jobId) return null;
  const mine = asked?.jobId === jobId ? asked : null;
  const running = status !== null && IN_FLIGHT.has(status);

  if (mine?.phase === 'accepted' && status === 'cancelled') {
    return (
      <span className="text-xs text-ink-muted" data-testid={testId} data-state="stopped">
        {t('rc3_job_stopped')}
      </span>
    );
  }
  if (!running) return null;
  if (mine?.phase === 'sending' || mine?.phase === 'accepted') {
    return (
      <span className="inline-flex items-center gap-1.5 text-xs text-ink-muted" data-testid={testId} data-state="stopping">
        <Loader2 size={12} className="animate-spin" aria-hidden />
        {t('rc3_job_stopping')}
      </span>
    );
  }
  const stop = async () => {
    setAsked({ jobId, phase: 'sending' });
    const result = await onStop(jobId);
    setAsked(
      result.success ? { jobId, phase: 'accepted' } : { jobId, phase: 'failed', error: result.error ?? '' }
    );
  };
  return (
    <span className="inline-flex flex-wrap items-center gap-2" data-testid={testId} data-state="idle">
      <Button variant="outline" size="sm" className="gap-1.5" onClick={() => void stop()}>
        <Square size={12} aria-hidden />
        {label}
      </Button>
      {mine?.phase === 'failed' && (
        <span className="text-xs text-status-failed">{interpolate(t('rc3_job_stop_failed'), { error: actionFailureText(mine.error, language) })}</span>
      )}
    </span>
  );
}
