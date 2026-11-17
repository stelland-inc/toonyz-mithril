'use client';

import { Loader2 } from 'lucide-react';

import { Button } from '@/features/studio/StudioButton';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import type { Rc3SeriesSheetOffer } from '@/lib/rc3/rc3SeriesAssets';

import type { UseRc3SeriesAssets } from '../hooks/useRc3SeriesAssets';

/**
 * Audit P2.5 (SER-05): the sheet another episode of the series drew for this ID, used with no
 * redraw. Shown only on a row that has no drawn sheet of its own.
 */
export function SeriesSheetOffer({
  offer,
  series,
  onUsed,
}: {
  offer: Rc3SeriesSheetOffer;
  series: UseRc3SeriesAssets;
  onUsed: () => void;
}) {
  const { t } = useLanguage();
  const busy = series.busy === offer.entityId;
  const error = series.error?.entityId === offer.entityId ? series.error.message : null;
  const episode = offer.fromEpisode ?? '?';
  return (
    <div
      className="mt-2 flex flex-wrap items-center gap-3 rounded-lg border p-2 border-brand-strong/30 bg-brand/15"
      data-testid={`series-offer-${offer.entityId}`}
    >
      <img src={offer.imageRef} alt="" className="h-14 w-14 rounded object-contain" />
      <div className="min-w-0 text-xs text-ink-muted">
        <div>
          {offer.source === 'canon' ? t('rc3_series_sheet_from_canon') : interpolate(t('rc3_series_sheet_from'), { episode })}
          {offer.approved && <span className="ml-2 font-bold text-status-completed">{t('rc3_series_sheet_approved')}</span>}
        </div>
        <div className="font-mono text-[11px] text-ink-subtle">{offer.fromIds.join(', ')}</div>
        {error && <div className="text-status-failed">{error}</div>}
      </div>
      <Button
        className="h-auto gap-2 px-3 py-1.5 text-xs"
        disabled={busy || series.busy !== null}
        onClick={() => {
          void series.apply(offer).then((ok) => {
            if (ok) onUsed();
          });
        }}
      >
        {busy && <Loader2 className="h-3 w-3 animate-spin" />}
        {offer.source === 'canon' ? t('rc3_series_sheet_use_canon') : interpolate(t('rc3_series_sheet_use'), { episode })}
      </Button>
    </div>
  );
}

/** Audit P2.5: how many of this episode's IDs recur in the series, and how many have a sheet there. */
export function SeriesJoinLine({ series }: { series: UseRc3SeriesAssets }) {
  const { t } = useLanguage();
  const join = series.assets?.join;
  if (!series.assets?.seriesId || !join) return null;
  return (
    <p className="text-xs text-ink-muted" data-testid="series-join">
      {interpolate(t('rc3_series_join'), {
        recurring: join.recurring,
        ids: join.ids,
        withSheet: join.recurringWithSheet,
        offers: series.assets.offers.length,
      })}
    </p>
  );
}
