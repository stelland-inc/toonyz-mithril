// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { offerRowKind, type Rc3SeriesSheetOffer } from '@/lib/rc3/rc3SeriesAssets';
import type { UseRc3SeriesAssets } from '../hooks/useRc3SeriesAssets';
import { SeriesJoinLine, SeriesSheetOffer } from './SeriesSheetOffer';

const t = (key: Parameters<typeof translate>[0], lang: 'ko' | 'en' = 'ko') => translate(key, lang);

afterEach(() => {
  cleanup();
  window.localStorage.clear();
});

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
    reuseFor: () => OFFER,
    referenceFor: () => null,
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
    fireEvent.click(screen.getByRole('button', { name: t('rc3_series_sheet_use') }));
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

/**
 * M1 U6 (condition C7): Step 3 calls the project a project (작품), never an episode (회차, n화). The offer
 * names the other project only as "another project in the series": no name, no number, and none of its
 * internal IDs on the page.
 */
describe('SeriesSheetOffer and SeriesJoinLine say "project" (M1 U6, C7)', () => {
  /** An offer whose internal IDs and number differ from everything else on the page. */
  const OTHER: Rc3SeriesSheetOffer = {
    entityId: 'C_HERO_PRESENT',
    entityKey: 'C:hero',
    kind: 'character',
    fromProjectId: 'pXy7Qp2LmN9aB3cD4eF5',
    fromEpisode: 7,
    fromIds: ['C_HERO_OLDID', 'C_HERO_TEEN_OLDID'],
    docId: 'sheetDocQ9w8e7',
    imageRef: 'https://cdn/hero.png',
    approved: true,
  };
  const CANON: Rc3SeriesSheetOffer = {
    ...OTHER,
    entityId: 'C_SAGE_PRESENT',
    fromProjectId: 'canonProjZ1x2c3',
    fromEpisode: null,
    fromIds: ['C_SAGE_CANONID'],
    docId: 'canonDocM4n5b6',
    source: 'canon',
  };
  const INTERNAL = [
    OTHER.fromProjectId,
    OTHER.docId,
    OTHER.entityKey,
    ...OTHER.fromIds,
    CANON.fromProjectId,
    CANON.docId,
    ...CANON.fromIds,
  ];

  /** Episode words per language: 회차, 에피소드, "{n}화" (and today's "?화"); episode, ep. */
  const EPISODE_WORDS = {
    ko: [/회차/, /에피소드/, /[0-9?}]\s*화/],
    en: [/\bepisodes?\b/i, /\bep\.?\s*[0-9?{]/i, /\bep\./i],
  } as const;

  function show(lang: 'ko' | 'en', offer: Rc3SeriesSheetOffer = OTHER) {
    window.localStorage.setItem('language_override', lang);
    const s = series({
      assets: { seriesId: 's1', offers: [offer], join: { ids: 9, recurring: 5, recurringWithSheet: 4 } },
      offerFor: () => offer,
    });
    return render(
      <LanguageProvider>
        <SeriesJoinLine series={s} />
        <SeriesSheetOffer offer={offer} series={s} onUsed={() => {}} />
      </LanguageProvider>
    );
  }

  /** The page markup without test IDs (they name this row's own ID, never the other project's). */
  const visibleMarkup = (container: HTMLElement) => container.innerHTML.replace(/\sdata-testid="[^"]*"/g, '');

  for (const lang of ['ko', 'en'] as const) {
    describe(lang.toUpperCase(), () => {
      it('the three rows themselves carry no episode word', () => {
        for (const key of ['rc3_series_sheet_from', 'rc3_series_sheet_use', 'rc3_series_join'] as const) {
          for (const word of EPISODE_WORDS[lang]) expect(t(key, lang)).not.toMatch(word);
        }
      });

      it('renders the "another project" wording and no episode word', () => {
        const { container } = show(lang);
        const offerBox = screen.getByTestId(`series-offer-${OTHER.entityId}`);
        const text = container.textContent ?? '';
        expect(offerBox.textContent).toContain(t('rc3_series_sheet_from', lang));
        expect(screen.getByRole('button', { name: t('rc3_series_sheet_use', lang) })).toBeTruthy();
        expect(screen.getByTestId('series-join').textContent).toBe(
          interpolate(t('rc3_series_join', lang), { recurring: 5, ids: 9, withSheet: 4, offers: 1 })
        );
        expect(text).toMatch(lang === 'ko' ? /작품/ : /\bproject/);
        for (const word of EPISODE_WORDS[lang]) expect(text).not.toMatch(word);
      });

      it('shows no internal ID and no number of the other project', () => {
        const { container } = show(lang);
        const offerBox = screen.getByTestId(`series-offer-${OTHER.entityId}`);
        const markup = visibleMarkup(container);
        for (const id of INTERNAL) {
          expect(container.textContent).not.toContain(id);
          expect(markup).not.toContain(id);
        }
        expect(offerBox.textContent).not.toMatch(/[0-9]/);
        expect(offerBox.querySelector('.font-mono')).toBeNull();
      });

      it('keeps the canon offer as it was, without internal IDs', () => {
        const { container } = show(lang, CANON);
        const offerBox = screen.getByTestId(`series-offer-${CANON.entityId}`);
        expect(offerBox.textContent).toContain(t('rc3_series_sheet_from_canon', lang));
        expect(offerBox.textContent).not.toContain(t('rc3_series_sheet_from', lang));
        expect(screen.getByRole('button', { name: t('rc3_series_sheet_use_canon', lang) })).toBeTruthy();
        expect(offerBox.textContent).toContain(t('rc3_series_sheet_approved', lang));
        const markup = visibleMarkup(container);
        for (const id of INTERNAL) expect(markup).not.toContain(id);
      });

      it('keeps the approval mark, the error line and the button', async () => {
        const apply = vi.fn(async () => false);
        window.localStorage.setItem('language_override', lang);
        const s = series({
          apply,
          error: { entityId: OTHER.entityId, message: 'server message' },
          offerFor: () => OTHER,
        });
        const onUsed = vi.fn();
        render(
          <LanguageProvider>
            <SeriesSheetOffer offer={{ ...OTHER, approved: false }} series={s} onUsed={onUsed} />
          </LanguageProvider>
        );
        expect(screen.queryByText(t('rc3_series_sheet_approved', lang))).toBeNull();
        expect(screen.getByText('server message')).toBeTruthy();
        fireEvent.click(screen.getByRole('button', { name: t('rc3_series_sheet_use', lang) }));
        await waitFor(() => expect(apply).toHaveBeenCalledWith({ ...OTHER, approved: false }));
        expect(onUsed).not.toHaveBeenCalled();
      });
    });
  }

  it('the two languages really differ (the override took effect)', () => {
    expect(t('rc3_series_sheet_use', 'ko')).not.toBe(t('rc3_series_sheet_use', 'en'));
    show('en');
    expect(screen.getByRole('button', { name: t('rc3_series_sheet_use', 'en') })).toBeTruthy();
    expect(screen.queryByRole('button', { name: t('rc3_series_sheet_use', 'ko') })).toBeNull();
  });
});
