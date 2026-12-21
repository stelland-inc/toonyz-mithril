'use client';

import { useState } from 'react';
import { ChevronDown, ChevronRight, Loader2 } from 'lucide-react';

import { Button } from '@/features/studio/StudioButton';
import { Disclosure } from '@/features/studio/Workspace';
import { NativeSelect } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import type { RoomPage } from '@/lib/rc4/roomRecords';
import { useRoomRecords, type RoomRecordsState } from '../../hooks/useRoomRecords';
import { CountQuestion } from './CountQuestion';
import { PackEditor } from './PackEditor';
import { PackImportPanel } from './PackImportPanel';
import { PlacePackPanel } from './PlacePackPanel';
import { WorldBuilder } from './WorldBuilder';
import { RoomDecisionBar } from './RoomDecisionBar';
import { RoomPlan } from './RoomPlan';
import { RoomObjectCard, RoomWall } from './RoomWall';
import { constraintWords, roomTitle, textOf } from './roomWords';

const small = 'h-auto px-2 py-0.5 text-xs';

/**
 * S3-302: the room page, in place of the room review, views and place-set panels when the server's `roomRecords`
 * switch is on. The owner sees the room wall by wall with every value's origin and a schematic plan, accepts a wall's
 * suggestions, answers count questions, sees what still blocks approval, and approves or discards the pending version.
 * A project with no room record yet can bring an existing Background Bible room in as suggestions.
 *
 * It renders nothing while the list is first read and when room records are off here (404 `room_records_off`). Any
 * other failure is shown.
 */
