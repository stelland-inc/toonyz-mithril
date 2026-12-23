'use client';

import { useRef, useState } from 'react';
import { Play, Plus } from 'lucide-react';
import { Badge, Button } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import type { Rc3Direction, Rc3FinishedVideo } from '../../services/firestore/types';
import { cutsProblem, pieces } from '../utils/finishedVideo';
import { shotLabel } from '../utils/shotLabels';

interface Draft {
  cuts: number[];
  guessed: number[];
}

/** #1186: one clip per shot, played from the one video, and the tools to fix the cuts between them. */
export default function FinishedVideoClips({
  projectId,
  runId,
  direction,
  video,
}: {
  projectId: string;
  runId: string;
  direction: Rc3Direction;
  video: Rc3FinishedVideo;
}) {
  const { t } = useLanguage();
  const player = useRef<HTMLVideoElement>(null);
  const stopAt = useRef<number | null>(null);
  const frame = useRef(0);
  // R18: unsaved cuts live in this tab under the video's job id, so a replaced video never gets them.
  const key = `rc3-demo-cuts:${video.jobId}`;
  const [draft, setDraft] = useState<Draft | null>(() => JSON.parse(sessionStorage.getItem(key) ?? 'null'));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const saved: Draft = { cuts: video.cuts, guessed: video.guessedCuts };
  const { cuts, guessed } = draft ?? saved;
  const dirty = JSON.stringify({ cuts, guessed }) !== JSON.stringify(saved);
  const shots = direction.direction?.shots ?? [];
  const needed = Math.max(shots.length - 1, 0);
  const problem = cutsProblem(cuts, shots.length, video.durationSec);

  function edit(nextCuts: number[], nextGuessed: number[]) {
    const next = {
      cuts: [...nextCuts].sort((a, b) => a - b),
      guessed: nextGuessed.filter((time) => nextCuts.includes(time)).sort((a, b) => a - b),
    };
    sessionStorage.setItem(key, JSON.stringify(next));
    setDraft(next);
    setError(null);
  }
  const now = () => player.current?.currentTime ?? 0;

  // Checked every frame: `timeupdate` fires too rarely and would show the next shot.
  function watch() {
    const v = player.current;
    const end = stopAt.current;
    if (!v || end === null) return;
    if (v.currentTime < end) {
      frame.current = requestAnimationFrame(watch);
      return;
    }
    stopAt.current = null;
    if (v.currentTime - end > 0.5) return; // the person moved on by hand
    v.pause();
    v.currentTime = end - 0.01;
  }
  function playClip(start: number, end: number) {
    const v = player.current;
    if (!v) return;
    cancelAnimationFrame(frame.current);
    stopAt.current = end;
    v.currentTime = start;
    v.play()?.catch(() => {});
    frame.current = requestAnimationFrame(watch);
  }

  async function save() {
    const sent = sessionStorage.getItem(key);
    setSaving(true);
    setError(null);
    try {
      const response = await fetch('/api/rc3-finished-video/orchestrator/cuts', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          projectId,
          runId,
          directionId: direction.id,
          jobId: video.jobId,
          cuts,
          guessedCuts: guessed,
        }),
      });
      if (response.status === 409) throw new Error(t('rc3_demo_save_conflict'));
      if (!response.ok) throw new Error((await response.json()).error);
      // The draft stays on screen until the direction's listener brings the same cuts back.
      // A cut changed during the save is still unsaved, so its draft is kept.
      if (sessionStorage.getItem(key) === sent) sessionStorage.removeItem(key);
    } catch (err) {
      setError((err instanceof Error && err.message) || t('rc3_demo_save_failed'));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-4">
      <video
        ref={player}
        src={video.videoUrl}
        controls
        playsInline
        preload="metadata"
        onPause={() => (stopAt.current = null)}
        className="max-h-[60vh] w-full rounded-2xl bg-black"
      />
      <div className="flex flex-wrap items-center gap-3">
        <p className="text-small text-ink-muted">
          {interpolate(t('rc3_demo_cut_counts'), { found: video.detectedCount, needed })}
        </p>
        <Button variant="secondary" size="sm" onClick={() => !cuts.includes(now()) && edit([...cuts, now()], guessed)}>
          <Plus aria-hidden />
          {t('rc3_demo_add_cut')}
        </Button>
        <Button onClick={save} disabled={!dirty || problem !== null || saving}>
          {t('rc3_demo_save_cuts')}
        </Button>
        {dirty && (
          <p role="status" className="text-small text-ink">
            {t('rc3_demo_unsaved')}
          </p>
        )}
      </div>
      {problem && (
        <p className="text-small text-status-failed">
          {problem === 'count'
            ? interpolate(t('rc3_demo_cuts_count'), { needed, n: cuts.length })
            : t('rc3_demo_cuts_short')}
        </p>
      )}
      {error && (
        <p role="alert" className="text-small text-status-failed">
          {error}
        </p>
      )}
      <ol className="space-y-2">
        {pieces({ cuts, durationSec: video.durationSec }).map(({ start, end }, i) => {
          const shot = shots[i];
          const name = shot ? shotLabel(t, shot.shot_id) : t('rc3_demo_clip_no_shot');
          const isCut = i < cuts.length;
          return (
            <li key={i} data-testid={`demo-clip-${i}`} className="space-y-2 rounded-xl border border-line p-3">
              <div className="flex flex-wrap items-center gap-3 text-sm text-ink">
                <Button variant="secondary" size="sm" onClick={() => playClip(start, end)}>
                  <Play aria-hidden />
                  {t('rc3_demo_play_clip')}
                </Button>
                <span className="font-semibold">{name}</span>
                <span className="text-ink-muted">
                  {interpolate(t('rc3_demo_clip_length'), { sec: (end - start).toFixed(1) })}
                </span>
                {(guessed.includes(start) || guessed.includes(end)) && <Badge>{t('rc3_demo_guessed')}</Badge>}
              </div>
              {/* The cut that ends this clip. */}
              {isCut && (
                <div className="flex flex-wrap items-center gap-2 border-t border-line pt-2 text-small text-ink-muted">
                  <span>{end.toFixed(2)}</span>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => edit(cuts.map((c, j) => (j === i ? now() : c)), guessed.filter((g) => g !== end))}
                  >
                    {t('rc3_demo_move_cut')}
                  </Button>
                  <Button variant="secondary" size="sm" onClick={() => edit(cuts.filter((_, j) => j !== i), guessed)}>
                    {t('rc3_demo_remove_cut')}
                  </Button>
                  {guessed.includes(end) && (
                    <Button variant="secondary" size="sm" onClick={() => edit(cuts, guessed.filter((g) => g !== end))}>
                      {t('rc3_demo_confirm_cut')}
                    </Button>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
