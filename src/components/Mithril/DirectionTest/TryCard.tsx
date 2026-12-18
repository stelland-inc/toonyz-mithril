'use client';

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
  cancelled: 'sora_status_failed',
};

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

  return (
    <li className="rounded-lg border border-base-300 bg-base-200 p-4 space-y-3" data-testid="direction-test-try">
      <div className="flex flex-wrap items-center gap-2 text-sm text-gray-400">
        <span className="badge badge-neutral" data-testid="try-status">{t(STATUS_KEYS[job.status] ?? 'sora_status_pending')}</span>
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
      {job.status === 'failed' && job.error_message ? (
        <p className="text-sm text-error">{job.error_message}</p>
      ) : null}
      {job.video_url ? (
        <video src={job.video_url} controls className="w-full max-w-xl rounded" data-testid="try-video" />
      ) : null}
    </li>
  );
}
