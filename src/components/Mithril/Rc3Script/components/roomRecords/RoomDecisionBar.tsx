'use client';

import { useId, useState } from 'react';

import { Button } from '@/features/studio/StudioButton';
import { useLanguage } from '@/contexts/LanguageContext';
import type { RoomPage } from '@/lib/rc4/roomRecords';
import { blockWords } from './roomWords';

const small = 'h-auto px-2 py-0.5 text-xs';

/**
 * S3-302: what still blocks approval (in plain words, naming the objects), the reason, and Approve or Discard the
 * pending version. Approve is enabled only when the server says the version is approvable and approving is available
 * here (CD-29: today it is not, and the bar says so; answering questions and accepting walls already work).
 */
export function RoomDecisionBar({
  page,
  busy,
  onDecide,
}: {
  page: RoomPage;
  busy: boolean;
  onDecide: (action: 'approve' | 'discard', reason: string) => void;
}) {
  const { t, language } = useLanguage();
  const [reason, setReason] = useState('');
  const reasonId = useId();
  const available = page.available ?? { approve: false, discard: false };
  const pending = page.pending != null;
  const hasReason = reason.trim().length > 0;
  const canApprove = available.approve && pending && page.approvable && hasReason && !busy;
  const canDiscard = available.discard && pending && hasReason && !busy;
  const anyAvailable = (available.approve || available.discard) && pending;

  return (
    <section className="space-y-2 rounded border p-2 border-line" aria-labelledby={`${reasonId}-title`} data-testid="room-decision">
      <h4 id={`${reasonId}-title`} className="font-bold text-ink">
        {t('rc4_room_decide_title')}
      </h4>
      {!available.approve && (
        <p className="text-ink-muted" data-testid="room-decision-unavailable">
          {t('rc4_room_not_available')}
        </p>
      )}
      {!pending ? (
        <p className="text-ink-muted">{t('rc4_room_no_pending')}</p>
      ) : page.blocking.length > 0 ? (
        <div data-testid="room-blocking">
          <p className="text-ink">{t('rc4_room_blocking_title')}</p>
          <ul className="list-disc pl-4 text-ink-muted">
            {page.blocking.map((block, i) => (
              <li key={i}>{blockWords(page, block, t, language)}</li>
            ))}
          </ul>
        </div>
      ) : (
        page.approvable && <p className="text-status-completed">{t('rc4_room_ready')}</p>
      )}
      <label htmlFor={reasonId} className="block text-ink-muted">
        {t('rc4_room_reason')}
      </label>
      <textarea
        id={reasonId}
        className="w-full rounded border bg-transparent p-1 text-xs text-ink border-line disabled:opacity-50"
        rows={2}
        maxLength={500}
        placeholder={t('rc4_room_reason_hint')}
        value={reason}
        disabled={!anyAvailable || busy}
        onChange={(event) => setReason(event.target.value)}
        data-testid="room-decision-reason"
      />
      <div className="flex flex-wrap gap-2">
        <Button className={small} disabled={!canApprove} onClick={() => onDecide('approve', reason.trim())} data-testid="room-approve">
          {t('rc4_room_approve')}
        </Button>
        <Button
          variant="destructive"
          className={small}
          disabled={!canDiscard}
          onClick={() => onDecide('discard', reason.trim())}
          data-testid="room-discard"
        >
          {t('rc4_room_discard')}
        </Button>
      </div>
    </section>
  );
}
