'use client';

import { useCallback, useEffect, useState } from 'react';

import {
  fetchRc3SeriesAssets,
  applyRc3SeriesSheet,
  type Rc3SeriesAssets,
  type Rc3SeriesSheetOffer,
  type Rc3SeriesSheetReference,
} from '@/lib/rc3/rc3SeriesAssets';

export interface UseRc3SeriesAssets {
  assets: Rc3SeriesAssets | null;
  /** The entity a "use" is running for, or null. */
  busy: string | null;
  error: { entityId: string; message: string } | null;
  offerFor: (entityId: string) => Rc3SeriesSheetOffer | null;
  /**
   * The series sheet of this person at another age, for a draw to anchor on (never offered for reuse). A canon offer
   * counts as one (spec D4): the master sheet's age is unknown.
   */
  referenceFor: (entityId: string) => Rc3SeriesSheetReference | null;
  /** The offer a batch reuses: an episode's own sheet, never a canon one. */
  reuseFor: (entityId: string) => Rc3SeriesSheetOffer | null;
  apply: (offer: Rc3SeriesSheetOffer) => Promise<boolean>;
}

/**
 * Audit P2.5: sheets other episodes of the series drew for this project's IDs. Off (no request)
 * unless the backend runs series assets. `refreshKey` re-reads when this project's sheets change.
 */
export function useRc3SeriesAssets(projectId: string | null, enabled: boolean, refreshKey = ''): UseRc3SeriesAssets {
  const [assets, setAssets] = useState<Rc3SeriesAssets | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<UseRc3SeriesAssets['error']>(null);

  const load = useCallback(async () => {
    if (!projectId || !enabled) return;
    try {
      setAssets(await fetchRc3SeriesAssets(projectId));
    } catch {
      setAssets(null);
    }
  }, [projectId, enabled]);

  useEffect(() => {
    setAssets(null);
    void load();
  }, [load, refreshKey]);

  const offerFor = useCallback(
    (entityId: string) => assets?.offers.find((offer) => offer.entityId === entityId) ?? null,
    [assets]
  );

  const reuseFor = useCallback(
    (entityId: string) => {
      const offer = offerFor(entityId);
      return offer && offer.source !== 'canon' ? offer : null;
    },
    [offerFor]
  );

  const referenceFor = useCallback(
    (entityId: string): Rc3SeriesSheetReference | null => {
      const own = assets?.references?.find((reference) => reference.entityId === entityId);
      if (own) return own;
      const offer = offerFor(entityId);
      if (!offer || offer.source !== 'canon' || offer.kind !== 'character') return null;
      return {
        entityId,
        fromProjectId: offer.fromProjectId,
        fromEpisode: offer.fromEpisode,
        fromId: offer.fromIds[0] ?? entityId,
        docId: offer.docId,
        imageRef: offer.imageRef,
        approved: offer.approved,
      };
    },
    [assets, offerFor]
  );

  const apply = useCallback(
    async (offer: Rc3SeriesSheetOffer) => {
      if (!projectId) return false;
      setBusy(offer.entityId);
      setError(null);
      try {
        await applyRc3SeriesSheet(projectId, offer);
        await load();
        return true;
      } catch (err) {
        setError({ entityId: offer.entityId, message: err instanceof Error ? err.message : 'Request failed' });
        return false;
      } finally {
        setBusy(null);
      }
    },
    [projectId, load]
  );

  return { assets, busy, error, offerFor, reuseFor, referenceFor, apply };
}
