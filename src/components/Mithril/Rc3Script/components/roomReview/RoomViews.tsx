'use client';

import { useState } from 'react';
import { Check, ImagePlus, RotateCcw, ScanSearch, ScanText, Wand2, X } from 'lucide-react';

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
import { Button, Field, Spinner, Textarea } from '@/ui';
import { StatusPill, type StatusTone } from '@/features/studio/Workspace';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import {
  RC3_BIBLE_WALLS,
  type Rc3BibleCoverageState,
  type Rc3BibleRoomViews,
  type Rc3BibleView,
  type Rc3BibleViewRead,
  type Rc3BibleWall,
} from '@/lib/rc3/rc3Bible';
import { useImageModelSetting } from '../../../MithrilContext';
import { SwitchAfterFailedDraw } from '../ImageModelField';
import type { RoomTarget } from '../../hooks/useRoomReview';
import { useRoomViews, type ViewSubmission } from '../../hooks/useRoomViews';
import { errorKey } from '../../utils/roomReview';
import {
  canRead,
  checkIsCurrent,
  COVERAGE_KEYS,
  drawBlocker,
  findingKey,
  findingParams,
  findingsOf,
  formatUsd,
  proposalFor,
  readOf,
  suggestionKey,
  suggestionParams,
  usableSuggestions,
  viewKindKey,
  viewStateKey,
  viewsForWall,
  WALL_KEYS,
} from '../../utils/roomViews';

const chip = 'rounded-full border border-line-strong bg-white/[0.04] px-2.5 py-1 text-xs font-medium text-ink-muted';
const prose = 'px-3.5 py-2.5 text-small';
const COVERAGE_TONES: Record<Rc3BibleCoverageState, StatusTone> = { approved: 'ready', drafted: 'blocked', uncovered: 'neutral' };
const APPROVAL_TONES: Record<string, StatusTone> = { approved: 'ready', draft: 'blocked', rejected: 'failed' };

type Confirm =
  | { kind: 'draw'; wall: Rc3BibleWall }
  | { kind: 'check'; viewId: string }
  | { kind: 'read'; viewId: string } // RC4 E2-4b
  | null;

const DONE_KEYS: Record<string, TranslationKey> = {
  draw: 'rc3_bible_views_done_draw',
  check: 'rc3_bible_views_done_check',
  read: 'rc3_bible_views_done_read',
  approve_view: 'rc3_bible_views_done_approve',
  reject_view: 'rc3_bible_views_done_reject',
};

/**
 * RC4 E2-6: the room's views on the owner's review (design §4.7): coverage per wall, each view with its newest check
 * against the layout, a proposal per uncovered wall, and the owner's actions. Drawing and checking are paid: each
 * shows its estimate and runs only after the owner confirms it. Approving a view needs a check of the current layout
 * (and an override reason when the check found something); a frozen room never offers it.
 *
 * RC4 E2-4b: an approved view that faces a wall can be read (paid, confirmed like a check) into suggestions for the
 * layout. "Use in editor" hands the read to the decisions form (`onUseRead`), where the owner reviews and saves it;
 * `canUseRead` says whether the layout can be edited now. `refreshKey` (QA-F1) changes with the room's decisions, and
 * the views are read again when it does.
 */
