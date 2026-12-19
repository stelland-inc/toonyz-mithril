'use client';

import { Loader2, Music } from 'lucide-react';

import { ExpertSwitch } from '@/features/app/ExpertSwitch';
import { Button } from '@/features/studio/StudioButton';
import { cn } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import { jobFailureText } from '@/lib/credits/refusal';
import type { Rc3MusicTrack } from '../../services/firestore/types';
import { rc3MusicPriceUsd } from '../utils/finalCut';
import { Rc3StopJob } from './Rc3StopJob';

interface Rc3MusicPanelProps {
  enabled: boolean;
  /** Newest first. */
  tracks: Rc3MusicTrack[];
  pickedTrackId: string | null;
  /** A track is being made: "New track" waits and export waits. */
  running: boolean;
  /** The timeline's current length in seconds. */
  timelineSec: number;
  /** Turns music on or off; offered only once a finished track exists (or to turn it off). Free. */
  onToggle: (enabled: boolean) => void;
  /** Asks for a new track (a paid job; the page's confirmation guard asks the PD first). */
  onNewTrack: () => void;
  onUse: (trackId: string) => void;
  /** Stops the running track's job; absent = no stop button. */
  onCancel?: (jobId: string) => Promise<{ success: boolean; error?: string }>;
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
  onCancel,
}: Rc3MusicPanelProps) {
  const { t } = useLanguage();
  const picked = tracks.find((track) => track.id === pickedTrackId && track.status === 'completed') ?? null;
  // The switch never starts a paid job: with no finished track it cannot be turned on, and an explicit button asks
  // for the first track instead (final-cut fix 2026-12-18; before, switching on started one at once).
  const hasFinished = tracks.some((track) => track.status === 'completed');
  const runningTrack = tracks.find((track) => track.status === 'pending' || track.status === 'running') ?? null;
  const stopTarget = runningTrack ?? tracks[0] ?? null;
  const showTracks = enabled || (!hasFinished && tracks.length > 0);
  // D13: a track shorter than the video leaves a silent tail; say so, never loop it.
  const short = picked?.lengthSec != null && picked.lengthSec < timelineSec - 0.5;

  return (
    // Merge #1057 (owner decision 2026-11-24): rc4's studio look (tokens, StudioButton, switch pill).
    <section
      className="space-y-3 rounded-3xl border border-line bg-surface-raised/30 px-5 py-4 shadow-card"
      data-testid="music-panel"
    >
      <div className="flex flex-wrap items-center gap-3">
        <span aria-hidden className="flex size-8 items-center justify-center rounded-xl bg-brand/15 text-brand-strong">
          <Music className="size-4" />
        </span>
        <ExpertSwitch
          className="inline-flex"
          checked={enabled}
          onChange={onToggle}
          disabled={!hasFinished && !enabled}
          label={t('rc3_music_switch')}
        />
        <div className="ml-auto flex flex-wrap items-center gap-3">
          {running && <span className="text-xs text-ink-subtle">{t('rc3_music_export_waits')}</span>}
          {onCancel && stopTarget && (
            <Rc3StopJob
              jobId={stopTarget.id}
              status={stopTarget.status}
              label={t('rc3_music_cancel')}
              onStop={onCancel}
              testId="music-stop"
            />
          )}
          {!hasFinished ? (
            <Button
              variant="outline"
              size="sm"
              className="gap-1.5"
              disabled={running}
              onClick={onNewTrack}
              data-testid="music-make-track"
            >
              {running && <Loader2 size={14} className="animate-spin" />}
              {t('rc3_music_make_track')}
            </Button>
          ) : (
            enabled && (
              <Button variant="outline" size="sm" className="gap-1.5" disabled={running} onClick={onNewTrack}>
                {running && <Loader2 size={14} className="animate-spin" />}
                {t('rc3_music_new_track')}
              </Button>
            )
          )}
        </div>
      </div>
      {!hasFinished && !enabled && (
        <p className="text-xs text-ink-muted">
          {interpolate(t('rc3_music_needs_track'), { usd: rc3MusicPriceUsd(timelineSec).toFixed(2) })}
        </p>
      )}
      {showTracks && (
        <>
          <p className="text-xs text-ink-muted">{t('rc3_music_hint')}</p>
          {short && picked?.lengthSec != null && (
            <p
              className="rounded-2xl border border-status-draft/25 bg-status-draft/[0.08] px-4 py-2 text-xs text-status-draft"
              data-testid="music-short-note"
            >
              {interpolate(t('rc3_music_short_note'), { sec: picked.lengthSec.toFixed(1) })}
            </p>
          )}
          <div className="space-y-2">
            {tracks.map((track, i) => {
              const inUse = track.id === pickedTrackId;
              return (
                <div
                  key={track.id}
                  className={cn(
                    'flex flex-wrap items-center gap-3 rounded-2xl border px-4 py-2.5 text-sm',
                    inUse ? 'border-brand-strong/35 bg-brand/[0.08]' : 'border-line bg-white/[0.02]',
                  )}
                  data-testid={`track-${track.id}`}
                >
                  <span className="font-medium text-ink">
                    {interpolate(t('rc3_music_track_label'), { n: tracks.length - i })}
                  </span>
                  {(track.status === 'pending' || track.status === 'running') && (
                    <span className="inline-flex items-center gap-1.5 text-xs text-ink-muted">
                      <Loader2 size={12} className="animate-spin" />
                      {t('rc3_music_making')}
                    </span>
                  )}
                  {track.status === 'failed' && (
                    <span className="text-xs text-status-failed">
                      {t('rc3_music_failed')}
                      {track.error?.message ? `: ${jobFailureText(track.error.message)}` : ''}
                    </span>
                  )}
                  {track.status === 'completed' && (
                    <>
                      {track.lengthSec !== null && (
                        <span className="text-xs tabular-nums text-ink-muted">
                          {interpolate(t('rc3_music_track_length'), { sec: track.lengthSec.toFixed(1) })}
                        </span>
                      )}
                      {track.audioUrl && <audio controls preload="none" src={track.audioUrl} className="h-8" />}
                      <Button variant={inUse ? 'secondary' : 'outline'} size="sm" className="ml-auto" disabled={inUse} onClick={() => onUse(track.id)}>
                        {inUse ? t('rc3_music_in_use') : t('rc3_music_use')}
                      </Button>
                    </>
                  )}
                </div>
              );
            })}
          </div>
        </>
      )}
    </section>
  );
}
