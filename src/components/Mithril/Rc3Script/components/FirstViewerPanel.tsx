'use client';

import { useState } from 'react';
import { Eye, Loader2 } from 'lucide-react';
import { cn } from '@/ui';
import { Button } from '@/features/studio/StudioButton';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import { actionFailureText, saidNotNow } from '@/lib/credits/refusal';
import { firstViewerUsd } from '@/lib/paid/paidActions';
import type { Rc3Cut, Rc3FirstViewer, Rc3FirstViewerResult, Rc3ViewerLevel } from '../../services/firestore/types';
import { sceneLabel, shotLabel } from '../utils/shotLabels';

/** The server's `STUCK_AFTER_S`: a look left running by a process that stopped no longer counts. */
const STUCK_AFTER_MS = 900_000;

const LEVEL: Record<Rc3ViewerLevel, { key: TranslationKey; tone: string }> = {
  yes: { key: 'rc3_viewer_yes', tone: 'text-status-completed' },
  partly: { key: 'rc3_viewer_partly', tone: 'text-status-draft' },
  no: { key: 'rc3_viewer_no', tone: 'text-status-failed' },
};
const FIX: Record<Rc3FirstViewerResult['breaks'][number]['cause'], TranslationKey> = {
  action: 'rc3_viewer_fix_action',
  join: 'rc3_viewer_fix_join',
  words: 'rc3_viewer_fix_words',
  sound: 'rc3_viewer_fix_sound',
  order: 'rc3_viewer_fix_order',
};
/** What the server refuses with, where it has a plain sentence of its own. */
const REFUSED: Record<string, TranslationKey> = {
  no_timeline: 'rc3_viewer_no_timeline',
  too_long: 'rc3_viewer_too_long',
  no_story: 'rc3_viewer_no_story',
};

/** "SCENE_004" -> "Scene 4"; an id that carries the scene's name is shown with it, as elsewhere. */
const sceneOf = (t: (key: TranslationKey) => string, sceneId: string) => {
  const n = /^SCENE_0*(\d+)$/i.exec(sceneId)?.[1];
  return n ? interpolate(t('rc3_viewer_scene'), { n }) : sceneLabel(t, sceneId);
};

const clock = (sec: number) => `${Math.floor(sec / 60)}:${String(Math.floor(sec % 60)).padStart(2, '0')}`;

export function firstViewerRunning(look: Rc3FirstViewer | null | undefined, now = Date.now()): boolean {
  return look?.status === 'running' && now - Date.parse(look.startedAt) < STUCK_AFTER_MS;
}

/**
 * Step 6 story audit, part 4: what a viewer who was told nothing of the story understood of this finished cut, and at which
 * second the story breaks. It only informs: no approval depends on it and nothing is made again.
 */
export function FirstViewerPanel({
  cut,
  onAsk,
}: {
  cut: Rc3Cut;
  onAsk: (jobId: string, durationSec: number | null) => Promise<{ success: boolean; error?: string; code?: string }>;
}) {
  const { t } = useLanguage();
  const [asking, setAsking] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const look = cut.firstViewer;
  const running = firstViewerRunning(look);
  const result = look?.result; // an earlier one stays until a new look takes its place
  const failed = look && !running && look.status !== 'done';

  const ask = async () => {
    setAsking(true);
    setRefused(null);
    const answer = await onAsk(cut.id, cut.durationSec);
    setAsking(false);
    if (answer.success || saidNotNow(answer.error)) return;
    const known = answer.code ? REFUSED[answer.code] : undefined;
    setRefused(known ? t(known) : actionFailureText(answer.error));
  };

  return (
    <section
      className="basis-full space-y-3 rounded-2xl border border-line bg-white/[0.02] px-4 py-3"
      data-testid={`first-viewer-${cut.id}`}
      aria-label={t('rc3_viewer_title')}
    >
      <div className="flex flex-wrap items-center gap-2.5">
        <Eye className="size-4 shrink-0 text-ink-muted" aria-hidden />
        <h4 className="text-sm font-semibold text-ink">{t('rc3_viewer_title')}</h4>
        {!running && (
          <Button variant="outline" size="sm" className="ml-auto" disabled={asking} onClick={() => void ask()} data-testid={`first-viewer-ask-${cut.id}`}>
            {asking && <Loader2 className="size-3.5 animate-spin" aria-hidden />}
            {interpolate(t(result ? 'rc3_viewer_again' : 'rc3_viewer_ask'), { usd: firstViewerUsd(cut.durationSec).toFixed(2) })}
          </Button>
        )}
      </div>
      {!result && !running && <p className="text-xs leading-relaxed text-ink-muted">{t('rc3_viewer_about')}</p>}
      {running && (
        <p className="flex items-center gap-2 text-xs text-ink-muted" role="status">
          <Loader2 className="size-3.5 animate-spin" aria-hidden />
          {t('rc3_viewer_running')}
        </p>
      )}
      {(refused || failed) && (
        <p className="text-xs text-status-failed" role="alert">
          {refused ?? t(REFUSED[look?.error ?? ''] ?? 'rc3_viewer_failed')}
        </p>
      )}
      {result && <FirstViewerResult result={result} />}
    </section>
  );
}

