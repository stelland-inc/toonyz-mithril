// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { useRc3KeyframeStart, type Rc3KeyframeReadiness } from '../hooks/useRc3KeyframeStart';
import { KeyframeStartPanel, heldTasks } from './KeyframeStartPanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const fetchMock = vi.fn();

const place = { step: 'step3', code: 'FACT_PLACE_NOT_APPROVED', level: 'hold' as const, subject: 'zone_hallway', name: 'the hallway', message: 'raw words' };

function readiness(states: Record<string, 'ready' | 'held' | 'drawn' | 'drawing'>, extra: Partial<Rc3KeyframeReadiness> = {}): Rc3KeyframeReadiness {
  const shots = Object.entries(states).map(([shotId, state], order) => ({ shotId, order, state, reasons: state === 'held' ? [place] : [] }));
  const count = (state: string) => shots.filter((shot) => shot.state === state).length;
  return {
    storyboardDigest: 'sd1',
    shots,
    counts: { ready: count('ready'), held: count('held'), drawn: count('drawn'), drawing: count('drawing') },
    estimateUsd: 0.17 * count('ready'),
    autoRedrawsUsd: 0,
    ...extra,
  };
}

const answer = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body });
const calls = (action: string) =>
  fetchMock.mock.calls.filter(([url]) => url === `/api/rc3-frame/orchestrator/${action}`).map(([, init]) => JSON.parse(init.body));

