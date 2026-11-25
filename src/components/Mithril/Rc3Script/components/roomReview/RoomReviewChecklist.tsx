'use client';

import { Textarea, cn } from '@/ui';
import { StatusPill } from '@/features/studio/Workspace';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import { RC3_BIBLE_CHECKLIST_ITEMS, type Rc3BibleChecklist } from '@/lib/rc3/rc3Bible';
import { checklistItemKey, checklistProblems, type ChecklistDraft } from '../../utils/roomReview';

const sectionTitle = 'text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-subtle';
/** One answer of an item (ok / issue): a pill that lights up while its radio is checked. */
const choice =
  'inline-flex cursor-pointer items-center gap-2 rounded-full border border-line px-3 py-1.5 text-small text-ink-muted transition-colors duration-200 ' +
  'hover:border-line-strong hover:text-ink has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-brand-strong/60 has-[:disabled]:cursor-not-allowed has-[:disabled]:opacity-50';
const radio = 'size-3.5 cursor-pointer accent-brand disabled:cursor-not-allowed';

/** RC4 E2-3: the checklist recorded with the room's approval, or "none" (E2-D4). */
export function RecordedChecklist({ checklist }: { checklist: Rc3BibleChecklist | null }) {
  const { t } = useLanguage();
  return (
    <div className="space-y-2.5" data-testid="room-review-checklist">
      <div className={sectionTitle}>{t('rc3_bible_checklist_title')}</div>
      {!checklist ? (
        <p className="text-small text-ink-muted">{t('rc3_bible_checklist_none')}</p>
      ) : (
        <>
          <p className="text-[12px] text-ink-subtle">
            {interpolate(t('rc3_bible_checklist_recorded'), { n: checklist.version, by: checklist.by })}
          </p>
          <ul className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-white/[0.02]">
            {RC3_BIBLE_CHECKLIST_ITEMS.map((item) => {
              const entry = checklist.items?.[item];
              return (
                <li key={item} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3.5 py-2.5">
                  <span className="text-small text-ink">{t(checklistItemKey(item))}</span>
                  {entry?.status === 'issue' ? (
                    <StatusPill tone="failed">{t('rc3_bible_issue')}</StatusPill>
                  ) : entry?.status === 'ok' ? (
                    <StatusPill tone="ready">{t('rc3_bible_ok')}</StatusPill>
                  ) : (
                    <span className="font-semibold text-ink-subtle">-</span>
                  )}
                  {entry?.note && <span className="basis-full text-[12px] leading-snug text-ink-muted">{entry.note}</span>}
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
    <fieldset className="space-y-3" data-testid="room-review-checklist-form" disabled={disabled}>
      <legend className={cn(sectionTitle, 'mb-3')}>{t('rc3_bible_checklist_title')}</legend>
      {RC3_BIBLE_CHECKLIST_ITEMS.map((item) => {
        const entry = draft[item] ?? { status: null, note: '' };
        const set = (patch: Partial<typeof entry>) => onChange({ ...draft, [item]: { ...entry, ...patch } });
        const label = t(checklistItemKey(item));
        return (
          <div key={item} className="space-y-2.5 rounded-xl border border-line bg-white/[0.02] px-3.5 py-3" data-testid={`checklist-item-${item}`}>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <span className="min-w-[10rem] text-small font-medium text-ink">{label}</span>
              <div className="flex flex-wrap items-center gap-2">
                <label className={cn(choice, 'has-[:checked]:border-status-completed/40 has-[:checked]:bg-status-completed/10 has-[:checked]:text-status-completed')}>
                  <input
                    type="radio"
                    className={radio}
                    name={`checklist-${item}`}
                    aria-label={`${label}: ${t('rc3_bible_ok')}`}
                    checked={entry.status === 'ok'}
                    onChange={() => set({ status: 'ok' })}
                  />
                  {t('rc3_bible_ok')}
                </label>
                <label className={cn(choice, 'has-[:checked]:border-status-failed/40 has-[:checked]:bg-status-failed/10 has-[:checked]:text-status-failed')}>
                  <input
                    type="radio"
                    className={radio}
                    name={`checklist-${item}`}
                    aria-label={`${label}: ${t('rc3_bible_issue')}`}
                    checked={entry.status === 'issue'}
                    onChange={() => set({ status: 'issue' })}
                  />
                  {t('rc3_bible_issue')}
                </label>
              </div>
            </div>
            {entry.status === 'issue' && (
              <Textarea
                autoGrow
                rows={2}
                maxRows={6}
                aria-label={`${label}: ${t('rc3_bible_issue_note')}`}
                placeholder={t('rc3_bible_issue_note')}
                className="px-3.5 py-2.5 text-small"
                value={entry.note}
                onChange={(e) => set({ note: e.target.value })}
              />
            )}
            {problems[item] === 'note_required' && (
              <p className="text-xs text-status-draft">{t('rc3_bible_checklist_note_required')}</p>
            )}
          </div>
        );
      })}
      {Object.values(problems).includes('missing') && (
        <p className="text-small text-ink-muted" data-testid="checklist-missing">
          {t('rc3_bible_checklist_missing')}
        </p>
      )}
    </fieldset>
  );
}