function FirstViewerResult({ result }: { result: Rc3FirstViewerResult }) {
  const { t } = useLanguage();
  const head = 'text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle';
  const at = (sec: number, shotId: string | null) => [clock(sec), shotId && shotLabel(t, shotId)].filter(Boolean).join(' · ');
  const level = (l: Rc3ViewerLevel) => <span className={cn('font-medium', LEVEL[l].tone)}>{t(LEVEL[l].key)}</span>;
  return (
    <div className="space-y-4 text-[13px] leading-relaxed text-ink-muted">
      <div className="space-y-2">
        <p className={cn('text-sm font-semibold', result.breaks.length ? 'text-status-draft' : 'text-status-completed')}>
          {result.breaks.length ? interpolate(t('rc3_viewer_breaks'), { n: result.breaks.length }) : t('rc3_viewer_holds')}
        </p>
        {result.breaks.length > 0 && (
          <ol className="space-y-2">
            {result.breaks.map((b, i) => (
              <li key={i} className="rounded-xl border border-line px-3 py-2.5" data-testid={`first-viewer-break-${i}`}>
                <div className="font-semibold tabular-nums text-ink">{at(b.atSec, b.shotId)}</div>
                <div>{b.what}</div>
                {b.why && <div>{interpolate(t('rc3_viewer_expected'), { why: b.why })}</div>}
                <div className="text-ink">{t(FIX[b.cause])}</div>
              </li>
            ))}
          </ol>
        )}
      </div>
      <div>
        <div className={head}>{t('rc3_viewer_in_short')}</div>
        <p>{result.inShort}</p>
      </div>
      <div>
        <div className={head}>{t('rc3_viewer_scenes')}</div>
        <ul>
          {result.scenes.map((s) => (
            <li key={s.sceneId}>
              <span className="tabular-nums">{clock(s.fromSec)}</span> · <span className="text-ink">{sceneOf(t, s.sceneId)}</span> · {level(s.understood)}
              {s.missing && <span>: {s.missing}</span>}
            </li>
          ))}
        </ul>
      </div>
      {result.moments.length > 0 && (
        <div>
          <div className={head}>{t('rc3_viewer_moments')}</div>
          <ul>
            {result.moments.map((m) => (
              <li key={m.beatId}>
                <span className="tabular-nums">{at(m.fromSec, m.shotId)}</span> · <span className="text-ink">{m.effect}</span> · {level(m.landed)}
                {m.felt && <span>: {m.felt}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
      <div>
        <div className={head}>{t('rc3_viewer_question')}</div>
        <p>
          {result.questionLeft || t('rc3_viewer_question_none')}
          {result.question.left !== 'none' && <> · {level(result.question.left)}</>}
        </p>
        {result.question.approved && <p>{interpolate(t('rc3_viewer_question_approved'), { q: result.question.approved })}</p>}
      </div>
    </div>
  );
}
