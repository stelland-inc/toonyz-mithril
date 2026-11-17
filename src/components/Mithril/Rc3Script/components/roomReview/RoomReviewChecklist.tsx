'use client';

import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import { RC3_BIBLE_CHECKLIST_ITEMS, type Rc3BibleChecklist } from '@/lib/rc3/rc3Bible';
import { checklistItemKey, checklistProblems, type ChecklistDraft } from '../../utils/roomReview';

const field =
  'w-full rounded border border-gray-300 bg-white px-1 py-0.5 text-xs text-gray-900 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100';

/** RC4 E2-3: the checklist recorded with the room's approval, or "none" (E2-D4). */
export function RecordedChecklist({ checklist }: { checklist: Rc3BibleChecklist | null }) {
  const { t } = useLanguage();
  return (
    <div className="space-y-1" data-testid="room-review-checklist">
      <div className="font-semibold">{t('rc3_bible_checklist_title')}</div>
      {!checklist ? (
        <p className="text-gray-600 dark:text-gray-400">{t('rc3_bible_checklist_none')}</p>
      ) : (
        <>
          <p className="text-gray-600 dark:text-gray-400">
            {interpolate(t('rc3_bible_checklist_recorded'), { n: checklist.version, by: checklist.by })}
          </p>
          <ul className="space-y-0.5">
            {RC3_BIBLE_CHECKLIST_ITEMS.map((item) => {
              const entry = checklist.items?.[item];
              return (
                <li key={item} className="flex flex-wrap gap-x-2">
                  <span>{t(checklistItemKey(item))}</span>
                  <span className="font-semibold">
                    {entry?.status === 'issue' ? t('rc3_bible_issue') : entry?.status === 'ok' ? t('rc3_bible_ok') : '-'}
                  </span>
                  {entry?.note && <span className="text-gray-600 dark:text-gray-400">{entry.note}</span>}
                </li>
              );
            })}
          </ul>
        </>
      )}
    </div>
  );
}

/** RC4 E2-3: the five-item review checklist an approval needs (design §4.10; E2-1 Q2). Each item is ok or issue, and
 * an issue needs a note. Guidance only: the server checks it again. */
export function ChecklistForm({
  draft,
  onChange,
  disabled,
}: {
  draft: ChecklistDraft;
  onChange: (next: ChecklistDraft) => void;
  disabled?: boolean;
}) {
  const { t } = useLanguage();
  const problems = checklistProblems(draft);
  return (
    <fieldset className="space-y-2" data-testid="room-review-checklist-form" disabled={disabled}>
      <legend className="font-semibold">{t('rc3_bible_checklist_title')}</legend>
      {RC3_BIBLE_CHECKLIST_ITEMS.map((item) => {
        const entry = draft[item] ?? { status: null, note: '' };
        const set = (patch: Partial<typeof entry>) => onChange({ ...draft, [item]: { ...entry, ...patch } });
        const label = t(checklistItemKey(item));
        return (
          <div key={item} className="space-y-1" data-testid={`checklist-item-${item}`}>
            <div className="flex flex-wrap items-center gap-3">
              <span className="min-w-[10rem]">{label}</span>
              <label className="flex items-center gap-1">
                <input
                  type="radio"
                  name={`checklist-${item}`}
                  aria-label={`${label}: ${t('rc3_bible_ok')}`}
                  checked={entry.status === 'ok'}
                  onChange={() => set({ status: 'ok' })}
                />
                {t('rc3_bible_ok')}
              </label>
              <label className="flex items-center gap-1">
                <input
                  type="radio"
                  name={`checklist-${item}`}
                  aria-label={`${label}: ${t('rc3_bible_issue')}`}
                  checked={entry.status === 'issue'}
                  onChange={() => set({ status: 'issue' })}
                />
                {t('rc3_bible_issue')}
              </label>
            </div>
            {entry.status === 'issue' && (
              <textarea
                aria-label={`${label}: ${t('rc3_bible_issue_note')}`}
                className={field}
                rows={2}
                value={entry.note}
                onChange={(e) => set({ note: e.target.value })}
              />
            )}
            {problems[item] === 'note_required' && (
              <p className="text-amber-700 dark:text-amber-400">{t('rc3_bible_checklist_note_required')}</p>
            )}
          </div>
        );
      })}
      {Object.values(problems).includes('missing') && (
        <p className="text-gray-600 dark:text-gray-400" data-testid="checklist-missing">
          {t('rc3_bible_checklist_missing')}
        </p>
      )}
    </fieldset>
  );
}
