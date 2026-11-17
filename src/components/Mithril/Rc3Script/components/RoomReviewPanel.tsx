'use client';

import { useState } from 'react';
import { ChevronDown, ChevronRight, Loader2 } from 'lucide-react';

import { Button } from '@/components/shadcnUI/Button';
import { useLanguage } from '@/contexts/LanguageContext';
import type { Rc3BibleProjectRoom, Rc3BibleViewRead } from '@/lib/rc3/rc3Bible';
import { invalidateProjectRooms, useProjectRooms } from '../hooks/useProjectRooms';
import { useRoomReview } from '../hooks/useRoomReview';
import { roomForBackground, roomName, visibleActions } from '../utils/roomReview';
import { RoomReviewChecks } from './roomReview/RoomReviewChecks';
import { RecordedChecklist } from './roomReview/RoomReviewChecklist';
import { RoomLayoutView } from './roomReview/RoomLayoutView';
import { RoomReviewDecisions } from './roomReview/RoomReviewDecisions';
import { RoomStateChips, RoomReviewStatus } from './roomReview/RoomReviewStatus';
import { RoomViews } from './roomReview/RoomViews';

const small = 'h-auto px-2 py-0.5 text-xs';

/**
 * RC4 E2-3: the Environment Owner's review of the Bible room a background sheet is bound to (design §4.10), on the
 * Sheets step's background row. Self-contained: it reads its own data through the E2-2 API.
 *
 * It renders nothing only for the documented "not here" cases: the review is off (the E2-2 gate's 404 `not_found`)
 * or this background has no Bible room. Any other failure is shown (E2-3 safeguard 3).
 */
export function RoomReviewPanel({ projectId, backgroundId }: { projectId: string; backgroundId: string }) {
  const { t } = useLanguage();
  const rooms = useProjectRooms(projectId);
  if (rooms.status === 'loading' || rooms.status === 'unavailable') return null;
  if (rooms.status === 'error') {
    return (
      <div
        role="alert"
        className="flex flex-wrap items-center gap-2 rounded border border-red-200 p-2 text-xs text-red-700 dark:border-red-800 dark:text-red-300"
        data-testid={`room-review-rooms-error-${backgroundId}`}
      >
        <span>{t('rc3_bible_error_rooms')}</span>
        <Button variant="outline" className={small} onClick={rooms.reload}>
          {t('rc3_bible_retry')}
        </Button>
      </div>
    );
  }
  const binding = roomForBackground(rooms.rooms, backgroundId);
  if (!binding) return null;
  return <RoomReview projectId={projectId} backgroundId={backgroundId} binding={binding} />;
}

function RoomReview({
  projectId,
  backgroundId,
  binding,
}: {
  projectId: string;
  backgroundId: string;
  binding: Rc3BibleProjectRoom;
}) {
  const { t, language } = useLanguage();
  const [open, setOpen] = useState(false);
  const room = useRoomReview(
    { root: binding.root, envId: binding.envId, roomId: binding.roomId },
    () => invalidateProjectRooms(projectId)
  );
  const name = roomName(room.review?.room?.name ?? binding.roomName, language) || binding.roomId;
  // RC4 E2-4b: a read the owner takes into the wall-order edit (`n` makes each "Use in editor" a new request).
  const [incomingRead, setIncomingRead] = useState<{ read: Rc3BibleViewRead; n: number } | null>(null);
  const canUseRead =
    Boolean(room.review?.canDecide) &&
    (room.review ? visibleActions(room.review) : []).some((a) => a === 'propose_objects' || a === 'edit_draft_objects');

  return (
    <div className="space-y-2 rounded border border-gray-200 p-2 text-xs dark:border-gray-700" data-testid={`room-review-${backgroundId}`}>
      <button
        type="button"
        className="flex w-full flex-wrap items-center gap-2 text-left"
        aria-expanded={open}
        aria-controls={`room-review-body-${backgroundId}`}
        onClick={() => setOpen(!open)}
        data-testid={`room-review-toggle-${backgroundId}`}
      >
        {open ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
        <span className="font-bold text-gray-800 dark:text-gray-200">{t('rc3_bible_title')}</span>
        <span className="text-gray-700 dark:text-gray-300">{name}</span>
        {room.load === 'loading' ? (
          <Loader2 className="h-3 w-3 animate-spin text-gray-500" aria-label={t('rc3_bible_loading')} />
        ) : (
          <RoomStateChips review={room.review} fallbackApproval={binding.roomApproval} />
        )}
      </button>

      {open && (
        <div id={`room-review-body-${backgroundId}`} className="space-y-3" data-testid={`room-review-body-${backgroundId}`}>
          {room.load === 'loading' && <p className="text-gray-600 dark:text-gray-400">{t('rc3_bible_loading')}</p>}
          {room.load === 'empty' && (
            <div className="flex flex-wrap items-center gap-2" data-testid="room-review-empty">
              <span className="text-gray-600 dark:text-gray-400">{t('rc3_bible_empty')}</span>
              <Button variant="outline" className={small} onClick={() => void room.reload()}>
                {t('rc3_bible_reload')}
              </Button>
            </div>
          )}
          {room.load === 'error' && (
            <div role="alert" className="flex flex-wrap items-center gap-2 text-red-700 dark:text-red-300" data-testid="room-review-error">
              <span>{t('rc3_bible_error_load')}</span>
              <Button variant="outline" className={small} onClick={() => void room.reload()}>
                {t('rc3_bible_retry')}
              </Button>
            </div>
          )}
          {room.load === 'ready' && room.review && (
            <>
              <RoomReviewStatus review={room.review} />
              <RoomReviewChecks titleKey="rc3_bible_checks_title" checks={room.review.checks?.current ?? []} testId="room-review-checks-current" />
              {room.review.checks?.pending && (
                <RoomReviewChecks
                  titleKey="rc3_bible_checks_pending_title"
                  checks={room.review.checks.pending}
                  testId="room-review-checks-pending"
                />
              )}
              <RoomLayoutView review={room.review} />
              {room.review.viewsEnabled && (
                // RC4 E2-6: the room's views; a view action can change the checks above, so the review is re-read.
                <RoomViews
                  target={{ root: binding.root, envId: binding.envId, roomId: binding.roomId }}
                  onChanged={() => void room.refresh()}
                  onUseRead={(read) => setIncomingRead((prev) => ({ read, n: (prev?.n ?? 0) + 1 }))}
                  canUseRead={canUseRead}
                  // RC4 E2-4b QA-F1: a room decision (a layout edit, a revert, an approved change) re-reads the views.
                  refreshKey={`${room.review.decisionVersion}|${room.review.currentVersion?.version ?? ''}`}
                />
              )}
              <RecordedChecklist checklist={room.review.reviewChecklist} />
              <RoomReviewDecisions
                review={room.review}
                submission={room.submission}
                decide={room.decide}
                retry={room.retry}
                reload={room.reload}
                incomingRead={incomingRead}
              />
            </>
          )}
        </div>
      )}
    </div>
  );
}
