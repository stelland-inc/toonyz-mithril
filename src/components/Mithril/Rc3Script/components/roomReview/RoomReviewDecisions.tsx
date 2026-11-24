'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { RefreshCw, RotateCcw } from 'lucide-react';

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/shadcnUI/AlertDialog';
import { Button, Field, NativeSelect, Textarea, cn } from '@/ui';
import { FormActions, UnsavedNote } from '@/features/studio/Workspace';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import type { Rc3BibleRoomReview, Rc3BibleUiAction, Rc3BibleViewRead } from '@/lib/rc3/rc3Bible';
import { useLayoutEditor } from '../../hooks/useLayoutEditor';
import type { DecisionFields, Submission } from '../../hooks/useRoomReview';
import { payload } from '../../utils/roomLayout';
import {
  checklistComplete,
  checklistPayload,
  errorKey,
  openChecks,
  visibleActions,
  type ChecklistDraft,
} from '../../utils/roomReview';
import { ChecklistForm } from './RoomReviewChecklist';
import { WallOrderEditor } from './WallOrderEditor';

const sectionTitle = 'text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-subtle';
const prose = 'px-3.5 py-2.5 text-small';

const ACTION_KEYS: Record<Rc3BibleUiAction, TranslationKey> = {
  select_master: 'rc3_bible_action_select_master',
  approve: 'rc3_bible_action_approve',
  approve_change: 'rc3_bible_action_approve_change',
  reject_recommendation: 'rc3_bible_action_reject_recommendation',
  revert: 'rc3_bible_action_revert',
  propose_objects: 'rc3_bible_action_propose_objects',
  edit_draft_objects: 'rc3_bible_action_edit_draft_objects',
  withdraw_change: 'rc3_bible_action_withdraw_change',
};
const CONFIRMED: readonly Rc3BibleUiAction[] = ['approve', 'revert', 'withdraw_change']; // E2-3 Q9; E2-4 withdraw
const EDITS: readonly Rc3BibleUiAction[] = ['propose_objects', 'edit_draft_objects']; // RC4 E2-4

interface Props {
  review: Rc3BibleRoomReview;
  submission: Submission;
  decide: (action: Rc3BibleUiAction, fields: DecisionFields) => Promise<boolean>;
  retry: () => Promise<void>;
  reload: () => Promise<void>;
  /** RC4 E2-4b: a view read the owner takes into the wall-order edit (a new `n` for each request). */
  incomingRead?: { read: Rc3BibleViewRead; n: number } | null;
}

/** RC4 E2-3: the owner's decision forms (only what the server allows now), the answer to the last submission, and the
 * decision log. What the owner typed is kept through a conflict; it resets only after a decision is recorded.
 * RC4 E2-4b: a read taken in opens the layout edit the room allows and adds its suggestions; nothing is saved until
 * the owner saves. */
