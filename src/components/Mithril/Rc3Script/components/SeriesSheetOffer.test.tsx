// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { offerRowKind, type Rc3SeriesSheetOffer } from '@/lib/rc3/rc3SeriesAssets';
import type { UseRc3SeriesAssets } from '../hooks/useRc3SeriesAssets';
import { SeriesJoinLine, SeriesSheetOffer } from './SeriesSheetOffer';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

afterEach(cleanup);

const OFFER: Rc3SeriesSheetOffer = {
  entityId: 'C_NARIN_ADULT',
  entityKey: 'C:narin',
  kind: 'character',
  fromProjectId: 'ep1',
  fromEpisode: 1,
  fromIds: ['C_NARIN'],
  docId: 'd1',
  imageRef: 'https://cdn/narin.png',
  approved: true,
};

function series(overrides: Partial<UseRc3SeriesAssets> = {}): UseRc3SeriesAssets {
  return {
    assets: { seriesId: 's1', offers: [OFFER], join: { ids: 4, recurring: 3, recurringWithSheet: 2 } },
    busy: null,
    error: null,
    offerFor: () => OFFER,
    apply: vi.fn(async () => true),
    ...overrides,
  };
}

describe('SeriesSheetOffer (audit P2.5)', () => {
  it('uses the series sheet and refreshes the sheets after it', async () => {
    const s = series();
    const onUsed = vi.fn();
    render(
      <LanguageProvider>
        <SeriesSheetOffer offer={OFFER} series={s} onUsed={onUsed} />
      </LanguageProvider>
    );
    expect(screen.getByText(t('rc3_series_sheet_approved'))).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: interpolate(t('rc3_series_sheet_use'), { episode: 1 }) }));
    expect(s.apply).toHaveBeenCalledWith(OFFER);
    await waitFor(() => expect(onUsed).toHaveBeenCalled());
  });

  it('shows the error and does not refresh when the offer is gone', async () => {
    const onUsed = vi.fn();
    const s = series({
      apply: vi.fn(async () => false),
      error: { entityId: 'C_NARIN_ADULT', message: 'That series sheet is no longer offered for this ID' },
    });
    render(
      <LanguageProvider>
        <SeriesSheetOffer offer={OFFER} series={s} onUsed={onUsed} />
      </LanguageProvider>
    );
    expect(screen.getByText('That series sheet is no longer offered for this ID')).toBeTruthy();
    fireEvent.click(screen.getByRole('button'));
    await waitFor(() => expect(s.apply).toHaveBeenCalled());
    expect(onUsed).not.toHaveBeenCalled();
  });

  it('reports the join and maps a place to the background row', () => {
    render(
      <LanguageProvider>
        <SeriesJoinLine series={series()} />
      </LanguageProvider>
    );
    expect(screen.getByTestId('series-join').textContent).toBe(
      interpolate(t('rc3_series_join'), { recurring: 3, ids: 4, withSheet: 2, offers: 1 })
    );
    expect(offerRowKind({ ...OFFER, kind: 'place' })).toBe('background');
    expect(offerRowKind(OFFER)).toBe('character');
  });
});
