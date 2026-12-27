// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import type { Rc3Direction, Rc3FinishedVideo } from '../../services/firestore/types';
import FinishedVideoClips from './FinishedVideoClips';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const fetchMock = vi.fn();
const direction = {
  id: 'd1',
  direction: { shots: [{ shot_id: 'SH1' }, { shot_id: 'SH2' }, { shot_id: 'SH3' }] },
} as unknown as Rc3Direction;
const video = {
  videoUrl: 'https://cdn/v.mp4', durationSec: 10, cuts: [3, 6], guessedCuts: [6], detectedCount: 1, jobId: 'j1',
} as Rc3FinishedVideo;

const show = () =>
  render(
    <LanguageProvider>
      <FinishedVideoClips projectId="p1" runId="r1" direction={direction} video={video} />
    </LanguageProvider>
  );
const player = () => document.querySelector<HTMLVideoElement>('video[controls]')!;
type Key = Parameters<typeof translate>[0];
const click = (key: Key) => fireEvent.click(screen.getByRole('button', { name: t(key) }));
/** One of the cut tools, on the side of the open clip it is for. */
const clickCut = (side: 'rc3_demo_cut_start' | 'rc3_demo_cut_end', key: Key) =>
  fireEvent.click(within(screen.getByRole('group', { name: t(side) })).getByRole('button', { name: t(key) }));
const tiles = () => within(screen.getByRole('navigation')).getAllByRole('button');
const clips = () => tiles().map((tile) => tile.getAttribute('aria-label') ?? '');
const saveButton = () => screen.getByRole('button', { name: t('rc3_demo_save_cuts') }) as HTMLButtonElement;
const sent = () => JSON.parse(fetchMock.mock.calls[0][1].body);

beforeEach(() => {
  sessionStorage.clear();
  fetchMock.mockReset().mockResolvedValue({ ok: true, status: 200, json: async () => ({}) });
  vi.stubGlobal('fetch', fetchMock);
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue();
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('FinishedVideoClips', () => {
  it('shows a clip per shot with its length, and marks both clips beside a guessed cut', () => {
    show();
    const guessed = t('rc3_demo_guessed');
    expect(clips().map((c) => c.includes(guessed))).toEqual([false, true, true]);
    expect(clips()[2]).toContain('4.0');
    expect(saveButton().disabled).toBe(true);
  });

  it("stops a clip at the clip's end", async () => {
    show();
    fireEvent.click(tiles()[1]);
    expect(player().currentTime).toBe(3);
    vi.mocked(player().pause).mockClear();
    click('rc3_demo_play_clip');
    player().currentTime = 6.02;
    await waitFor(() => expect(player().pause).toHaveBeenCalled());
    expect(player().currentTime).toBeCloseTo(5.99);
  });

  it('moves a cut, drops its guessed mark, and saves', async () => {
    show();
    fireEvent.click(tiles()[1]);
    player().currentTime = 7;
    clickCut('rc3_demo_cut_end', 'rc3_demo_move_cut');
    expect(screen.getByText(t('rc3_demo_unsaved'))).toBeTruthy();
    fireEvent.click(saveButton());
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(sent()).toMatchObject({ jobId: 'j1', cuts: [3, 7], guessedCuts: [] });
    await waitFor(() => expect(sessionStorage.length).toBe(0));
  });

  it('confirms a guessed cut without moving it', () => {
    show();
    fireEvent.click(tiles()[2]);
    clickCut('rc3_demo_cut_start', 'rc3_demo_confirm_cut');
    expect(screen.queryByText(t('rc3_demo_guessed'))).toBeNull();
    expect(saveButton().disabled).toBe(false);
  });

  it('needs exactly the right number of cuts after removing and adding', () => {
    show();
    fireEvent.click(tiles()[1]);
    clickCut('rc3_demo_cut_start', 'rc3_demo_remove_cut');
    expect(clips()).toHaveLength(2);
    expect(tiles()[0].getAttribute('aria-pressed')).toBe('true');
    expect(saveButton().disabled).toBe(true);
    expect(document.body.textContent).toContain(t('rc3_demo_cuts_count').replace('{needed}', '2').replace('{n}', '1'));
    player().currentTime = 6.2;
    click('rc3_demo_add_cut');
    expect(screen.getByText(t('rc3_demo_cuts_short'))).toBeTruthy();
    expect(saveButton().disabled).toBe(true);
  });

  it('keeps the unsaved cuts after leaving the step', () => {
    show();
    player().currentTime = 2;
    clickCut('rc3_demo_cut_end', 'rc3_demo_move_cut');
    cleanup();
    show();
    expect(screen.getByText(t('rc3_demo_unsaved'))).toBeTruthy();
    expect(clips()[0]).toContain('2.0');
  });

  it('keeps a cut changed while a save is running', async () => {
    let finish: (response: unknown) => void = () => {};
    fetchMock.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    show();
    fireEvent.click(tiles()[1]);
    player().currentTime = 7;
    clickCut('rc3_demo_cut_end', 'rc3_demo_move_cut');
    fireEvent.click(saveButton());
    player().currentTime = 2;
    clickCut('rc3_demo_cut_start', 'rc3_demo_move_cut');
    finish({ ok: true, status: 200, json: async () => ({}) });
    await waitFor(() => expect(saveButton().disabled).toBe(false));
    expect(sent().cuts).toEqual([3, 7]);
    cleanup();
    show();
    expect(clips()[0]).toContain('2.0');
  });

  it('says the video was replaced on a 409', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 409, json: async () => ({}) });
    show();
    fireEvent.click(tiles()[2]);
    clickCut('rc3_demo_cut_start', 'rc3_demo_confirm_cut');
    fireEvent.click(saveButton());
    expect((await screen.findByRole('alert')).textContent).toBe(t('rc3_demo_save_conflict'));
  });
});
