'use client';

import { useState } from 'react';
import { CircleCheck, Info, Loader2, RefreshCw, TriangleAlert } from 'lucide-react';

import { useLanguage } from '@/contexts/LanguageContext';
import { Button } from '@/features/studio/StudioButton';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import { canResync, factSyncShown, type FactSyncItem, type FactSyncLayer } from '@/lib/rc4/factSync';
import { cn } from '@/ui';
import { useFactSync } from '../hooks/useFactSync';
import type { Rc3StoryboardEditResult } from '../hooks/useRc3StoryboardEdit';
import { shotLabel } from '../utils/shotLabels';

/**
 * Slice 6 (fact authority, 2026-12-15): the outputs of this episode made from approved details that have changed since,
 * each with what changed and what would fix it, in plain words. Shown only while the server says fact synchronisation
 * runs (`enabled`); off, nothing draws and the page is as before.
 *
 * The one fix it runs is free: checking a storyboard frame's words again against the details approved now (`onResync`).
 * Every paid fix is only named, marked paid, with where to start it: nothing paid starts from here.
 */

/** The most items listed; the rest are counted. */
const MOST_SHOWN = 30;

const NOTE = 'flex items-start gap-2 rounded-2xl border px-4 py-3 text-sm';
const TONES = {
  ready: 'border-status-completed/30 bg-status-completed/10 text-ink',
  warn: 'border-status-draft/30 bg-status-draft/10 text-ink',
  quiet: 'border-line bg-white/[0.02] text-ink-muted',
} as const;

type ResyncNote = 'done' | 'needsRewrite' | 'approveDirection' | 'failed';

const RESYNC_NOTES: Record<ResyncNote, TranslationKey> = {
  done: 'rc4_fs_resync_done',
  needsRewrite: 'rc4_fs_resync_needs_rewrite',
  approveDirection: 'rc4_fs_resync_approve_direction',
  failed: 'rc4_fs_resync_failed',
};

/** The server's refusal codes of the free check, each with its own note (review R-9); anything else: try again. */
const RESYNC_REFUSALS: Readonly<Record<string, ResyncNote>> = {
  resync_needs_rewrite: 'needsRewrite',
  resync_direction_not_approved: 'approveDirection',
};

export interface FactSyncPanelProps {
  enabled: boolean;
  projectId: string;
  runId: string;
  directionId: string;
  storyboardId: string;
  /** With a plan, its clips and finished videos are read too. */
  planId?: string | null;
  /** The layers this page lists. */
  layers: readonly FactSyncLayer[];
  /** Changes when something the answer depends on changed (a frame rewritten, a picture or a clip made). */
  refresh: unknown;
  /** The free check of one frame's words (the storyboard edit's `resync`); without it no button is shown. */
  onResync?: (shotId: string) => Promise<Rc3StoryboardEditResult>;
  testId?: string;
}

