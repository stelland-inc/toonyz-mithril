// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3EpisodeOrder } from '@/lib/rc3/rc3World';

const callRc3World = vi.fn();

vi.mock('@/lib/rc3/rc3World', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/rc3/rc3World')>()),
  callRc3World: (...args: unknown[]) => callRc3World(...args),
}));

import EpisodeOrderSection from '../EpisodeOrderSection';
import { Rc3WorldError } from '@/lib/rc3/rc3World';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const FORKED: Rc3EpisodeOrder = {
  seriesId: 's1',
  episodes: [
    { projectId: 'ep1', name: 'Episode one', predecessorId: null, order: 1, source: 'chain' },
    { projectId: 'ep2', name: 'Episode two', predecessorId: 'ep1', order: null, source: null },
    { projectId: 'ep2b', name: 'Episode two again', predecessorId: 'ep1', order: null, source: null },
  ],
  problems: [{ code: 'FORK', projectIds: ['ep1', 'ep2', 'ep2b'], message: '2 episodes continue the same episode' }],
};

function show(projectId = 'ep2') {
  return render(
    <LanguageProvider>
      <EpisodeOrderSection projectId={projectId} />
    </LanguageProvider>
  );
}

beforeEach(() => {
  callRc3World.mockReset();
});
afterEach(cleanup);

describe('EpisodeOrderSection (W1)', () => {
  it('shows each episode with its number and source, and the problems by name', async () => {
    callRc3World.mockResolvedValue(FORKED);
    show();
    await screen.findByTestId('episode-order-row-ep1');
    expect(callRc3World).toHaveBeenCalledWith('episodes', { projectId: 'ep2' });
    expect(screen.getByTestId('episode-order-number-ep1').textContent).toBe('#1');
    expect(screen.getByTestId('episode-order-number-ep2').textContent).toBe('—');
    expect(screen.getByTestId('episode-order-row-ep1').textContent).toContain(t('episode_order_source_chain'));
    expect(screen.getByTestId('episode-order-row-ep2').textContent).toContain(t('episode_order_source_none'));
    expect(screen.getByTestId('episode-order-problem-FORK').textContent).toBe(
      interpolate(t('episode_order_problem_fork'), { episodes: 'Episode one, Episode two, Episode two again' })
    );
    // a problem to settle: the PD may save the order as shown
    expect((screen.getByTestId('episode-order-save') as HTMLButtonElement).disabled).toBe(false);
  });

  it('reorders the draft and saves it as the PD order', async () => {
    callRc3World.mockResolvedValueOnce(FORKED);
    show();
    await screen.findByTestId('episode-order-row-ep2b');
    fireEvent.click(screen.getByTestId('episode-order-up-ep2b'));
    expect(screen.getByTestId('episode-order-number-ep2b').textContent).toBe('#2');
    expect(screen.getByTestId('episode-order-row-ep2b').textContent).toContain(t('episode_order_source_new'));

    const saved: Rc3EpisodeOrder = {
      seriesId: 's1',
      episodes: [
        { ...FORKED.episodes[0], source: 'pd' },
        { ...FORKED.episodes[2], order: 2, source: 'pd' },
        { ...FORKED.episodes[1], order: 3, source: 'pd' },
      ],
      problems: [],
    };
    callRc3World.mockResolvedValueOnce(saved);
    fireEvent.click(screen.getByTestId('episode-order-save'));
    await waitFor(() =>
      expect(callRc3World).toHaveBeenLastCalledWith('order', { projectId: 'ep2', order: ['ep1', 'ep2b', 'ep2'] })
    );
    await waitFor(() => expect(screen.getByTestId('episode-order-number-ep2').textContent).toBe('#3'));
    expect(screen.getByTestId('episode-order-row-ep2').textContent).toContain(t('episode_order_source_pd'));
    expect((screen.getByTestId('episode-order-save') as HTMLButtonElement).disabled).toBe(true);
  });

  it('says when the project is not in a series', async () => {
    callRc3World.mockRejectedValue(new Rc3WorldError('The project is not in a series', 'no_series'));
    show();
    expect((await screen.findByTestId('episode-order-error')).textContent).toBe(t('episode_order_no_series'));
    expect(screen.queryByTestId('episode-order-save')).toBeNull();
  });
});