export function RoomReviewDecisions({ review, submission, decide, retry, reload, incomingRead }: Props) {
  const { t } = useLanguage();
  const actions = visibleActions(review);
  const [form, setForm] = useState<Rc3BibleUiAction | null>(null);
  const [reason, setReason] = useState('');
  const [group, setGroup] = useState('');
  const [checklist, setChecklist] = useState<ChecklistDraft>({});
  const [overrideReason, setOverrideReason] = useState('');
  const [revertTo, setRevertTo] = useState<string>('');
  const [confirming, setConfirming] = useState(false);
  const [changeKind, setChangeKind] = useState<'correction' | 'renovation'>('correction');
  // RC4 E2-4: the wall-order edit of the current version; it lives here so a reload keeps unsaved edits (safeguard 3).
  const editor = useLayoutEditor(review.currentVersion);
  const editing = form != null && EDITS.includes(form);
  // RC4 E2-4.1 (F2, A+): saving a whole layout that undoes or replaces another change needs an explicit confirmation.
  const confirmOverwrite = editing && editor.overwrites.length > 0;

  // RC4 E2-4b: open the edit the room allows and take the read's suggestions in, once per request.
  const takenRead = useRef<number | null>(null);
  const [readTaken, setReadTaken] = useState(false);
  const applyRead = editor.applyRead;
  const editAction = EDITS.find((a) => actions.includes(a)) ?? null;
  useEffect(() => {
    if (!incomingRead || takenRead.current === incomingRead.n || !review.canDecide || !editAction) return;
    takenRead.current = incomingRead.n;
    setForm(editAction);
    applyRead(incomingRead.read);
    setReadTaken(true);
  }, [incomingRead, review.canDecide, editAction, applyRead]);

  const busy = submission.status === 'submitting';
  const blocked = submission.status === 'conflict' || submission.status === 'retryable';
  const candidates =
    review.room?.masterSelection?.candidates?.length
      ? review.room.masterSelection.candidates
      : Object.keys(review.evidence ?? {}).sort();
  const pendingNumber = review.pendingVersion?.version ?? null;
  const checksFor = form === 'approve_change' ? review.checks.pending : review.checks.current;
  const needsOverride = openChecks(checksFor).length > 0;

  const resetEditor = editor.reset;
  const reset = useCallback(() => {
    setForm(null);
    setReason('');
    setGroup('');
    setChecklist({});
    setOverrideReason('');
    setRevertTo('');
    setChangeKind('correction');
    setReadTaken(false);
    resetEditor();
  }, [resetEditor]);

  const ready = (() => {
    if (!form || !reason.trim() || busy || blocked) return false;
    if (form === 'select_master') return Boolean(group);
    if (form === 'approve' || form === 'approve_change') {
      if (!checklistComplete(checklist)) return false;
      if (needsOverride && !overrideReason.trim()) return false;
      return form === 'approve' || pendingNumber != null;
    }
    if (form === 'revert') return revertTo !== '';
    if (editing) return editor.dirty && editor.problems.length === 0;
    return true;
  })();

  const fields = (): DecisionFields => {
    const base: DecisionFields = { reason: reason.trim() };
    if (form === 'select_master') return { ...base, group };
    if (form === 'approve' || form === 'approve_change') {
      return {
        ...base,
        checklist: checklistPayload(checklist),
        ...(needsOverride ? { overrideReason: overrideReason.trim() } : {}),
        ...(form === 'approve_change' && pendingNumber != null ? { version: pendingNumber } : {}),
      };
    }
    if (form === 'revert') return { ...base, to: Number(revertTo) };
    if (editing) return { ...base, objects: payload(editor.objects), kind: changeKind };
    return base;
  };

  const submit = async () => {
    if (!form || !ready) return;
    if (editing) editor.markSent();
    const ok = await decide(form, fields());
    if (ok) setConfirming(false);
  };

  // A recorded decision clears the form; anything else keeps it (a conflict keeps what the owner typed).
  const recorded = submission.status === 'success' ? submission.result : null;
  useEffect(() => {
    if (recorded) reset();
  }, [recorded, reset]);

  return (
    <div className="space-y-4" data-testid="room-review-decisions">
      <SubmissionBanner submission={submission} retry={retry} reload={reload} />

      {!review.canDecide ? (
        <p className="rounded-xl border border-line bg-white/[0.02] px-3.5 py-3 text-small text-ink-muted" data-testid="room-review-read-only">
          {t('rc3_bible_read_only')}
        </p>
      ) : actions.length > 0 ? (
        // Each action opens its own form below; the open one stays highlighted.
        <div className="flex flex-wrap gap-2" data-testid="room-review-actions">
          {actions.map((action) => (
            <Button
              key={action}
              variant="secondary"
              size="sm"
              className={cn(form === action && 'border-brand-strong/60 bg-brand/15 text-brand-strong hover:bg-brand/20')}
              aria-pressed={form === action}
              disabled={busy}
              onClick={() => setForm(form === action ? null : action)}
            >
              {t(ACTION_KEYS[action])}
            </Button>
          ))}
        </div>
      ) : null}

      {form && review.canDecide && actions.includes(form) && (
        <div className="space-y-5 rounded-2xl border border-line bg-white/[0.02] p-4" data-testid={`room-review-form-${form}`}>
          {form === 'select_master' && (
            <fieldset className="space-y-3">
              <legend className={cn(sectionTitle, 'mb-3')}>{t('rc3_bible_action_select_master')}</legend>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 md:grid-cols-4">
                {candidates.map((g) => {
                  const pictures = (review.views ?? []).filter((v) => v.evidenceGroup === g && v.imageRef);
                  return (
                    <label
                      key={g}
                      className={cn(
                        'flex cursor-pointer flex-col overflow-hidden rounded-2xl border bg-black/20 transition-[border-color,box-shadow,opacity] duration-200',
                        group === g
                          ? 'border-brand-strong/60 shadow-[0_0_0_3px_rgb(var(--m-brand)/0.18)]'
                          : 'border-line opacity-90 hover:border-line-strong hover:opacity-100'
                      )}
                      data-testid={`master-group-${g}`}
                    >
                      <span className="flex items-center gap-2 px-3 py-2.5 text-small font-medium text-ink">
                        <input
                          type="radio"
                          name="master-group"
                          className="size-3.5 cursor-pointer accent-brand"
                          aria-label={interpolate(t('rc3_bible_group'), { group: g })}
                          checked={group === g}
                          onChange={() => setGroup(g)}
                        />
                        {interpolate(t('rc3_bible_group'), { group: g })}
                      </span>
                      {pictures.length > 0 ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img src={pictures[0].imageRef ?? ''} alt={interpolate(t('rc3_bible_group'), { group: g })} className="aspect-video w-full object-cover" />
                      ) : (
                        <span className="flex aspect-video items-center justify-center border-t border-line px-3 text-center text-xs text-ink-subtle">
                          {t('rc3_bible_no_views')}
                        </span>
                      )}
                    </label>
                  );
                })}
              </div>
            </fieldset>
          )}

          {(form === 'approve' || form === 'approve_change') && (
            <>
              {form === 'approve_change' && pendingNumber != null && (
                <p className="text-small font-semibold text-ink">{interpolate(t('rc3_bible_pending_version'), { n: pendingNumber })}</p>
              )}
              <ChecklistForm draft={checklist} onChange={setChecklist} disabled={busy} />
              {needsOverride && (
                <Field label={t('rc3_bible_override_reason')}>
                  <Textarea
                    autoGrow
                    rows={2}
                    maxRows={8}
                    aria-label={t('rc3_bible_override_reason')}
                    className={prose}
                    value={overrideReason}
                    onChange={(e) => setOverrideReason(e.target.value)}
                  />
                </Field>
              )}
            </>
          )}

          {form === 'revert' && (
            <Field label={t('rc3_bible_revert_to')}>
              <NativeSelect value={revertTo} onChange={(e) => setRevertTo(e.target.value)} aria-label={t('rc3_bible_revert_to')}>
                <option value="" />
                <option value="0">{t('rc3_bible_revert_before_all')}</option>
                {[...(review.decisions ?? [])]
                  .sort((a, b) => b.n - a.n)
                  .map((d) => (
                    <option key={d.n} value={String(d.n)}>
                      {`${d.n}. ${d.kind}`}
                    </option>
                  ))}
              </NativeSelect>
            </Field>
          )}

          {editing && (
            <>
              <p className="text-small text-ink-muted" data-testid="layout-edit-outcome">
                {form === 'propose_objects'
                  ? interpolate(t('rc3_bible_layout_outcome_pending'), { n: review.currentVersion?.version ?? '-' })
                  : t('rc3_bible_layout_outcome_draft')}
              </p>
              {readTaken && (
                <p className="rounded-xl border border-brand-strong/30 bg-brand/10 px-3.5 py-2.5 text-small text-brand-strong" data-testid="layout-edit-read-applied">
                  {t('rc3_bible_read_applied')}
                </p>
              )}
              <WallOrderEditor editor={editor} disabled={busy} />
              <Field label={t('rc3_bible_layout_kind')} className="sm:max-w-xs">
                <NativeSelect
                  value={changeKind}
                  aria-label={t('rc3_bible_layout_kind')}
                  onChange={(e) => setChangeKind(e.target.value as 'correction' | 'renovation')}
                >
                  <option value="correction">{t('rc3_bible_layout_kind_correction')}</option>
                  <option value="renovation">{t('rc3_bible_layout_kind_renovation')}</option>
                </NativeSelect>
              </Field>
            </>
          )}

          {form === 'withdraw_change' && pendingNumber != null && (
            <p className="text-small text-ink" data-testid="withdraw-target">
              {interpolate(t('rc3_bible_layout_withdraw_target'), { n: pendingNumber })}
            </p>
          )}

          <Field label={t('rc3_bible_reason')}>
            <Textarea
              autoGrow
              rows={2}
              maxRows={8}
              className={prose}
              value={reason}
              aria-label={t('rc3_bible_reason')}
              onChange={(e) => setReason(e.target.value)}
            />
          </Field>

          <FormActions status={editing && editor.dirty ? <UnsavedNote>{t('studio_form_unsaved')}</UnsavedNote> : null}>
            <Button variant="ghost" size="sm" disabled={busy} onClick={reset}>
              {t('rc3_bible_cancel')}
            </Button>
            <Button
              size="sm"
              loading={busy}
              disabled={!ready}
              onClick={() => (CONFIRMED.includes(form) || confirmOverwrite ? setConfirming(true) : void submit())}
              data-testid="room-review-submit"
            >
              {busy ? t('rc3_bible_submitting') : t('rc3_bible_submit')}
            </Button>
          </FormActions>
        </div>
      )}

      <AlertDialog open={confirming} onOpenChange={(open) => !busy && setConfirming(open)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t('rc3_bible_confirm_title')}</AlertDialogTitle>
            <AlertDialogDescription>
              {editing
                ? interpolate(t('rc3_bible_confirm_overwrite'), {
                    n: editor.latestVersion ?? '-',
                    from: editor.rebasedFrom ?? '-',
                    count: editor.overwrites.length,
                  })
                : form === 'revert'
                  ? interpolate(t('rc3_bible_confirm_revert'), { n: revertTo || '0' })
                  : form === 'withdraw_change'
                    ? interpolate(t('rc3_bible_confirm_withdraw'), { n: pendingNumber ?? '-' })
                    : interpolate(t('rc3_bible_confirm_approve'), { n: review.currentVersion?.version ?? '-' })}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={busy}>{t('rc3_bible_cancel')}</AlertDialogCancel>
            <AlertDialogAction
              disabled={!ready}
              data-testid="room-review-confirm"
              onClick={(e) => {
                e.preventDefault();
                void submit();
              }}
            >
              {t('rc3_bible_confirm')}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <DecisionLog review={review} />
    </div>
  );
}

