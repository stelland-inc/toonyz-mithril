'use client';

import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type Translate, type TranslationKey } from '@/lib/i18n';
import type { Rc3BibleObjectChange, Rc3BibleRoomReview } from '@/lib/rc3/rc3Bible';
import { changes, fromVersion, inSlot, slotOf, SLOTS, type EditorObject, type WallSlot } from '../../utils/roomLayout';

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

// RC4 E2-4.1 (F3): the labels of the stored enum values; the values themselves never change.
export const PERMANENCE_KEYS: Readonly<Record<string, TranslationKey>> = {
  fixed: 'rc3_bible_permanence_fixed',
  movable: 'rc3_bible_permanence_movable',
  temporary: 'rc3_bible_permanence_temporary',
};
export const CATEGORY_KEYS: Readonly<Record<string, TranslationKey>> = {
  decor: 'rc3_bible_category_decor',
  fixture: 'rc3_bible_category_fixture',
  functional: 'rc3_bible_category_functional',
  furniture: 'rc3_bible_category_furniture',
  prop: 'rc3_bible_category_prop',
  structural: 'rc3_bible_category_structural',
  unclassified: 'rc3_bible_category_unclassified',
};

/** A stored value's label; an unknown (or legacy) value is shown as it is. */
export function valueLabel(t: Translate, keys: Readonly<Record<string, TranslationKey>>, value: string): string {
  const key = Object.prototype.hasOwnProperty.call(keys, value) ? keys[value] : undefined;
  return (key && t(key)) || value;
}

/** RC4 E2-4.1 (Q3b): one side of a change, in words (labels only; the change itself is untouched). */
function changeValue(t: Translate, change: Rc3BibleObjectChange['change'], value: unknown): string {
  // A move from or to no wall is a place too; for anything else, no value is "-".
  if (change === 'moved') return t(SLOT_KEYS[slotOf({ against: (value ?? null) as EditorObject['against'] })]);
  if (value == null) return '-';
  switch (change) {
    case 'added':
    case 'removed': {
      const place = value as { against?: string | null; order?: number | null };
      const slot = slotOf({ against: (place.against ?? null) as EditorObject['against'] });
      return slot === 'none' || place.order == null
        ? t(SLOT_KEYS[slot])
        : interpolate(t('rc3_bible_layout_place'), { wall: t(SLOT_KEYS[slot]), order: place.order });
    }
    case 'essential':
      return t(value ? 'rc3_bible_yes' : 'rc3_bible_no');
    case 'permanence':
      return valueLabel(t, PERMANENCE_KEYS, String(value));
    default:
      return typeof value === 'object' ? JSON.stringify(value).replace(/[{}"]/g, '') : String(value);
  }
}

const chip = 'rounded-full px-2 py-0.5 text-xs';

/** One object's chips: essential, permanence, anchored. */
export function ObjectChips({ object }: { object: EditorObject }) {
  const { t } = useLanguage();
  return (
    <>
      {object.continuityEssential && (
        <span className={`${chip} bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200`}>{t('rc3_bible_layout_essential')}</span>
      )}
      <span className={`${chip} bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200`}>
        {valueLabel(t, PERMANENCE_KEYS, object.permanence)}
      </span>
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
  return (
    <ul className="space-y-0.5" data-testid={testId}>
      {items.map((c) => (
        <li key={`${c.objectId}-${c.change}`} className="flex flex-wrap gap-x-2">
          <span className="font-semibold">{names[c.objectId] || c.objectId}</span>
          <span>{t(CHANGE_KEYS[c.change])}</span>
          <span className="text-gray-600 dark:text-gray-400">
            {changeValue(t, c.change, c.from)} → {changeValue(t, c.change, c.to)}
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
