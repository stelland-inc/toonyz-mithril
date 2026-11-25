// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { toRc3MusicTrack } from '../../services/firestore/rc3Runs';
import type { Rc3MusicTrack } from '../../services/firestore/types';
import { Rc3MusicPanel } from './Rc3MusicPanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const done = (id: string, lengthSec = 34) =>
  toRc3MusicTrack(id, { status: 'completed', lengthSec, audioKey: `k/${id}.mp3`, audioUrl: `https://cdn/${id}.mp3` });

function panel(props: Partial<React.ComponentProps<typeof Rc3MusicPanel>> = {}) {
  const handlers = { onToggle: vi.fn(), onNewTrack: vi.fn(), onUse: vi.fn() };
  render(
    <LanguageProvider>
      <Rc3MusicPanel
        enabled
        tracks={[] as Rc3MusicTrack[]}
        pickedTrackId={null}
        running={false}
        timelineSec={34}
        {...handlers}
        {...props}
      />
    </LanguageProvider>
  );
  return handlers;
}

afterEach(cleanup);

describe('Rc3MusicPanel (#1044 D8)', () => {
  it('off: only the switch, and turning it on reports true', () => {
    const h = panel({ enabled: false });
    expect(screen.queryByText(t('rc3_music_new_track'))).toBeNull();
    fireEvent.click(screen.getByRole('switch'));
    expect(h.onToggle).toHaveBeenCalledWith(true);
  });

  it('lists tracks newest first, numbered from the oldest, with length', () => {
    panel({ tracks: [done('t2', 30), done('t1', 34)] });
    expect(screen.getByTestId('track-t2').textContent).toContain(interpolate(t('rc3_music_track_label'), { n: 2 }));
    expect(screen.getByTestId('track-t1').textContent).toContain(interpolate(t('rc3_music_track_length'), { sec: '34.0' }));
  });

  it('Use picks a track without making one (R4); the picked one reads "in use" and cannot be re-used', () => {
    const h = panel({ tracks: [done('t2'), done('t1')], pickedTrackId: 't1' });
    fireEvent.click(within(screen.getByTestId('track-t2')).getByText(t('rc3_music_use')));
    expect(h.onUse).toHaveBeenCalledWith('t2');
    const inUse = within(screen.getByTestId('track-t1')).getByText(t('rc3_music_in_use')).closest('button') as HTMLButtonElement;
    expect(inUse.disabled).toBe(true);
    expect(h.onNewTrack).not.toHaveBeenCalled();
  });

  it('New track asks for one; while one is made it waits and says export waits', () => {
    const h = panel();
    fireEvent.click(screen.getByText(t('rc3_music_new_track')));
    expect(h.onNewTrack).toHaveBeenCalledTimes(1);
    cleanup();
    panel({ running: true, tracks: [toRc3MusicTrack('t3', { status: 'running' })] });
    expect((screen.getByText(t('rc3_music_new_track')).closest('button') as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(t('rc3_music_export_waits'))).toBeTruthy();
    expect(screen.getByText(t('rc3_music_making'))).toBeTruthy();
  });

  it('shows a failed try with its message and no Use button', () => {
    panel({ tracks: [toRc3MusicTrack('t4', { status: 'failed', error: { code: 'provider_error', message: 'boom' } })] });
    expect(screen.getByTestId('track-t4').textContent).toContain('boom');
    expect(within(screen.getByTestId('track-t4')).queryByText(t('rc3_music_use'))).toBeNull();
  });

  it('notes a picked track shorter than the video (D13), and not a long enough one', () => {
    panel({ tracks: [done('t1', 20)], pickedTrackId: 't1', timelineSec: 34 });
    expect(screen.getByTestId('music-short-note').textContent).toContain('20.0');
    cleanup();
    panel({ tracks: [done('t1', 34)], pickedTrackId: 't1', timelineSec: 34 });
    expect(screen.queryByTestId('music-short-note')).toBeNull();
  });
});
