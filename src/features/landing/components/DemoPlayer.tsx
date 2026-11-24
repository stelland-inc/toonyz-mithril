'use client';

import { Pause, Play } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { IconButton, cn } from '@/ui';
import { HOW_IT_WORKS_POSTER, HOW_IT_WORKS_VIDEO } from '../data';
import type { PageT } from '../hooks/usePageLanguage';
import { useOnScreen } from '../motion/Kit';

const mono = 'font-label text-[10px] uppercase tracking-[0.18em]';
const pad = (n: number) => String(n).padStart(2, '0');

/**
 * The real walkthrough of the pipeline. Plays muted while on screen, pauses
 * off-screen; the viewer can pause it. The HUD timecode is the video's own.
 */
export function DemoPlayer({ t, className }: { t: PageT; className?: string }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const timecodeRef = useRef<HTMLSpanElement>(null);
  const [frameRef, onScreen] = useOnScreen<HTMLDivElement>('0px');
  const [userPaused, setUserPaused] = useState(false);
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    if (onScreen && !userPaused) void video.play().catch(() => undefined);
    else video.pause();
  }, [onScreen, userPaused]);

  function updateTimecode() {
    const video = videoRef.current;
    if (!video || !timecodeRef.current) return;
    const s = Math.floor(video.currentTime);
    const f = Math.floor((video.currentTime % 1) * 24);
    timecodeRef.current.textContent = `00:${pad(Math.floor(s / 60))}:${pad(s % 60)}:${pad(f)}`;
  }

  return (
    <div ref={frameRef} className={cn('relative overflow-hidden rounded-[28px] border border-line-strong bg-surface p-2 shadow-overlay', className)}>
      <div className={cn('flex items-center justify-between px-3 pb-2 pt-1 text-ink-subtle', mono)}>
        <span className="flex items-center gap-2">
          <span className={cn('size-1.5 rounded-full transition-colors duration-300', playing ? 'bg-status-completed' : 'bg-ink-subtle')} aria-hidden />
          {t('mithril_home_watch_pipeline')}
        </span>
        <span ref={timecodeRef} className="tabular-nums text-ink-muted">
          00:00:00:00
        </span>
      </div>
      <div className="relative aspect-video overflow-hidden rounded-[20px] border border-line bg-canvas">
        <video
          ref={videoRef}
          className="absolute inset-0 size-full object-contain"
          muted
          loop
          playsInline
          preload="metadata"
          poster={HOW_IT_WORKS_POSTER}
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onTimeUpdate={updateTimecode}
        >
          <source src={HOW_IT_WORKS_VIDEO} type="video/mp4" />
        </video>
        <div className="absolute bottom-3 left-3">
          <IconButton
            label={playing ? t('mithril_home_video_pause') : t('mithril_home_video_play')}
            variant="subtle"
            className="border border-white/15 bg-canvas/60 text-white backdrop-blur-md hover:bg-canvas/80"
            onClick={() => {
              if (playing) {
                setUserPaused(true);
              } else {
                setUserPaused(false);
                void videoRef.current?.play().catch(() => undefined);
              }
            }}
          >
            {playing ? <Pause /> : <Play className="ml-0.5" fill="currentColor" />}
          </IconButton>
        </div>
      </div>
    </div>
  );
}
