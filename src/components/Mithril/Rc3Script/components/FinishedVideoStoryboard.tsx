'use client';

import { useRef } from 'react';
import { useLanguage } from '@/contexts/LanguageContext';
import { useInViewport } from '@/features/app/hooks';
import type { Rc3Direction, Rc3FinishedVideo, Rc3Run } from '../../services/firestore/types';
import { storyLabels } from '../utils/entityLabels';
import { pictureTime, pieces } from '../utils/finishedVideo';
import { shotLabel } from '../utils/shotLabels';
import { shotBeats } from './ShotView';
import { variantWord } from './variantWord';

/** D13: the video paused at one time, loaded only when it comes near the screen. */
function Picture({ url, time, label }: { url: string; time: number; label: string }) {
  const ref = useRef<HTMLVideoElement>(null);
  const near = useInViewport(ref, { rootMargin: '400px', once: true });
  return (
    <video
      ref={ref}
      src={near ? `${url}#t=${time.toFixed(3)}` : undefined}
      aria-label={label}
      preload="metadata"
      muted
      playsInline
      className="aspect-video w-full rounded-xl bg-black object-contain"
    />
  );
}

/** #1186 R10: one row per shot, with its picture from the video and its words from the direction. */
export default function FinishedVideoStoryboard({
  run,
  direction,
  video,
}: {
  run: Rc3Run;
  direction: Rc3Direction;
  video: Rc3FinishedVideo;
}) {
  const { t } = useLanguage();
  const beats = shotBeats(run.script);
  const labels = storyLabels(run.storyPack, (token) => variantWord(t, token));
  const nameOf = (ref: string) =>
    Object.entries(direction.assetSources).find(([key]) => key === ref || key.endsWith(`:${ref}`))?.[1]?.name ??
    labels[ref] ??
    ref;
  const clips = pieces(video);

  return (
    <div className="space-y-4">
      {direction.directionDigest !== video.directionDigest && (
        <p role="status" className="text-small text-ink-muted">
          {t('rc3_demo_direction_changed')}
        </p>
      )}
      <ol className="space-y-4">
        {(direction.direction?.shots ?? []).map((shot, i) => {
          const lines = shot.primary_beat_ids.filter((id) => beats[id]?.kind === 'dialogue');
          return (
            <li
              key={shot.shot_id}
              data-testid={`demo-row-${shot.shot_id}`}
              className="grid gap-4 rounded-2xl border border-line bg-surface-raised/40 p-4 md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]"
            >
              {clips[i] && (
                <Picture
                  url={video.videoUrl}
                  time={pictureTime(clips[i], video.picks?.[shot.shot_id])}
                  label={shotLabel(t, shot.shot_id)}
                />
              )}
              <div className="min-w-0 space-y-3 text-[15px] leading-[1.65] text-ink">
                <h5 className="text-sm font-semibold">{shotLabel(t, shot.shot_id)}</h5>
                <dl className="space-y-2">
                  <div>
                    <dt className="text-xs font-medium text-ink-muted">{t('rc3_direction_shot_camera')}</dt>
                    <dd>{shot.camera_movement}</dd>
                    <dd>{shot.composition}</dd>
                  </div>
                  {shot.acting.length > 0 && (
                    <div>
                      <dt className="text-xs font-medium text-ink-muted">{t('rc3_direction_shot_acting')}</dt>
                      {shot.acting.map((a) => (
                        <dd key={`${a.actor_ref}-${a.beat_id}`}>
                          <span className="mr-2 font-medium text-brand-strong">{nameOf(a.actor_ref)}</span>
                          {a.instruction}
                        </dd>
                      ))}
                    </div>
                  )}
                  {lines.length > 0 && (
                    <div>
                      <dt className="text-xs font-medium text-ink-muted">{t('rc3_shot_line')}</dt>
                      {lines.map((id) => (
                        <dd key={id}>
                          {beats[id].actors.length > 0 && (
                            <span className="mr-2 font-medium text-brand-strong">{beats[id].actors.map(nameOf).join(', ')}</span>
                          )}
                          {beats[id].text}
                        </dd>
                      ))}
                    </div>
                  )}
                </dl>
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
