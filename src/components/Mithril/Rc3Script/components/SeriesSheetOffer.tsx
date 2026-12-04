'use client';

import { Loader2 } from 'lucide-react';

import { Button } from '@/features/studio/StudioButton';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import type { Rc3SeriesSheetOffer } from '@/lib/rc3/rc3SeriesAssets';

import type { UseRc3SeriesAssets } from '../hooks/useRc3SeriesAssets';

/**
 * Audit P2.5 (SER-05): the sheet another project of the series drew for the same person, prop or
 * place, used with no redraw. Shown only on a row that has no drawn sheet of its own.
 * M1 U6 (C7): Step 3 calls it "another project" (다른 작품), with no name or number, and shows none
 * of the other project's internal IDs.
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
  return (
    <div
      className="mt-2 flex flex-wrap items-center gap-3 rounded-lg border p-2 border-brand-strong/30 bg-brand/15"
      data-testid={`series-offer-${offer.entityId}`}
    >
      <img src={offer.imageRef} alt="" className="h-14 w-14 rounded object-contain" />
      <div className="min-w-0 text-xs text-ink-muted">
        <div>
          {offer.source === 'canon' ? t('rc3_series_sheet_from_canon') : t('rc3_series_sheet_from')}
          {offer.approved && <span className="ml-2 font-bold text-status-completed">{t('rc3_series_sheet_approved')}</span>}
        </div>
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
        {offer.source === 'canon' ? t('rc3_series_sheet_use_canon') : t('rc3_series_sheet_use')}
      </Button>
    </div>
  );
}

/** Audit P2.5: how many of this project's names recur in other projects of the series, and how many have a sheet there. */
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
