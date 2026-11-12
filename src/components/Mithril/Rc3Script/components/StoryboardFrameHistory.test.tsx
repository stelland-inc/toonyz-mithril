// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { toRc3Frame, toRc3Storyboard } from '../../services/firestore/rc3Runs';
import type { Rc3Frame } from '../../services/firestore/types';
import { StoryboardFrameHistory, type Rc3FrameRestoreApi } from './StoryboardFrameHistory';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const TEXT = 'START\n\nINSTRUCTION';
const storyboard = toRc3Storyboard('s1', 'r1', 'd1', {
  status: 'ready',
  storyboard: { frames: [{ shot_id: 'SH1', asset_ids: [], start_state: 'START', visual_instruction: 'INSTRUCTION' }] },
});

const frame = (extra: Partial<Rc3Frame> = {}) =>
  toRc3Frame('SH1', {
    status: 'done',
    imageKey: 'cur',
    imageUrl: 'https://cdn/cur.png',
    drawnAt: '2026-11-03T00:00:00Z',
    costUsd: 0.05,
    prompt: TEXT,
    imagePrompt: TEXT,
    history: [
      { imageKey: 'old', imageUrl: 'https://cdn/old.png', drawnAt: '2026-11-02T00:00:00Z', prompt: TEXT, costUsd: 0.04 },
      { imageKey: 'older', imageUrl: 'https://cdn/older.png', drawnAt: '2026-11-01T00:00:00Z', prompt: 'Other text' },
      { imageKey: 'bare', imageUrl: 'https://cdn/bare.png', drawnAt: '2026-10-31T00:00:00Z' },
    ],
    ...extra,
  });

const api = (extra: Partial<Rc3FrameRestoreApi> = {}): Rc3FrameRestoreApi => ({
  restore: vi.fn().mockResolvedValue({ success: true, imageKey: 'old' }),
  saving: false,
  errorCode: null,
  errorShotId: null,
  clearError: vi.fn(),
  ...extra,
});

const show = (f: Rc3Frame, restore = api(), stale = false) =>
  render(
    <LanguageProvider>
      <StoryboardFrameHistory frame={f} storyboard={storyboard} stale={stale} restore={restore} />
    </LanguageProvider>
  );

afterEach(cleanup);

describe('StoryboardFrameHistory (#1019)', () => {
  it('renders nothing for a frame with no earlier image (R1)', () => {
    show(frame({ history: [] }));
    expect(screen.queryByTestId('frame-history-SH1')).toBeNull();
    cleanup();
    show(frame({ history: [{ imageKey: 'gone', imageUrl: null, drawnAt: 't', prompt: TEXT }] }));
    expect(screen.queryByTestId('frame-history-SH1')).toBeNull();
  });

  it('titles the list with the count and lists the current image first, then newest first (R2)', () => {
    show(frame());
    expect(screen.getByText(interpolate(t('rc3_frame_history_title'), { n: '3' }))).toBeTruthy();
    const items = screen.getAllByTestId(/^frame-draw-SH1-/).map((el) => el.getAttribute('data-testid'));
    expect(items).toEqual([
      'frame-draw-SH1-cur',
      'frame-draw-SH1-old',
      'frame-draw-SH1-older',
      'frame-draw-SH1-bare',
    ]);
    expect(screen.getByTestId('frame-draw-SH1-cur').textContent).toContain(t('rc3_frame_history_current'));
    expect(screen.getByTestId('frame-draw-SH1-cur').textContent).toContain('$0.05');
    expect(screen.getByTestId('frame-draw-SH1-old').textContent).toContain('$0.04');
    expect(screen.getByTestId('frame-draw-SH1-older').textContent).not.toContain('$');
  });

  it('offers Use this image only for an entry drawn from the current text, and a reason for the rest (R3)', () => {
    show(frame());
    expect(screen.getByTestId('frame-use-SH1-old').textContent).toContain(t('rc3_frame_history_use'));
    expect(screen.queryByTestId('frame-use-SH1-cur')).toBeNull();
    expect(screen.queryByTestId('frame-use-SH1-older')).toBeNull();
    expect(screen.queryByTestId('frame-use-SH1-bare')).toBeNull();
    expect(screen.getByTestId('frame-reason-SH1-older').textContent).toBe(t('rc3_frame_history_reason_older_text'));
    expect(screen.getByTestId('frame-reason-SH1-bare').textContent).toBe(t('rc3_frame_history_reason_no_text'));
  });

  it('Use this image restores that entry against the current image key', () => {
    const restore = api();
    show(frame(), restore);
    fireEvent.click(screen.getByTestId('frame-use-SH1-old'));
    expect(restore.restore).toHaveBeenCalledWith('SH1', 'old', 'cur');
  });

  it.each([
    ['queued', { status: 'queued' as const }],
    ['drawing', { status: 'drawing' as const }],
  ])('is disabled while the frame is %s (R4)', (_name, extra) => {
    show(frame(extra));
    expect((screen.getByTestId('frame-use-SH1-old') as HTMLButtonElement).disabled).toBe(true);
  });

  it('is disabled on a stale storyboard and while a restore is saving (R4)', () => {
    show(frame(), api(), true);
    expect((screen.getByTestId('frame-use-SH1-old') as HTMLButtonElement).disabled).toBe(true);
    cleanup();
    show(frame(), api({ saving: true }));
    expect((screen.getByTestId('frame-use-SH1-old') as HTMLButtonElement).disabled).toBe(true);
  });

  it('is enabled on an idle, current frame', () => {
    show(frame());
    expect((screen.getByTestId('frame-use-SH1-old') as HTMLButtonElement).disabled).toBe(false);
  });

  it.each([
    ['frame_busy', 'rc3_frame_restore_error_frame_busy'],
    ['frame_changed', 'rc3_frame_restore_error_frame_changed'],
    ['entry_not_found', 'rc3_frame_restore_error_entry_not_found'],
    ['entry_older_text', 'rc3_frame_restore_error_entry_older_text'],
    ['storyboard_not_ready', 'rc3_frame_restore_error_storyboard_not_ready'],
    ['script_changed', 'rc3_frame_restore_error_script_changed'],
    ['sheets_changed', 'rc3_frame_restore_error_sheets_changed'],
    ['direction_changed', 'rc3_frame_restore_error_direction_changed'],
    ['shot_not_found', 'rc3_frame_restore_error_not_found'],
    ['network_error', 'rc3_frame_restore_error_generic'],
    ['something_new', 'rc3_frame_restore_error_generic'],
  ] as const)('shows a localized message for %s (R4)', (code, key) => {
    show(frame(), api({ errorCode: code, errorShotId: 'SH1' }));
    expect(screen.getByTestId('frame-restore-error-SH1').textContent).toBe(t(key));
  });

  it("does not show another shot's error", () => {
    show(frame(), api({ errorCode: 'frame_busy', errorShotId: 'SH2' }));
    expect(screen.queryByTestId('frame-restore-error-SH1')).toBeNull();
  });

  it('a pre-ship frame shows every entry view-only (R7)', () => {
    show(
      frame({
        imagePrompt: null,
        history: [{ imageKey: 'h', imageUrl: 'https://cdn/h.png', drawnAt: '2026-11-01T00:00:00Z' }],
      })
    );
    expect(screen.queryByTestId('frame-use-SH1-h')).toBeNull();
    expect(screen.getByTestId('frame-reason-SH1-h').textContent).toBe(t('rc3_frame_history_reason_no_text'));
  });
});
