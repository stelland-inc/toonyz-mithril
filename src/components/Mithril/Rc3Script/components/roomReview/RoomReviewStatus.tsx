'use client';

import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import type { Rc3BibleRoomReview, Rc3BibleVersion } from '@/lib/rc3/rc3Bible';
import { summarize } from '../../utils/roomReview';

/** RC4 E2-3: chips for the room's state, shared by the collapsed line and the open panel. */
export function RoomStateChips({ review, fallbackApproval }: { review: Rc3BibleRoomReview | null; fallbackApproval?: string }) {
  const { t } = useLanguage();
  const chip = 'rounded-full px-2 py-0.5 text-xs font-semibold';
  if (!review) {
    return fallbackApproval ? (
      <span className={`${chip} bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200`}>
        {fallbackApproval === 'approved' ? t('rc3_bible_state_approved') : t('rc3_bible_state_draft')}
      </span>
    ) : null;
  }
  const s = summarize(review);
  return (
    <span className="flex flex-wrap items-center gap-1" data-testid="room-review-chips">
      <span
        className={`${chip} ${
          s.approved
            ? 'bg-green-100 text-green-800 dark:bg-green-900/40 dark:text-green-300'
            : 'bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200'
        }`}
      >
        {s.approved ? t('rc3_bible_state_approved') : t('rc3_bible_state_draft')}
      </span>
      {s.activeVersion != null && (
        <span className={`${chip} bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200`}>
          {interpolate(t('rc3_bible_active_version'), { n: s.activeVersion })}
        </span>
      )}
      {s.pendingVersion != null && (
        <span className={`${chip} bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300`} data-testid="room-review-pending-chip">
          {interpolate(t('rc3_bible_pending_version'), { n: s.pendingVersion })}
        </span>
      )}
      <span className={`${chip} bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200`}>
        {s.masterGroup ? interpolate(t('rc3_bible_master'), { group: s.masterGroup }) : t('rc3_bible_master_none')}
      </span>
      {s.frozen && (
        <span className={`${chip} bg-blue-100 text-blue-800 dark:bg-blue-900/40 dark:text-blue-300`} data-testid="room-review-frozen-chip">
          {t('rc3_bible_frozen_chip')}
        </span>
      )}
      {s.approvedBeforeChecklist && (
        <span className={`${chip} bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300`} data-testid="room-review-before-checklist">
          {t('rc3_bible_before_checklist')}
        </span>
      )}
    </span>
  );
}

function VersionLine({ label, version }: { label: string; version: Rc3BibleVersion }) {
  return (
    <li className="flex flex-wrap gap-x-2">
      <span className="font-semibold">{label}</span>
      <span className="font-mono">
        v{version.version}
        {version.kind ? ` · ${version.kind}` : ''}
        {version.basedOn != null ? ` ← v${version.basedOn}` : ''}
      </span>
      {version.reason && <span className="text-gray-600 dark:text-gray-400">{version.reason}</span>}
    </li>
  );
}

/** RC4 E2-3: the room's status, versions, master and recommendation, the frozen banner and a pending change's impact. */
export function RoomReviewStatus({ review }: { review: Rc3BibleRoomReview }) {
  const { t } = useLanguage();
  const s = summarize(review);
  const approval = review.room?.approval;
  const impact = review.pendingVersion?.impact ?? null;
  return (
    <div className="space-y-2" data-testid="room-review-status">
      {review.frozen && (
        <p
          role="status"
          className="rounded border border-blue-200 bg-blue-50 p-2 text-blue-900 dark:border-blue-800 dark:bg-blue-950/40 dark:text-blue-200"
          data-testid="room-review-frozen-banner"
        >
          {t('rc3_bible_frozen_banner')}
        </p>
      )}
      <ul className="space-y-1">
        {review.currentVersion && <VersionLine label={t('rc3_bible_active_label')} version={review.currentVersion} />}
        {review.pendingVersion && <VersionLine label={t('rc3_bible_pending_label')} version={review.pendingVersion} />}
        {approval?.state === 'approved' && (
          <li className="text-gray-600 dark:text-gray-400">
            {interpolate(t('rc3_bible_approved_by'), { by: approval.by ?? '-', at: approval.at ?? '-' })}
          </li>
        )}
        {s.recommendation && (
          <li className="text-gray-600 dark:text-gray-400" data-testid="room-review-recommendation">
            {interpolate(t('rc3_bible_recommendation'), { group: s.recommendation.group, status: s.recommendation.status })}
          </li>
        )}
      </ul>
      {impact && (
        <div className="rounded border border-amber-200 p-2 dark:border-amber-800" data-testid="room-review-impact">
          <div className="font-semibold">{t('rc3_bible_impact_title')}</div>
          <div>
            {interpolate(t('rc3_bible_impact_line'), {
              projects: (impact.projects ?? []).length,
              scenes: impact.scenes ?? '-',
              shots: impact.shots ?? '-',
            })}
          </div>
          {impact.staleFrames == null && (
            <div className="text-gray-600 dark:text-gray-400">{t('rc3_bible_impact_unmeasured')}</div>
          )}
        </div>
      )}
    </div>
  );
}
