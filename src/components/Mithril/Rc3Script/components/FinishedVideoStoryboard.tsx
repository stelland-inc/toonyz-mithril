'use client';

import { useState } from 'react';
import { LayoutGrid } from 'lucide-react';
import { useLanguage } from '@/contexts/LanguageContext';
import type { Rc3Direction, Rc3FinishedVideo, Rc3Run } from '../../services/firestore/types';
import { storyLabels } from '../utils/entityLabels';
import { pictureTime, pieces } from '../utils/finishedVideo';
import { shotLabel, shotShortLabel } from '../utils/shotLabels';
import FinishedVideoBoard, { FinishedVideoPicture } from './FinishedVideoBoard';
import { shotBeats } from './ShotView';
import { variantWord } from './variantWord';

/** #1186 R10: every shot's picture from the video, and the open shot's words from the direction. */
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
  const [open, setOpen] = useState(0);
  const clips = pieces(video);
  // Without a clip there is no picture to show; the backend always saves one per shot.
  const shots = (direction.direction?.shots ?? []).slice(0, clips.length);
  const tiles = shots.map((shot, i) => ({
    name: shotLabel(t, shot.shot_id),
    short: shotShortLabel(shot.shot_id),
    time: pictureTime(clips[i], video.picks?.[shot.shot_id]),
  }));
  const active = Math.min(open, shots.length - 1);
  const shot = shots[active];
  const lines = shot?.primary_beat_ids.filter((id) => beats[id]?.kind === 'dialogue') ?? [];
  const box = 'rounded-2xl border border-line bg-white/[0.02] px-4 py-3 text-sm leading-relaxed text-ink';
  const term = 'mb-1 text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle';

  return (
    <div className="space-y-4">
      {direction.directionDigest !== video.directionDigest && (
        <p role="status" className="text-small text-ink-muted">
          {t('rc3_demo_direction_changed')}
        </p>
      )}
      <FinishedVideoBoard
        icon={LayoutGrid}
        title={t('rc3_video_shots')}
        videoUrl={video.videoUrl}
        tiles={tiles}
        active={active}
        onOpen={setOpen}
      >
        {shot && (
          <>
            <FinishedVideoPicture
              url={video.videoUrl}
              time={tiles[active].time}
              label={tiles[active].name}
              className="aspect-video w-full rounded-2xl border border-line bg-black object-contain"
            />
            <dl className="grid gap-3">
              <div className={box}>
                <dt className={term}>{t('rc3_direction_shot_camera')}</dt>
                <dd>{shot.camera_movement}</dd>
                <dd>{shot.composition}</dd>
              </div>
              {shot.acting.length > 0 && (
                <div className={box}>
                  <dt className={term}>{t('rc3_direction_shot_acting')}</dt>
                  {shot.acting.map((a) => (
                    <dd key={`${a.actor_ref}-${a.beat_id}`}>
                      <span className="mr-2 font-medium text-brand-strong">{nameOf(a.actor_ref)}</span>
                      {a.instruction}
                    </dd>
                  ))}
                </div>
              )}
              {lines.length > 0 && (
                <div className={box}>
                  <dt className={term}>{t('rc3_shot_line')}</dt>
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
          </>
        )}
      </FinishedVideoBoard>
    </div>
  );
}