export function RoomRecordPage({ projectId, runId = null }: { projectId: string; runId?: string | null }) {
  const { t } = useLanguage();
  const rooms = useRoomRecords(projectId);
  const [open, setOpen] = useState(false);
  if (rooms.status === 'loading' || rooms.status === 'off' || rooms.status === 'forbidden') return null;
  if (rooms.status === 'error' || !rooms.list) {
    return (
      <div
        role="alert"
        className="flex flex-wrap items-center gap-2 rounded border p-2 text-xs border-status-failed/30 text-status-failed"
        data-testid="room-record-list-error"
      >
        <span>{t('rc4_room_error_list')}</span>
        <Button variant="outline" className={small} onClick={rooms.reloadList}>
          {t('rc4_room_retry')}
        </Button>
      </div>
    );
  }
  return (
    <div className="space-y-2 rounded border p-2 text-xs border-line" data-testid="room-record-page">
      <button
        type="button"
        className="flex w-full flex-wrap items-center gap-2 text-left"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        data-testid="room-record-toggle"
      >
        {open ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
        <span className="font-bold text-ink">{t('rc4_room_title')}</span>
        {rooms.page && <RoomStatus page={rooms.page} />}
      </button>
      {open && <RoomRecordBody rooms={rooms} projectId={projectId} runId={runId} />}
    </div>
  );
}

function RoomStatus({ page }: { page: RoomPage }) {
  const { t, language } = useLanguage();
  return (
    <span className="flex flex-wrap items-center gap-2" data-testid="room-record-status">
      <span className="text-ink-muted">{roomTitle(page, t, language)}</span>
      <span className={page.approved != null ? 'text-status-completed' : 'text-ink-subtle'}>
        {page.approved != null
          ? interpolate(t('rc4_room_status_approved'), { n: page.approved })
          : t('rc4_room_status_not_approved')}
      </span>
      {page.pending != null && (
        <span className="text-status-draft">{interpolate(t('rc4_room_status_pending'), { n: page.pending })}</span>
      )}
    </span>
  );
}

function RoomRecordBody({ rooms, projectId, runId }: { rooms: RoomRecordsState; projectId: string; runId: string | null }) {
  const { t, language } = useLanguage();
  const list = rooms.list!;
  const notice = rooms.notice && (
    <p
      role={rooms.notice.tone === 'error' ? 'alert' : 'status'}
      className={rooms.notice.tone === 'error' ? 'text-status-failed' : 'text-status-completed'}
      data-testid="room-record-notice"
    >
      {t(rooms.notice.key)}
    </p>
  );

  if (list.records.length === 0) {
    return (
      <div className="space-y-2" data-testid="room-record-import">
        <p className="text-ink">{t('rc4_room_empty')}</p>
        {notice}
        {list.rooms.length === 0 ? (
          <p className="text-ink-muted">{t('rc4_room_import_none')}</p>
        ) : (
          <>
            <p className="text-ink-muted">{t('rc4_room_import_intro')}</p>
            <ul className="space-y-1">
              {list.rooms.map((room) => (
                <li key={`${room.envId}/${room.roomId}`} className="flex flex-wrap items-center gap-2">
                  <span className="text-ink">{textOf(room.name, language) || t('rc4_room_unnamed')}</span>
                  {room.currentVersion != null && (
                    <span className="text-ink-subtle">{interpolate(t('rc4_room_import_version'), { n: room.currentVersion })}</span>
                  )}
                  <Button
                    variant="outline"
                    className={small}
                    disabled={rooms.busy !== null}
                    onClick={() => void rooms.importRoom(room.envId, room.roomId)}
                    data-testid={`room-import-${room.envId}-${room.roomId}`}
                  >
                    {t('rc4_room_import_button')}
                  </Button>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-3" data-testid="room-record-body">
      {list.records.length > 1 && (
        <label className="flex flex-wrap items-center gap-2 text-ink-muted">
          {t('rc4_room_pick')}
          <NativeSelect
            value={rooms.selected ?? ''}
            onChange={(event) => rooms.select(event.target.value || null)}
            data-testid="room-record-pick"
          >
            {list.records.map((record) => (
              <option key={record.roomKey} value={record.roomKey}>
                {roomTitle(record, t, language)}
              </option>
            ))}
          </NativeSelect>
        </label>
      )}
      {notice}
      {rooms.busy && (
        <p className="flex items-center gap-1 text-ink-muted" role="status">
          <Loader2 className="h-3 w-3 animate-spin" /> {t('rc4_room_working')}
        </p>
      )}
      {rooms.load === 'loading' && <p className="text-ink-muted">{t('rc4_room_loading')}</p>}
      {rooms.load === 'error' && (
        <div role="alert" className="flex flex-wrap items-center gap-2 text-status-failed" data-testid="room-record-error">
          <span>{t('rc4_room_error_load')}</span>
          <Button variant="outline" className={small} onClick={rooms.reloadRecord}>
            {t('rc4_room_retry')}
          </Button>
        </div>
      )}
      {rooms.load === 'gone' && <p className="text-ink-muted">{t('rc4_room_gone')}</p>}
      {rooms.load === 'ready' && rooms.page && <RoomRecordContent rooms={rooms} page={rooms.page} projectId={projectId} runId={runId} />}
    </div>
  );
}

function RoomRecordContent({ rooms, page, projectId, runId }: { rooms: RoomRecordsState; page: RoomPage; projectId: string; runId: string | null }) {
  const { t, language } = useLanguage();
  if (page.state !== 'ready') {
    return <p className="text-ink-muted">{t(page.state === 'broken' ? 'rc4_room_state_broken' : 'rc4_room_state_closed')}</p>;
  }
  const busy = rooms.busy !== null;
  return (
    <>
      {page.questions.map((question) => (
        <CountQuestion
          // A fresh reading starts the ticks again.
          key={`${question.questionId}:${page.decisions}`}
          page={page}
          question={question}
          busy={busy}
          onKeep={(keep) => void rooms.answerCount(question.questionId, keep)}
        />
      ))}
      {page.walls.map((wall) => (
        <RoomWall key={wall.wallId} wall={wall} busy={busy} onAccept={() => void rooms.acceptWall(wall.wallId)} />
      ))}
      {page.unplaced.length > 0 && (
        <section className="space-y-1" data-testid="room-unplaced">
          <h4 className="font-bold text-ink">{t('rc4_room_unplaced_title')}</h4>
          <ul className="space-y-1">
            {page.unplaced.map((object) => (
              <RoomObjectCard key={object.objectId} object={object} />
            ))}
          </ul>
        </section>
      )}
      {/* Owner, 18 Dec 2026: no room layout to draw any more; a place says which places it opens onto instead. A room
          whose record already holds a layout keeps it here, folded: its approval still asks about it. */}
      {page.pack && (
        <Disclosure title={t('rc4_room_old_layout')} variant="inline" bodyClassName="space-y-3">
        <p className="text-ink-muted">{t('rc4_room_old_layout_hint')}</p>
        <RoomPlan page={page} />
        <WorldBuilder
          projectId={projectId}
          runId={runId}
          page={page}
          pack={page.pack}
          records={rooms.list?.records ?? []}
          editable={Boolean(page.available?.approve) && !busy}
          onSet={(kind, value, also) => void rooms.setPack(kind, value, also)}
          onDecide={(action, kind, entryId) => void rooms.decidePack(action, kind, entryId)}
          onConfirmView={(viewId) => void rooms.confirmView(viewId)}
          review={
            <PlacePackPanel
              page={page}
              pack={page.pack}
              records={rooms.list?.records ?? []}
              pending={page.pending != null}
              busy={busy}
              onDecide={(action, kind, entryId) => void rooms.decidePack(action, kind, entryId)}
              onSet={(kind, value) => void rooms.setPack(kind, value)}
            />
          }
        />
        {page.available?.approve && (
          <PackEditor
            projectId={projectId}
            page={page}
            records={rooms.list?.records ?? []}
            busy={busy}
            onStart={(joinRoomKey) => void rooms.startPack(joinRoomKey)}
            onSet={(kind, value) => void rooms.setPack(kind, value)}
          />
        )}
        {page.available?.approve && (
          <PackImportPanel
            projectId={projectId}
            roomKey={page.roomKey}
            records={rooms.list?.records ?? []}
            busy={busy}
            onImport={(placeKey, worldRoomId, linked, create) => void rooms.importPack(placeKey, worldRoomId, linked, create)}
          />
        )}
        </Disclosure>
      )}
      {page.constraints.length > 0 && (
        <section className="space-y-1" data-testid="room-constraints">
          <h4 className="font-bold text-ink">{t('rc4_room_constraints_title')}</h4>
          <ul className="list-disc pl-4 text-ink">
            {page.constraints.map((constraint) => (
              <li key={constraint.constraintId}>{constraintWords(page, constraint, t, language)}</li>
            ))}
          </ul>
        </section>
      )}
      <RoomDecisionBar
        key={`${page.roomKey}:${page.decisions}`}
        page={page}
        busy={busy}
        onDecide={(action, reason) => void rooms.decide(action, reason)}
      />
    </>
  );
}