function SubmissionBanner({ submission, retry, reload }: Pick<Props, 'submission' | 'retry' | 'reload'>) {
  const { t } = useLanguage();
  const box = 'space-y-2.5 rounded-xl border px-3.5 py-3 text-small';
  switch (submission.status) {
    case 'success': {
      const n = submission.result?.decision?.n;
      return (
        <p className={cn(box, 'border-status-completed/30 bg-status-completed/10 text-status-completed')} role="status" data-testid="room-review-success">
          {submission.result?.unchanged || n == null ? t('rc3_bible_success_unchanged') : interpolate(t('rc3_bible_success'), { n })}
        </p>
      );
    }
    case 'conflict':
      return (
        <div className={cn(box, 'border-status-failed/30 bg-status-failed/10 text-status-failed')} role="alert" data-testid="room-review-conflict">
          <p>{interpolate(t('rc3_bible_conflict'), { n: submission.currentDecisionVersion ?? '?' })}</p>
          <Button variant="secondary" size="sm" onClick={() => void reload()} data-testid="room-review-reload">
            <RefreshCw aria-hidden />
            {t('rc3_bible_reload')}
          </Button>
        </div>
      );
    case 'retryable':
      return (
        <div className={cn(box, 'border-status-draft/30 bg-status-draft/10 text-status-draft')} role="alert" data-testid="room-review-retryable">
          <p>{t('rc3_bible_retryable')}</p>
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" size="sm" onClick={() => void retry()} data-testid="room-review-try-again">
              <RotateCcw aria-hidden />
              {t('rc3_bible_try_again')}
            </Button>
            <Button variant="ghost" size="sm" onClick={() => void reload()}>
              <RefreshCw aria-hidden />
              {t('rc3_bible_reload')}
            </Button>
          </div>
        </div>
      );
    case 'frozen':
    case 'forbidden':
    case 'invalid':
      return (
        <div className={cn(box, 'border-status-failed/30 bg-status-failed/10 text-status-failed')} role="alert" data-testid={`room-review-${submission.status}`}>
          <p>{t(errorKey(submission.code))}</p>
          {submission.status === 'invalid' && submission.message && (
            <p className="text-xs text-ink-muted">{submission.message}</p>
          )}
        </div>
      );
    default:
      return null;
  }
}

function DecisionLog({ review }: { review: Rc3BibleRoomReview }) {
  const { t } = useLanguage();
  const log = [...(review.decisions ?? [])].sort((a, b) => b.n - a.n);
  return (
    <div className="space-y-2.5" data-testid="room-review-log">
      <div className={sectionTitle}>{t('rc3_bible_log_title')}</div>
      {log.length === 0 ? (
        <p className="text-small text-ink-muted">{t('rc3_bible_log_empty')}</p>
      ) : (
        <ol className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-white/[0.02]">
          {log.map((d) => (
            <li key={d.n} className="flex flex-col gap-0.5 px-3.5 py-2.5 sm:flex-row sm:flex-wrap sm:items-baseline sm:gap-x-3">
              <span className="font-mono text-xs font-medium text-ink">
                {d.n}. {d.kind}
              </span>
              <span className="text-xs text-ink-subtle">
                {d.by} · {d.at}
              </span>
              <span className="text-small text-ink-muted">{d.reason}</span>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