export function RoomViews({
  target,
  onChanged,
  onUseRead,
  canUseRead = false,
  refreshKey,
}: {
  target: RoomTarget;
  onChanged?: () => void;
  onUseRead?: (read: Rc3BibleViewRead) => void;
  canUseRead?: boolean;
  refreshKey?: string | number | null;
}) {
  const { t } = useLanguage();
  // The model and the price shown are the project's, so a change of picture model reads the views again.
  const { imageModel } = useImageModelSetting();
  const views = useRoomViews(target, onChanged, `${refreshKey ?? ''}|${imageModel ?? ''}`);
  const [notes, setNotes] = useState<Partial<Record<Rc3BibleWall, string>>>({});
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [overrides, setOverrides] = useState<Record<string, string>>({});
  const [confirm, setConfirm] = useState<Confirm>(null);

  if (views.load === 'unavailable') return null;
  if (views.load === 'loading' || !views.data) {
    if (views.load === 'error') {
      return (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-status-failed/30 bg-status-failed/10 px-3.5 py-3 text-small text-status-failed"
          data-testid="room-views-error"
        >
          <span>{t('rc3_bible_views_error_load')}</span>
          <Button variant="secondary" size="sm" onClick={() => void views.reload()}>
            <RotateCcw aria-hidden />
            {t('rc3_bible_retry')}
          </Button>
        </div>
      );
    }
    return (
      <p className="flex items-center gap-2 text-small text-ink-muted">
        <Spinner className="size-3.5" />
        {t('rc3_bible_views_loading')}
      </p>
    );
  }
  const data = views.data;
  const busy = views.submission.status === 'submitting' || views.submission.status === 'retryable';

  const runConfirmed = async () => {
    const current = confirm;
    setConfirm(null);
    if (!current) return;
    if (current.kind === 'draw' && data.models.drawUsd != null) {
      const ok = await views.draw(current.wall, notes[current.wall] ?? '', data.models.drawUsd);
      if (ok) setNotes((n) => ({ ...n, [current.wall]: '' }));
    } else if (current.kind === 'check' && data.models.checkUsd != null) {
      await views.check(current.viewId, data.models.checkUsd);
    } else if (current.kind === 'read' && data.models.readUsd != null) {
      await views.read(current.viewId, data.models.readUsd);
    }
  };

  return (
    <section className="space-y-4" data-testid="room-views">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <p className="text-small font-semibold text-ink">{t('rc3_bible_views_title')}</p>
        <span className="font-label text-[11px] text-ink-subtle" data-testid="room-views-models">
          {interpolate(t('rc3_bible_views_models'), {
            image: data.models.image ?? '-',
            vision: data.models.vision ?? '-',
          })}
        </span>
      </div>
      {data.frozen && (
        <p className="rounded-xl border border-status-draft/30 bg-status-draft/10 px-3.5 py-2.5 text-small text-status-draft" data-testid="room-views-frozen">
          {t('rc3_bible_views_frozen')}
        </p>
      )}
      {!data.canDecide && <p className="text-small text-ink-muted">{t('rc3_bible_read_only')}</p>}

      <div className="grid gap-4 sm:grid-cols-2">
        {RC3_BIBLE_WALLS.map((wall) => {
          const cover = data.coverage?.[wall];
          const proposal = proposalFor(data, wall);
          const note = notes[wall] ?? '';
          const blocker = proposal ? drawBlocker(data, proposal, note) : null;
          return (
            <div key={wall} className="space-y-3 rounded-2xl border border-line bg-white/[0.02] p-4" data-testid={`room-views-wall-${wall}`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-small font-semibold text-ink">{t(WALL_KEYS[wall])}</span>
                {cover && (
                  <StatusPill tone={COVERAGE_TONES[cover.state] ?? 'neutral'} testId={`room-views-coverage-${wall}`}>
                    {t(COVERAGE_KEYS[cover.state])}
                  </StatusPill>
                )}
              </div>
              {viewsForWall(data, wall).map((view) => (
                <ViewCard
                  key={view.viewId}
                  view={view}
                  data={data}
                  busy={busy}
                  reason={reasons[view.viewId] ?? ''}
                  override={overrides[view.viewId] ?? ''}
                  setReason={(value) => setReasons((r) => ({ ...r, [view.viewId]: value }))}
                  setOverride={(value) => setOverrides((o) => ({ ...o, [view.viewId]: value }))}
                  askCheck={() => setConfirm({ kind: 'check', viewId: view.viewId })}
                  askRead={() => setConfirm({ kind: 'read', viewId: view.viewId })}
                  decide={(action) =>
                    void views.decide(action, view.viewId, reasons[view.viewId] ?? '', overrides[view.viewId])
                  }
                  onUseRead={onUseRead}
                  canUseRead={canUseRead}
                />
              ))}
              {proposal && data.canDecide && (
                // One field, so its (paid, confirmed) draw button sits right under it.
                <div className="space-y-3 rounded-xl border border-dashed border-line-strong p-3.5" data-testid={`room-views-proposal-${wall}`}>
                  <p className="text-[12px] leading-snug text-ink-muted">
                    {proposal.expectedObjects.length
                      ? interpolate(t('rc3_bible_views_expected'), {
                          objects: proposal.expectedObjects.map((o) => o.name || o.objectId).join(', '),
                        })
                      : t('rc3_bible_views_nothing_expected')}
                  </p>
                  <Field label={t('rc3_bible_views_note_label')}>
                    <Textarea
                      autoGrow
                      rows={2}
                      maxRows={8}
                      aria-label={t('rc3_bible_views_note_label')}
                      className={prose}
                      maxLength={600}
                      value={note}
                      onChange={(e) => setNotes((n) => ({ ...n, [wall]: e.target.value }))}
                      data-testid={`room-views-note-${wall}`}
                    />
                  </Field>
                  {blocker && (
                    <p className="text-xs text-ink-subtle" data-testid={`room-views-blocker-${wall}`}>
                      {t(blocker)}
                    </p>
                  )}
                  <div className="flex justify-end">
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={Boolean(blocker) || busy}
                      onClick={() => setConfirm({ kind: 'draw', wall })}
                      data-testid={`room-views-draw-${wall}`}
                    >
                      <ImagePlus aria-hidden />
                      {interpolate(t('rc3_bible_views_draw'), { cost: formatUsd(data.models.drawUsd) })}
                    </Button>
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>

      <SubmissionLine submission={views.submission} retry={views.retry} dismiss={views.dismiss} />
      {/* a series' room follows the server, not a project's choice */}
      {target.root.startsWith('projects/') && views.submission.kind === 'draw' && views.submission.code === 'provider_error' && (
        <SwitchAfterFailedDraw />
      )}

      <AlertDialog open={confirm !== null} onOpenChange={(open) => !open && setConfirm(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t('rc3_bible_views_paid_title')}</AlertDialogTitle>
            <AlertDialogDescription data-testid="room-views-confirm-text">
              {confirm?.kind === 'draw'
                ? interpolate(t('rc3_bible_views_confirm_draw'), {
                    wall: t(WALL_KEYS[confirm.wall]),
                    cost: formatUsd(data.models.drawUsd),
                    model: data.models.image ?? '-',
                  })
                : confirm?.kind === 'read'
                  ? interpolate(t('rc3_bible_views_confirm_read'), {
                      cost: formatUsd(data.models.readUsd),
                      model: data.models.vision ?? '-',
                    })
                  : interpolate(t('rc3_bible_views_confirm_check'), {
                      cost: formatUsd(data.models.checkUsd),
                      model: data.models.vision ?? '-',
                    })}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t('rc3_bible_views_cancel')}</AlertDialogCancel>
            <AlertDialogAction onClick={() => void runConfirmed()} data-testid="room-views-confirm">
              {t('rc3_bible_views_confirm')}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  );
}

function ViewCard({
  view,
  data,
  busy,
  reason,
  override,
  setReason,
  setOverride,
  askCheck,
  askRead,
  decide,
  onUseRead,
  canUseRead,
}: {
  view: Rc3BibleView;
  data: Rc3BibleRoomViews;
  busy: boolean;
  reason: string;
  override: string;
  setReason: (value: string) => void;
  setOverride: (value: string) => void;
  askCheck: () => void;
  askRead: () => void;
  decide: (action: 'approve_view' | 'reject_view') => void;
  onUseRead?: (read: Rc3BibleViewRead) => void;
  canUseRead: boolean;
}) {
  const { t } = useLanguage();
  const read = readOf(data, view.viewId);
  const kind = viewKindKey(view);
  const draft = (view.approval?.state ?? 'draft') === 'draft';
  const findings = findingsOf(view);
  const current = checkIsCurrent(view, data.layoutVersion);
  const image = typeof view.imageRef === 'string' && /^https?:\/\//.test(view.imageRef) ? view.imageRef : null;
  const approveDisabled =
    busy || data.frozen || !current || !reason.trim() || (findings.length > 0 && !override.trim());
  return (
    <div className="space-y-3 rounded-xl border border-line bg-white/[0.02] p-3" data-testid={`room-view-${view.viewId}`}>
      {image && (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={image} alt={t('rc3_bible_views_image_alt')} className="aspect-video w-full rounded-lg border border-line object-cover" />
      )}
      {/* The view's chips and its own paid actions (each confirmed with its estimate first). */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          {kind && <span className={chip}>{t(kind)}</span>}
          <StatusPill tone={APPROVAL_TONES[view.approval?.state ?? 'draft'] ?? 'neutral'} testId={`room-view-state-${view.viewId}`}>
            {t(viewStateKey(view))}
          </StatusPill>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {data.canDecide && draft && (
            <Button
              variant="secondary"
              size="sm"
              disabled={busy || data.models.checkUsd == null}
              onClick={askCheck}
              data-testid={`room-view-check-button-${view.viewId}`}
            >
              <ScanSearch aria-hidden />
              {interpolate(t('rc3_bible_views_check'), { cost: formatUsd(data.models.checkUsd) })}
            </Button>
          )}
          {canRead(view) && data.canDecide && (
            // RC4 E2-4b: read an approved view into suggestions (paid; confirmed first).
            <Button
              variant="secondary"
              size="sm"
              disabled={busy || data.models.readUsd == null}
              onClick={askRead}
              data-testid={`room-view-read-button-${view.viewId}`}
            >
              <ScanText aria-hidden />
              {interpolate(t('rc3_bible_views_read'), { cost: formatUsd(data.models.readUsd) })}
            </Button>
          )}
        </div>
      </div>
      {!view.latestCheck ? (
        <p className="text-xs text-ink-subtle">{t('rc3_bible_views_unchecked')}</p>
      ) : (
        <div className="space-y-1.5 text-small" data-testid={`room-view-check-${view.viewId}`}>
          {!current && (
            <p className="text-status-draft">
              {interpolate(t('rc3_bible_views_check_stale'), {
                checked: view.latestCheck.layoutVersion ?? '-',
                current: data.layoutVersion,
              })}
            </p>
          )}
          {findings.length === 0 ? (
            <p className="text-status-completed">{t('rc3_bible_views_findings_none')}</p>
          ) : (
            <ul className="list-disc space-y-0.5 pl-4 text-ink">
              {findings.map((f, i) => (
                <li key={`${f.code}-${i}`}>{interpolate(t(findingKey(f)), findingParams(f))}</li>
              ))}
            </ul>
          )}
          {(view.latestCheck.people ?? 0) > 0 && (
            <p className="text-status-draft">
              {interpolate(t('rc3_bible_views_people'), { n: view.latestCheck.people ?? 0 })}
            </p>
          )}
        </div>
      )}
      {data.canDecide && draft && (
        // The owner's decision on this view: its own small form.
        <div className="space-y-3 border-t border-line pt-3">
          <Field label={t('rc3_bible_views_reason_label')}>
            <Textarea
              autoGrow
              rows={1}
              maxRows={6}
              aria-label={t('rc3_bible_views_reason_label')}
              className={prose}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              data-testid={`room-view-reason-${view.viewId}`}
            />
          </Field>
          {findings.length > 0 && (
            <Field label={t('rc3_bible_views_override_label')}>
              <Textarea
                autoGrow
                rows={1}
                maxRows={6}
                aria-label={t('rc3_bible_views_override_label')}
                className={prose}
                value={override}
                onChange={(e) => setOverride(e.target.value)}
                data-testid={`room-view-override-${view.viewId}`}
              />
            </Field>
          )}
          <div className="flex flex-wrap items-center justify-end gap-2">
            <Button
              variant="ghost"
              size="sm"
              disabled={busy || !reason.trim()}
              onClick={() => decide('reject_view')}
              data-testid={`room-view-reject-${view.viewId}`}
            >
              <X aria-hidden />
              {t('rc3_bible_views_reject')}
            </Button>
            {!data.frozen && (
              <Button
                size="sm"
                disabled={approveDisabled}
                onClick={() => decide('approve_view')}
                data-testid={`room-view-approve-${view.viewId}`}
              >
                <Check aria-hidden />
                {t('rc3_bible_views_approve')}
              </Button>
            )}
          </div>
          {!current && view.latestCheck && <p className="text-xs text-ink-subtle">{t('rc3_bible_views_approve_needs_check')}</p>}
        </div>
      )}
      {read && <ReadResult read={read} canDecide={data.canDecide} onUseRead={onUseRead} canUseRead={canUseRead} />}
    </div>
  );
}

/** RC4 E2-4b: a view's newest read and what it suggests for the layout (as the server derived it). */
function ReadResult({
  read,
  canDecide,
  onUseRead,
  canUseRead,
}: {
  read: Rc3BibleViewRead;
  canDecide: boolean;
  onUseRead?: (read: Rc3BibleViewRead) => void;
  canUseRead: boolean;
}) {
  const { t } = useLanguage();
  const usable = usableSuggestions(read);
  const wallName = (wall: Rc3BibleWall) => t(WALL_KEYS[wall]);
  return (
    <div className="space-y-2.5 rounded-xl border border-brand-strong/30 bg-brand/[0.06] p-3 text-small" data-testid={`room-view-read-${read.viewId}`}>
      <p className="text-xs text-ink-muted">
        {interpolate(t('rc3_bible_read_title'), { at: read.at ?? '-', model: read.model ?? '-' })}
      </p>
      {read.suggestions.length === 0 ? (
        <p className="text-ink-muted">{t('rc3_bible_read_nothing')}</p>
      ) : (
        <ul className="list-disc space-y-0.5 pl-4 text-ink">
          {read.suggestions.map((s) => (
            <li key={s.index} data-testid={`room-view-suggestion-${read.viewId}-${s.index}`} data-kind={s.kind}>
              {interpolate(t(suggestionKey(s)), suggestionParams(s, wallName))}
            </li>
          ))}
        </ul>
      )}
      {canDecide &&
        (usable.length === 0 ? (
          <p className="text-xs text-ink-subtle">{t('rc3_bible_read_use_none')}</p>
        ) : !canUseRead || !onUseRead ? (
          <p className="text-xs text-ink-subtle" data-testid={`room-view-read-unavailable-${read.viewId}`}>
            {t('rc3_bible_read_use_unavailable')}
          </p>
        ) : (
          <Button variant="secondary" size="sm" onClick={() => onUseRead(read)} data-testid={`room-view-read-use-${read.viewId}`}>
            <Wand2 aria-hidden />
            {interpolate(t('rc3_bible_read_use'), { n: usable.length })}
          </Button>
        ))}
    </div>
  );
}

function SubmissionLine({
  submission,
  retry,
  dismiss,
}: {
  submission: ViewSubmission;
  retry: () => Promise<void>;
  dismiss: () => void;
}) {
  const { t } = useLanguage();
  if (submission.status === 'idle') return null;
  if (submission.status === 'submitting') {
    return (
      <p className="flex items-center gap-2 text-small text-ink-muted" role="status" data-testid="room-views-submitting">
        <Spinner className="size-3.5" /> {t('rc3_bible_views_working')}
      </p>
    );
  }
  if (submission.status === 'success') {
    return (
      <p
        className="flex flex-wrap items-center gap-x-2 gap-y-1 rounded-xl border border-status-completed/30 bg-status-completed/10 py-1.5 pl-3.5 pr-1.5 text-small text-status-completed"
        role="status"
        data-testid="room-views-success"
      >
        {submission.kind === 'read' && submission.result?.cached
          ? t('rc3_bible_views_done_read_cached')
          : t(DONE_KEYS[submission.kind ?? ''] ?? 'rc3_bible_views_done_check')}
        {submission.result?.state === 'failed' && ` ${t('rc3_bible_views_replayed_failure')}`}
        <Button variant="ghost" size="sm" className="ml-auto" onClick={dismiss}>
          {t('rc3_bible_views_dismiss')}
        </Button>
      </p>
    );
  }
  if (submission.status === 'retryable') {
    return (
      <div
        role="alert"
        className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-status-failed/30 bg-status-failed/10 px-3.5 py-2.5 text-small text-status-failed"
        data-testid="room-views-retryable"
      >
        <span>{t('rc3_bible_retryable')}</span>
        <Button variant="secondary" size="sm" onClick={() => void retry()}>
          <RotateCcw aria-hidden />
          {t('rc3_bible_retry')}
        </Button>
      </div>
    );
  }
  return (
    <div
      role="alert"
      className="space-y-1.5 rounded-xl border border-status-failed/30 bg-status-failed/10 px-3.5 py-3 text-small text-status-failed"
      data-testid="room-views-refused"
    >
      <p>
        {submission.code === 'cost_changed'
          ? interpolate(t('rc3_bible_views_cost_changed'), { cost: formatUsd(submission.estimateUsd) })
          : t(errorKey(submission.code))}
      </p>
      {submission.message && <p className="text-xs text-ink-muted">{submission.message}</p>}
      {submission.costUsd != null && submission.costUsd > 0 && (
        <p>{interpolate(t('rc3_bible_views_failed_cost'), { cost: formatUsd(submission.costUsd) })}</p>
      )}
      <Button variant="ghost" size="sm" className="-ml-2" onClick={dismiss}>
        {t('rc3_bible_views_dismiss')}
      </Button>
    </div>
  );
}
