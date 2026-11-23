'use client';

import { Loader2 } from 'lucide-react';

import { Button } from '@/components/shadcnUI/Button';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import type { Rc3MusicTrack } from '../../services/firestore/types';

interface Rc3MusicPanelProps {
  enabled: boolean;
  /** Newest first. */
  tracks: Rc3MusicTrack[];
  pickedTrackId: string | null;
  /** A track is being made: "New track" waits and export waits. */
  running: boolean;
  /** The timeline's current length in seconds. */
  timelineSec: number;
  onToggle: (enabled: boolean) => void;
  onNewTrack: () => void;
  onUse: (trackId: string) => void;
}

/** The music switch, the track list and the short-track note of the final cut step (#1044 D8). */
export function Rc3MusicPanel({
  enabled,
  tracks,
  pickedTrackId,
  running,
  timelineSec,
  onToggle,
  onNewTrack,
  onUse,
}: Rc3MusicPanelProps) {
  const { t } = useLanguage();
  const picked = tracks.find((track) => track.id === pickedTrackId && track.status === 'completed') ?? null;
  // D13: a track shorter than the video leaves a silent tail; say so, never loop it.
  const short = picked?.lengthSec != null && picked.lengthSec < timelineSec - 0.5;

  return (
    <div className="space-y-3 rounded-md border border-gray-200 p-3 dark:border-gray-700" data-testid="music-panel">
      <label className="flex items-center gap-2 text-sm font-medium text-gray-900 dark:text-gray-100">
        <input
          type="checkbox"
          role="switch"
          checked={enabled}
          onChange={(e) => onToggle(e.target.checked)}
          aria-label={t('rc3_music_switch')}
        />
        {t('rc3_music_switch')}
      </label>
      {enabled && (
        <>
          <p className="text-xs text-gray-500 dark:text-gray-400">{t('rc3_music_hint')}</p>
          <div className="flex flex-wrap items-center gap-3">
            <Button variant="outline" className="h-auto gap-1 px-3 py-1 text-xs" disabled={running} onClick={onNewTrack}>
              {running && <Loader2 size={14} className="animate-spin" />}
              {t('rc3_music_new_track')}
            </Button>
            {running && <span className="text-xs text-gray-500">{t('rc3_music_export_waits')}</span>}
          </div>
          {short && picked?.lengthSec != null && (
            <p className="text-xs text-amber-700 dark:text-amber-300" data-testid="music-short-note">
              {interpolate(t('rc3_music_short_note'), { sec: picked.lengthSec.toFixed(1) })}
            </p>
          )}
          <div className="space-y-2">
            {tracks.map((track, i) => (
              <div
                key={track.id}
                className="flex flex-wrap items-center gap-3 rounded-md border border-gray-200 px-3 py-2 text-sm dark:border-gray-700"
                data-testid={`track-${track.id}`}
              >
                <span className="text-gray-700 dark:text-gray-300">
                  {interpolate(t('rc3_music_track_label'), { n: tracks.length - i })}
                </span>
                {(track.status === 'pending' || track.status === 'running') && (
                  <span className="text-gray-500">{t('rc3_music_making')}</span>
                )}
                {track.status === 'failed' && (
                  <span className="text-red-600 dark:text-red-400">
                    {t('rc3_music_failed')}
                    {track.error?.message ? `: ${track.error.message}` : ''}
                  </span>
                )}
                {track.status === 'completed' && (
                  <>
                    {track.lengthSec !== null && (
                      <span className="text-gray-700 dark:text-gray-300">
                        {interpolate(t('rc3_music_track_length'), { sec: track.lengthSec.toFixed(1) })}
                      </span>
                    )}
                    {track.audioUrl && <audio controls preload="none" src={track.audioUrl} className="h-8" />}
                    <Button
                      variant="outline"
                      className="ml-auto h-auto px-3 py-1 text-xs"
                      disabled={track.id === pickedTrackId}
                      onClick={() => onUse(track.id)}
                    >
                      {track.id === pickedTrackId ? t('rc3_music_in_use') : t('rc3_music_use')}
                    </Button>
                  </>
                )}
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