function Host({ refresh = 'a', enabled = true }: { refresh?: string; enabled?: boolean }) {
  const api = useRc3KeyframeStart({ projectId: 'p', runId: 'r', directionId: 'd', storyboardId: 's', enabled, refresh });
  return <KeyframeStartPanel api={api} />;
}
const ui = (props: Parameters<typeof Host>[0] = {}) => (
  <LanguageProvider>
    <Host {...props} />
  </LanguageProvider>
);
const button = () => screen.getByTestId('keyframes-start') as HTMLButtonElement;

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('KeyframeStartPanel', () => {
  it('says how many are ready, held, being drawn and drawn, and the button names the count and the cost', async () => {
    fetchMock.mockResolvedValue(answer(readiness({ A: 'ready', B: 'ready', C: 'held', D: 'drawn', E: 'drawing' })));
    render(ui());
    await waitFor(() => expect(button().disabled).toBe(false));
    expect(button().textContent).toBe(interpolate(t('rc3_keyframes_start'), { n: '2', cost: '$0.34' }));
    for (const [state, n] of [['ready', '2'], ['held', '1'], ['drawing', '1'], ['drawn', '1']] as const) {
      expect(screen.getByTestId(`keyframes-${state}`).textContent).toBe(interpolate(t(`rc3_keyframes_count_${state}`), { n }));
    }
    expect(calls('start')).toEqual([]); // looking starts nothing
  });

  it('says why a shot is held in plain words, with the step that settles it', async () => {
    fetchMock.mockResolvedValue(answer(readiness({ A: 'held', B: 'held' })));
    render(ui());
    const row = await screen.findByTestId('fact-gate-task');
    expect(row.textContent).toContain(t('rc3_fact_place_not_approved'));
    expect(row.textContent).toContain(t('rc3_fact_step_characters_places'));
    expect(screen.queryByTestId('keyframes-start')).toBeNull();
    expect(screen.getByText(t('rc3_keyframes_none_ready'))).toBeTruthy();
  });

  it('lists one reason once for all its shots, and gives a rule about the shot its own words', () => {
    const found = readiness({ A: 'held', B: 'held' });
    found.shots[1].reasons = [place, { code: 'background_binding', message: 'raw' }];
    expect(heldTasks(found).map((task) => [task.code, task.step, task.shots])).toEqual([
      ['FACT_PLACE_NOT_APPROVED', 'step3', ['A', 'B']],
      ['background_binding', 'step5', ['B']],
    ]);
  });

  it('starts the ready shots on screen once, however often the button is pressed', async () => {
    let release: (value: unknown) => void = () => {};
    fetchMock.mockImplementation((url: string) =>
      url.endsWith('/start') ? new Promise((resolve) => (release = resolve)) : Promise.resolve(answer(readiness({ A: 'ready', B: 'held', C: 'ready' })))
    );
    render(ui());
    await waitFor(() => expect(button().disabled).toBe(false));
    fireEvent.click(button());
    fireEvent.click(button());
    expect(button().disabled).toBe(true);
    expect(calls('start')).toEqual([
      { projectId: 'p', runId: 'r', directionId: 'd', storyboardId: 's', storyboardDigest: 'sd1', shotIds: ['A', 'C'] },
    ]);
    fetchMock.mockImplementation(() => Promise.resolve(answer(readiness({ A: 'drawing', B: 'held', C: 'drawing' }))));
    await act(async () => release(answer({ queued: ['A'], waiting: ['C'], skipped: [], failed: [] })));
    await waitFor(() => expect(screen.queryByTestId('keyframes-start')).toBeNull());
    expect(screen.getByTestId('keyframes-drawing').textContent).toContain('2');
  });

  it('shows the new numbers and asks again when something changed, starting nothing by itself', async () => {
    fetchMock.mockImplementation((url: string) =>
      Promise.resolve(
        url.endsWith('/start')
          ? answer({ error: 'x', code: 'readiness_changed', readiness: readiness({ A: 'ready', B: 'held' }, { storyboardDigest: 'sd2' }) }, 409)
          : answer(readiness({ A: 'ready', B: 'ready' }))
      )
    );
    render(ui());
    await waitFor(() => expect(button().disabled).toBe(false));
    fireEvent.click(button());
    expect((await screen.findByTestId('keyframes-changed')).textContent).toBe(t('rc3_keyframes_changed'));
    expect(button().textContent).toBe(interpolate(t('rc3_keyframes_start_one'), { n: '1', cost: '$0.17' }));
    expect(calls('start')).toHaveLength(1);
    fireEvent.click(button());
    await waitFor(() => expect(calls('start')).toHaveLength(2));
    expect(calls('start')[1]).toMatchObject({ storyboardDigest: 'sd2', shotIds: ['A'] });
  });

  it('shows the balance refusal in plain words', async () => {
    fetchMock.mockImplementation((url: string) =>
      Promise.resolve(
        url.endsWith('/start')
          ? answer({ error: 'x', code: 'balance_too_low', balanceUsd: 0.1, estimateUsd: 0.17 }, 402)
          : answer(readiness({ A: 'ready' }))
      )
    );
    render(ui());
    await waitFor(() => expect(button().disabled).toBe(false));
    fireEvent.click(button());
    expect((await screen.findByRole('alert')).textContent).toBe(
      interpolate(t('credit_refusal_balance_too_low'), { balance: '$0.10', estimate: '$0.17', committed: '$0.00' })
    );
  });

  it('names the shots that could not be started', async () => {
    fetchMock.mockImplementation((url: string) =>
      Promise.resolve(answer(url.endsWith('/start') ? { queued: ['A'], waiting: [], skipped: [], failed: ['S01_SH02'] } : readiness({ A: 'ready', S01_SH02: 'ready' })))
    );
    render(ui());
    await waitFor(() => expect(button().disabled).toBe(false));
    fireEvent.click(button());
    expect((await screen.findByRole('alert')).textContent).toContain(t('rc3_keyframes_not_started').split('{')[0]);
  });

  it('offers no start when the check failed, and checks again when asked', async () => {
    fetchMock.mockResolvedValue(answer({ error: 'down' }, 500));
    render(ui());
    expect((await screen.findByRole('alert')).textContent).toBe(t('rc3_keyframes_check_failed'));
    expect(screen.queryByTestId('keyframes-start')).toBeNull();
    fetchMock.mockResolvedValue(answer(readiness({ A: 'ready' })));
    fireEvent.click(screen.getByTestId('keyframes-check'));
    await waitFor(() => expect(button().disabled).toBe(false));
  });

  it('says what automatic redraws could add, only when they can', async () => {
    fetchMock.mockResolvedValue(answer(readiness({ A: 'ready' }, { autoRedrawsUsd: 0.34 })));
    render(ui());
    expect((await screen.findByTestId('keyframes-redraws')).textContent).toBe(interpolate(t('rc3_keyframes_redraws'), { cost: '$0.34' }));
  });

  it('reads again when the frames changed, and an older answer never replaces a newer one', async () => {
    const waiting: Array<(value: unknown) => void> = [];
    fetchMock.mockImplementation(() => new Promise((resolve) => waiting.push(resolve)));
    const view = render(ui({ refresh: 'a' }));
    view.rerender(ui({ refresh: 'b' }));
    expect(waiting).toHaveLength(2);
    await act(async () => waiting[1](answer(readiness({ A: 'drawn', B: 'ready' }))));
    await act(async () => waiting[0](answer(readiness({ A: 'ready', B: 'ready' }))));
    expect(button().textContent).toBe(interpolate(t('rc3_keyframes_start_one'), { n: '1', cost: '$0.17' }));
  });

  it('shows nothing and reads nothing while there is nothing to draw', async () => {
    const view = render(ui({ enabled: false }));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.queryByTestId('keyframe-start')).toBeNull();
    fetchMock.mockResolvedValue(answer(readiness({ A: 'drawn' })));
    view.rerender(ui({ enabled: true }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.queryByTestId('keyframe-start')).toBeNull());
  });
});
