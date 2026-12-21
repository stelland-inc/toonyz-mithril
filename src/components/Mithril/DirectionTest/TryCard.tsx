'use client';

import { Loader2 } from 'lucide-react';
import type { JobQueueDocument, JobStatus } from '../services/firestore/jobQueue';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import type { TranslationKey } from '@/lib/i18n';

const STATUS_KEYS: Record<JobStatus, TranslationKey> = {
  pending: 'sora_status_pending',
  submitted: 'sora_status_pending',
  polling: 'sora_status_generating',
  preparing: 'sora_status_generating',
  generating: 'sora_status_generating',
  uploading: 'sora_status_generating',
  completed: 'sora_status_done',
  failed: 'sora_status_failed',
  cancelled: 'direction_test_cancelled',
};

const BADGE_CLASS: Partial<Record<JobStatus, string>> = {
  completed: 'badge-success',
  failed: 'badge-error',
  cancelled: 'badge-error',
};

function isFinished(status: JobStatus): boolean {
  return status === 'completed' || status === 'failed' || status === 'cancelled';
}

interface TryCardProps {
  job: JobQueueDocument;
  /** Admin view: show whose try this is when it is not the viewer's. */
  showAuthorFor?: string | null;
}

export default function TryCard({ job, showAuthorFor }: TryCardProps) {
  const { t } = useLanguage();
  const references = job.video_reference_image_urls ?? [];
  const images = [job.image_url, ...references].filter((u): u is string => Boolean(u));
  const created = Date.parse(job.created_at);
  const running = !isFinished(job.status);

  return (
    <li className="rounded-lg border border-base-300 bg-base-200 p-4 space-y-3" data-testid="direction-test-try">
      <div className="flex flex-wrap items-center gap-2 text-sm text-gray-400">
        <span className={`badge gap-1 ${BADGE_CLASS[job.status] ?? 'badge-neutral'}`} data-testid="try-status">
          {running ? <Loader2 className="h-3 w-3 animate-spin" aria-hidden /> : null}
          {t(STATUS_KEYS[job.status] ?? 'sora_status_pending')}
        </span>
        <span>{interpolate(t('direction_test_seconds'), { n: job.duration ?? 0 })}</span>
        <span>{job.aspect_ratio}</span>
        {Number.isNaN(created) ? null : <span>{new Date(created).toLocaleString()}</span>}
        {showAuthorFor !== undefined && showAuthorFor !== null && job.user_id !== showAuthorFor ? (
          <span>{interpolate(t('direction_test_by_user'), { id: job.user_id })}</span>
        ) : null}
      </div>
      {images.length > 0 ? (
        <div className="flex flex-wrap gap-2">
          {images.map((url, i) => (
            <div key={`${url}-${i}`} className="relative">
              {/* eslint-disable-next-line @next/next/no-img-element -- user-provided CDN image, size unknown */}
              <img src={url} alt={`Image ${i + 1}`} className="h-16 w-16 rounded object-cover" />
              <span className="absolute bottom-0 left-0 rounded-tr bg-black/70 px-1 text-xs text-white">{i + 1}</span>
            </div>
          ))}
        </div>
      ) : null}
      <p className="whitespace-pre-wrap text-sm">{job.prompt}</p>
      {running ? (
        <div
          className={`flex w-full max-w-xl flex-col items-center justify-center gap-2 rounded bg-base-300 text-sm text-gray-400 ${
            job.aspect_ratio === '9:16' ? 'aspect-[9/16] max-w-[16rem]' : 'aspect-video'
          }`}
          data-testid="try-generating"
        >
          <Loader2 className="h-8 w-8 animate-spin" aria-hidden />
          <span>{t('direction_test_generating_hint')}</span>
        </div>
      ) : null}
      {job.status === 'failed' || job.status === 'cancelled' ? (
        <div role="alert" className="alert alert-error text-sm" data-testid="try-error">
          <span className="whitespace-pre-wrap">
            {job.error_message || t(job.status === 'cancelled' ? 'direction_test_cancelled' : 'direction_test_failed_no_detail')}
          </span>
        </div>
      ) : null}
      {job.video_url ? (
        <video src={job.video_url} controls className="w-full max-w-xl rounded" data-testid="try-video" />
      ) : null}
    </li>
  );
}
