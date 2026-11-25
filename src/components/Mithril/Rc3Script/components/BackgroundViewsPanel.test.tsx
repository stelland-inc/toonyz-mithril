// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { Rc3WorldError, type Rc3BackgroundViewList } from '@/lib/rc3/rc3World';

const callRc3World = vi.fn();

vi.mock('@/lib/rc3/rc3World', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/rc3/rc3World')>()),
  callRc3World: (...args: unknown[]) => callRc3World(...args),
}));

import { BackgroundViewsPanel } from './BackgroundViewsPanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const HALLWAY = 'The narrow hallway outside the apartment door';

const LIST: Rc3BackgroundViewList = {
  backgroundId: 'bg1',
  mediumImageRef: 'https://cdn/medium.webp',
  costUsd: 0.039,
  views: [
    { name: 'hallway', description: HALLWAY, imageRef: 'https://cdn/hallway.png', drawnAt: 1, stale: true },
  ],
};

function show() {
  return render(
    <LanguageProvider>
      <BackgroundViewsPanel projectId="p1" backgroundId="bg1" />
    </LanguageProvider>
  );
}

beforeEach(() => {
  callRc3World.mockReset();
  callRc3World.mockResolvedValue(LIST);
  vi.stubEnv('NEXT_PUBLIC_RC3_ZONE_VIEWS_ENABLED', 'true');
});
afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
});

describe('BackgroundViewsPanel (intent rc3-one-background-for-every-zone)', () => {
  it('is hidden without the flag', () => {
    vi.stubEnv('NEXT_PUBLIC_RC3_ZONE_VIEWS_ENABLED', 'false');
    show();
    expect(screen.queryByTestId('bg-views-bg1')).toBeNull();
    expect(callRc3World).not.toHaveBeenCalled();
  });

  it('lists the views with the paid price, and says when one was drawn from an older background', async () => {
    show();
    await screen.findByTestId('bg-view-hallway');
    expect(callRc3World).toHaveBeenCalledWith('backgroundViews', { projectId: 'p1', backgroundId: 'bg1', decision: 'list' });
    expect(screen.getByText(interpolate(t('rc3_bg_views_title'), { count: '1' }))).toBeTruthy();
    expect(screen.getByTestId('bg-view-stale-hallway').textContent).toBe(t('rc3_bg_views_stale'));
    expect(screen.getByTestId('bg-view-redraw-hallway').textContent).toBe(interpolate(t('rc3_bg_views_redraw'), { cost: '0.04' }));
  });

  it('draws a new view only with a slug name and a description', async () => {
    show();
    await screen.findByTestId('bg-view-hallway');
    const draw = screen.getByTestId('bg-view-new-draw') as HTMLButtonElement;
    expect(draw.disabled).toBe(true);
    fireEvent.change(screen.getByTestId('bg-view-new-name'), { target: { value: 'Stair Well' } });
    expect(screen.getByText(t('rc3_bg_views_bad_name'))).toBeTruthy();
    fireEvent.change(screen.getByTestId('bg-view-new-name'), { target: { value: 'hallway' } });
    expect(screen.getByText(t('rc3_bg_views_name_taken'))).toBeTruthy();
    fireEvent.change(screen.getByTestId('bg-view-new-name'), { target: { value: 'stairwell' } });
    fireEvent.change(screen.getByTestId('bg-view-new-description'), { target: { value: ' The stairwell outside the flat ' } });
    expect(draw.disabled).toBe(false);
    fireEvent.click(draw);
    await waitFor(() =>
      expect(callRc3World).toHaveBeenCalledWith('backgroundViews', {
        projectId: 'p1', backgroundId: 'bg1', decision: 'draw', viewName: 'stairwell',
        description: 'The stairwell outside the flat',
      })
    );
    await waitFor(() => expect(callRc3World).toHaveBeenCalledTimes(3)); // list, draw, list again
    expect((screen.getByTestId('bg-view-new-name') as HTMLInputElement).value).toBe('');
  });

  it('saves a new description for free and removes a view after confirming', async () => {
    show();
    await screen.findByTestId('bg-view-hallway');
    expect(screen.queryByTestId('bg-view-save-hallway')).toBeNull();
    fireEvent.change(screen.getByTestId('bg-view-description-hallway'), { target: { value: 'The stairwell outside the flat' } });
    fireEvent.click(screen.getByTestId('bg-view-save-hallway'));
    await waitFor(() =>
      expect(callRc3World).toHaveBeenCalledWith('backgroundViews', {
        projectId: 'p1', backgroundId: 'bg1', decision: 'describe', viewName: 'hallway',
        description: 'The stairwell outside the flat',
      })
    );
    fireEvent.click(screen.getByTestId('bg-view-remove-hallway'));
    expect(screen.getByText(t('rc3_bg_views_remove_confirm'))).toBeTruthy();
    fireEvent.click(screen.getByTestId('bg-view-remove-yes-hallway'));
    await waitFor(() =>
      expect(callRc3World).toHaveBeenCalledWith('backgroundViews', {
        projectId: 'p1', backgroundId: 'bg1', decision: 'remove', viewName: 'hallway', description: undefined,
      })
    );
  });

  it("shows the backend's reason when an action is refused", async () => {
    show();
    await screen.findByTestId('bg-view-hallway');
    callRc3World.mockRejectedValueOnce(new Rc3WorldError('Draw the background itself first', 'no_base_image'));
    fireEvent.click(screen.getByTestId('bg-view-redraw-hallway'));
    await waitFor(() =>
      expect(screen.getByTestId('bg-views-error').textContent).toBe(`${t('rc3_bg_views_failed')}: Draw the background itself first`)
    );
  });
});
