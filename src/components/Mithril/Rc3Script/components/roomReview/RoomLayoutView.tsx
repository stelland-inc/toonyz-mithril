'use client';

import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import type { Rc3BibleObjectChange, Rc3BibleRoomReview } from '@/lib/rc3/rc3Bible';
import { changes, fromVersion, inSlot, SLOTS, type EditorObject, type WallSlot } from '../../utils/roomLayout';

export const SLOT_KEYS: Record<WallSlot, TranslationKey> = {
  N: 'rc3_bible_layout_wall_n',
  E: 'rc3_bible_layout_wall_e',
  S: 'rc3_bible_layout_wall_s',
  W: 'rc3_bible_layout_wall_w',
  none: 'rc3_bible_layout_wall_none',
};

const CHANGE_KEYS: Record<Rc3BibleObjectChange['change'], TranslationKey> = {
  added: 'rc3_bible_layout_change_added',
  removed: 'rc3_bible_layout_change_removed',
  moved: 'rc3_bible_layout_change_moved',
  reordered: 'rc3_bible_layout_change_reordered',
  essential: 'rc3_bible_layout_change_essential',
  permanence: 'rc3_bible_layout_change_permanence',
};

const chip = 'rounded-full px-2 py-0.5 text-xs';

/** One object's chips: essential, permanence, anchored. */
export function ObjectChips({ object }: { object: EditorObject }) {
  const { t } = useLanguage();
  return (
    <>
      {object.continuityEssential && (
        <span className={`${chip} bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200`}>{t('rc3_bible_layout_essential')}</span>
      )}
      <span className={`${chip} bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200`}>{object.permanence}</span>
      {object.anchored && (
        <span className={`${chip} bg-blue-100 text-blue-800 dark:bg-blue-900/40 dark:text-blue-300`} title={t('rc3_bible_layout_anchored_hint')}>
          {t('rc3_bible_layout_anchored')}
        </span>
      )}
    </>
  );
}

/** RC4 E2-4: what changed between two layouts, as one line per change. */
export function LayoutChanges({ items, names, testId }: { items: Rc3BibleObjectChange[]; names: Record<string, string>; testId: string }) {
  const { t } = useLanguage();
  if (items.length === 0) return <p className="text-gray-600 dark:text-gray-400" data-testid={testId}>{t('rc3_bible_layout_no_changes')}</p>;
  const show = (value: unknown) =>
    value == null ? '-' : typeof value === 'object' ? JSON.stringify(value).replace(/[{}"]/g, '') : String(value);
  return (
    <ul className="space-y-0.5" data-testid={testId}>
      {items.map((c) => (
        <li key={`${c.objectId}-${c.change}`} className="flex flex-wrap gap-x-2">
          <span className="font-semibold">{names[c.objectId] ?? c.objectId}</span>
          <span>{t(CHANGE_KEYS[c.change])}</span>
          <span className="font-mono text-gray-600 dark:text-gray-400">
            {show(c.from)} → {show(c.to)}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** RC4 E2-4: the room's objects by wall (read-only), and what a pending version would change. */
export function RoomLayoutView({ review }: { review: Rc3BibleRoomReview }) {
  const { t } = useLanguage();
  const current = fromVersion(review.currentVersion);
  const pending = review.pendingVersion ? fromVersion(review.pendingVersion) : null;
  const names = Object.fromEntries([...current, ...(pending ?? [])].map((o) => [o.key, o.name]));
  return (
    <div className="space-y-2" data-testid="room-review-layout">
      <div className="font-semibold">{t('rc3_bible_layout_title')}</div>
      {current.length === 0 ? (
        <p className="text-gray-600 dark:text-gray-400" data-testid="room-review-layout-empty">{t('rc3_bible_layout_empty')}</p>
      ) : (
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
          {SLOTS.map((slot) => {
            const items = inSlot(current, slot);
            if (slot === 'none' && items.length === 0) return null;
            return (
              <div key={slot} className="rounded border border-gray-200 p-1 dark:border-gray-700" data-testid={`layout-slot-${slot}`}>
                <div className="font-semibold">{t(SLOT_KEYS[slot])}</div>
                <ol className="space-y-0.5">
                  {items.map((o) => (
                    <li key={o.key} className="flex flex-wrap items-center gap-1">
                      {o.order != null && <span className="font-mono">{o.order}.</span>}
                      <span>{o.name}</span>
                      <ObjectChips object={o} />
                    </li>
                  ))}
                </ol>
              </div>
            );
          })}
        </div>
      )}
      {pending && review.pendingVersion && (
        <div className="space-y-1 rounded border border-amber-200 p-2 dark:border-amber-800" data-testid="room-review-layout-pending">
          <div className="font-semibold">{interpolate(t('rc3_bible_layout_pending_changes'), { n: review.pendingVersion.version })}</div>
          <LayoutChanges items={review.pendingVersion.changes ?? changes(current, pending)} names={names} testId="room-review-layout-pending-changes" />
        </div>
      )}
    </div>
  );
}