export function FactSyncPanel({
  enabled,
  projectId,
  runId,
  directionId,
  storyboardId,
  planId = null,
  layers,
  refresh,
  onResync,
  testId = 'fact-sync',
}: FactSyncPanelProps) {
  const { t } = useLanguage();
  const { report, failed, again } = useFactSync(projectId, runId, directionId, storyboardId, planId, enabled, refresh);
  const [busyShot, setBusyShot] = useState<string | null>(null);
  const [notes, setNotes] = useState<Record<string, ResyncNote>>({});

  if (!enabled) return null;

  if (failed) {
    return (
      <div role="status" data-testid={testId} data-state="failed" className={cn(NOTE, TONES.quiet, 'items-center justify-between')}>
        <span className="flex items-start gap-2">
          <Info aria-hidden className="mt-0.5 size-4 shrink-0" />
          {t('rc4_fs_failed')}
        </span>
        <Button variant="outline" size="sm" className="gap-1.5" onClick={again} data-testid={`${testId}-again`}>
          <RefreshCw aria-hidden className="size-3.5" />
          {t('rc4_fs_check_again')}
        </Button>
      </div>
    );
  }
  if (!report) {
    return (
      <p role="status" data-testid={testId} data-state="reading" className={cn(NOTE, TONES.quiet)}>
        <Loader2 aria-hidden className="mt-0.5 size-4 shrink-0 animate-spin" />
        {t('rc4_fs_reading')}
      </p>
    );
  }

  const mine = report.items.filter((i) => layers.includes(i.layer));
  const shown = factSyncShown(report, layers);
  // Nothing of these layers made yet: nothing to say.
  if (mine.length === 0) return null;
  if (shown.length === 0) {
    return (
      <p role="status" data-testid={testId} data-state="current" className={cn(NOTE, TONES.ready)}>
        <CircleCheck aria-hidden className="mt-0.5 size-4 shrink-0 text-status-completed" />
        {t('rc4_fs_all_current')}
      </p>
    );
  }

  const handleResync = async (shotId: string) => {
    if (!onResync) return;
    setBusyShot(shotId);
    const result = await onResync(shotId);
    setBusyShot(null);
    const note: ResyncNote = result.success
      ? 'done'
      : (result.code && Object.hasOwn(RESYNC_REFUSALS, result.code) ? RESYNC_REFUSALS[result.code] : 'failed');
    setNotes((n) => ({ ...n, [shotId]: note }));
    if (result.success) again();
  };

  const label = (item: FactSyncItem, index: number) =>
    item.layer === 'direction'
      ? t('rc4_fs_layer_direction')
      : item.layer === 'cut'
        ? `${t('rc4_fs_layer_cut')} ${index + 1}`
        : `${t(`rc4_fs_layer_${item.layer}` as TranslationKey)} · ${shotLabel(t, item.id)}`;

  const cuts = shown.filter((i) => i.layer === 'cut');
  const anyStale = shown.some((i) => i.status === 'stale');

  return (
    <section
      role={anyStale ? 'alert' : 'status'}
      data-testid={testId}
      data-state={anyStale ? 'stale' : 'unknown'}
      className={cn(NOTE, anyStale ? TONES.warn : TONES.quiet, 'flex-col items-stretch gap-3')}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-2">
          <TriangleAlert aria-hidden className={cn('mt-0.5 size-4 shrink-0', anyStale ? 'text-status-draft' : '')} />
          <div className="space-y-1">
            <p className={cn('font-semibold', anyStale ? 'text-status-draft' : 'text-ink')}>{t('rc4_fs_title')}</p>
            <p className="text-ink-muted">{t('rc4_fs_intro')}</p>
          </div>
        </div>
        <Button variant="outline" size="sm" className="shrink-0 gap-1.5" onClick={again} data-testid={`${testId}-again`}>
          <RefreshCw aria-hidden className="size-3.5" />
          {t('rc4_fs_check_again')}
        </Button>
      </div>
      <ul className="space-y-2">
        {shown.slice(0, MOST_SHOWN).map((item) => {
          const key = `${item.layer}:${item.id}`;
          const note = item.layer === 'frame' ? notes[item.id] : undefined;
          return (
            <li
              key={key}
              data-testid={`${testId}-item`}
              data-layer={item.layer}
              data-id={item.id}
              data-status={item.status}
              className="space-y-1.5 rounded-xl border border-line bg-white/[0.02] px-3 py-2.5"
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium text-ink">{label(item, cuts.indexOf(item))}</span>
                <span
                  className={cn(
                    'rounded-full px-2 py-0.5 text-xs font-semibold',
                    item.status === 'stale' ? 'bg-status-draft/15 text-status-draft' : 'bg-white/[0.06] text-ink-muted'
                  )}
                >
                  {t(item.status === 'stale' ? 'rc4_fs_status_stale' : 'rc4_fs_status_unknown')}
                </span>
                {item.finalVideo && (
                  <span data-testid={`${testId}-final`} className="text-xs font-semibold text-status-draft">
                    {t('rc4_fs_final_video')}
                  </span>
                )}
              </div>
              <p className="text-ink-muted">
                {interpolate(t('rc4_fs_changed'), {
                  list: item.kinds.map((kind) => t(`rc4_fs_kind_${kind}` as TranslationKey)).join(', '),
                })}
              </p>
              {item.offers.length > 0 && (
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="text-ink-muted">{t('rc4_fs_fix_with')}</span>
                  {item.offers.map((offer) =>
                    offer.action === 'recompile_frame' && onResync && canResync(item) ? (
                      <Button
                        key={offer.action}
                        variant="outline"
                        size="sm"
                        className="gap-1.5"
                        disabled={busyShot !== null}
                        onClick={() => handleResync(item.id)}
                        data-testid={`${testId}-resync-${item.id}`}
                      >
                        {busyShot === item.id && <Loader2 aria-hidden className="size-3.5 animate-spin" />}
                        {t('rc4_fs_offer_recompile_frame')} ({t('rc4_fs_free')})
                      </Button>
                    ) : (
                      <span
                        key={offer.action}
                        data-testid={`${testId}-offer`}
                        data-action={offer.action}
                        data-paid={offer.paid ? 'true' : 'false'}
                        className="rounded-full border border-line px-2 py-0.5 text-ink-muted"
                      >
                        {t(`rc4_fs_offer_${offer.action}` as TranslationKey)} ({t(offer.paid ? 'rc4_fs_paid' : 'rc4_fs_free')})
                      </span>
                    )
                  )}
                </div>
              )}
              {note && (
                <p role="status" data-testid={`${testId}-resync-note`} data-note={note} className="text-xs text-ink">
                  {t(RESYNC_NOTES[note])}
                </p>
              )}
            </li>
          );
        })}
      </ul>
      {shown.length > MOST_SHOWN && (
        <p className="text-xs text-ink-muted">{interpolate(t('rc4_fs_more'), { n: String(shown.length - MOST_SHOWN) })}</p>
      )}
    </section>
  );
}
