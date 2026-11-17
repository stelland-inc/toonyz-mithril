'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import { Download, Loader2 } from 'lucide-react';

import { Button } from '@/components/shadcnUI/Button';
import { useLanguage } from '@/contexts/LanguageContext';
import { AudioQaLine } from '../components/AudioQaLine';
import { useToast } from '@/hooks/use-toast';
import { interpolate } from '@/lib/i18n';
import type { ExportOptions } from '@/utils/video/exportSpec';
import { subscribeToRc3Clips, subscribeToRc3VideoPlans } from '../../services/firestore/rc3Runs';
import type {
  Rc3Clip,
  Rc3Cut,
  Rc3Direction,
  Rc3Frame,
  Rc3Run,
  Rc3Storyboard,
  Rc3VideoPlan,
} from '../../services/firestore/types';
import ExportDialog from '../../VideoTimeline/ExportDialog';
import type { TimelineClip } from '../../VideoTimeline/mockClips';
import VideoTimelineEditor from '../../VideoTimeline/VideoTimelineEditor';
import { useRc3CutOrchestrator } from '../hooks/useRc3CutOrchestrator';
import { useRc3Upstream } from '../hooks/useRc3Upstream';
import { useRc3Config } from '@/lib/rc3/useRc3Config';
import { rc3TimelineClips } from '../utils/finalCut';
import { formatRc3RunTag } from '../utils/runLabel';
import { Rc3UpstreamPicker } from './Rc3UpstreamPicker';
import { useRc3Step } from './useRc3Step';
import { LedgerPanel } from '../components/LedgerPanel';

/** Hand a finished cut to the browser, like A's timeline export (the same download route). */
function downloadCut(cut: Rc3Cut) {
  if (!cut.videoKey) return;
  const name = cut.downloadFileName ?? 'rc3-cut.mp4';
  const link = document.createElement('a');
  link.href = `/api/video/download?s3FileName=${encodeURIComponent(cut.videoKey)}&downloadFileName=${encodeURIComponent(name)}`;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
}

/** The runtime's code for a verified scene state that could not be read (backend `app.runtime.errors`). */
const STATE_UNAVAILABLE = 'state_unavailable';

/** RC4 SA-P4 P4-C-4: a cut finished without the export contract whose verified scene state could not be read. The cut
 * doc's own error says so; the cut is kept, never the final video. With the contract, the manifest alone decides. */
function isStateUnavailableCut(cut: Rc3Cut): boolean {
  return !cut.manifest && cut.error?.code === STATE_UNAVAILABLE;
}

/** Audit P0.4: a cut is final when it passed the export check, or the PD accepted it. */
export function isRc3CutDeliverable(cut: Rc3Cut): boolean {
  const m = cut.manifest;
  // No export contract: every finished cut is final, as before, unless its scene state could not be read (P4-C-4).
  if (!m) return !isStateUnavailableCut(cut);
  return m.verdict === 'pass' || (m.verdict === 'blocked' && Boolean(m.override?.reason));
}

function ExportVerdict({
  cut,
  onAccept,
}: {
  cut: Rc3Cut;
  onAccept?: (jobId: string, reason: string) => Promise<{ success: boolean; error?: string }>;
}) {
  const { t } = useLanguage();
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const m = cut.manifest;
  if (cut.status !== 'completed') return null;
  if (!m) {
    if (!isStateUnavailableCut(cut)) return null;
    // P4-C-4: no export check to accept against; the same amber verdict as a blocked cut says it is not final.
    return (
      <div className="basis-full space-y-1" data-testid={`cut-verdict-${cut.id}`} data-verdict={STATE_UNAVAILABLE}>
        <div className="font-semibold text-amber-700 dark:text-amber-300">{t('rc3_cut_verdict_state_unavailable')}</div>
        <div className="text-xs text-gray-700 dark:text-gray-300">{t('rc3_cut_verdict_state_unavailable_why')}</div>
      </div>
    );
  }
  const accepted = m.verdict === 'blocked' && Boolean(m.override?.reason);
  const label =
    m.verdict === 'pass'
      ? t('rc3_cut_verdict_pass')
      : m.verdict === 'draft'
        ? t('rc3_cut_verdict_draft')
        : accepted
          ? t('rc3_cut_verdict_accepted')
          : t('rc3_cut_verdict_blocked');
  const tone = m.verdict === 'pass' || accepted ? 'text-green-700 dark:text-green-300' : 'text-amber-700 dark:text-amber-300';
  const why: string[] = [];
  if (m.length.targetSec && m.length.measuredSec !== null && m.length.deltaSec !== undefined) {
    why.push(
      interpolate(t('rc3_cut_verdict_length'), {
        sec: m.length.measuredSec.toFixed(1),
        target: m.length.targetSec.toFixed(0),
        delta: `${m.length.deltaSec > 0 ? '+' : ''}${m.length.deltaSec.toFixed(1)}`,
      })
    );
  }
  if (m.silentLines.length) why.push(interpolate(t('rc3_cut_verdict_silent'), { lines: m.silentLines.join(', ') }));
  if (m.leftOutLines.length) why.push(interpolate(t('rc3_cut_verdict_left_out'), { lines: m.leftOutLines.join(', ') }));
  const truncated = m.lines.filter((line) => line.truncated).map((line) => line.beatId);
  if (truncated.length) why.push(interpolate(t('rc3_cut_verdict_truncated'), { lines: truncated.join(', ') }));
  if (m.blocking.includes(STATE_UNAVAILABLE)) why.push(t('rc3_cut_verdict_state_unavailable_why'));
  const accept = async () => {
    if (!onAccept) return;
    setBusy(true);
    setError(null);
    const result = await onAccept(cut.id, reason.trim());
    setBusy(false);
    if (!result.success) setError(result.error ?? '');
  };
  return (
    <div className="basis-full space-y-1" data-testid={`cut-verdict-${cut.id}`} data-verdict={m.verdict}>
      <div className={`font-semibold ${tone}`}>{label}</div>
      {why.length > 0 && <div className="text-xs text-gray-700 dark:text-gray-300">{why.join(' · ')}</div>}
      {accepted && (
        <div className="text-xs text-gray-600 dark:text-gray-400">
          {interpolate(t('rc3_cut_verdict_accepted_reason'), { reason: m.override?.reason ?? '' })}
        </div>
      )}
      {m.verdict === 'blocked' && !accepted && onAccept && (
        <div className="flex flex-wrap items-center gap-2">
          <input
            className="min-w-[16rem] flex-1 rounded border border-gray-300 px-2 py-1 text-xs dark:border-gray-600 dark:bg-gray-900"
            placeholder={t('rc3_cut_accept_reason_placeholder')}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            data-testid={`cut-accept-reason-${cut.id}`}
          />
          <Button
            variant="outline"
            className="h-auto px-3 py-1 text-xs"
            disabled={busy || reason.trim().length < 10}
            onClick={accept}
            data-testid={`cut-accept-${cut.id}`}
          >
            {t('rc3_cut_accept')}
          </Button>
          {error && <span className="text-xs text-red-600 dark:text-red-400">{error}</span>}
        </div>
      )}
    </div>
  );
}

function CutRow({
  cut,
  onAccept,
}: {
  cut: Rc3Cut;
  onAccept?: (jobId: string, reason: string) => Promise<{ success: boolean; error?: string }>;
}) {
  const { t } = useLanguage();
  const when = cut.createdAt ? new Date(cut.createdAt.seconds * 1000).toLocaleString() : '';
  return (
    <div
      className="flex flex-wrap items-center gap-3 rounded-md border border-gray-200 px-3 py-2 text-sm dark:border-gray-700"
      data-testid={`cut-${cut.id}`}
    >
      <span className="text-gray-700 dark:text-gray-300">{when}</span>
      {cut.durationSec !== null && (
        <span className="text-gray-700 dark:text-gray-300">
          {interpolate(t('rc3_cut_length'), { sec: cut.durationSec.toFixed(1) })}
        </span>
      )}
      {cut.leftOut.length > 0 && (
        <span className="text-amber-700 dark:text-amber-300">
          {interpolate(t('rc3_cut_left_out_count'), { n: cut.leftOut.length })}
        </span>
      )}
      {cut.status === 'completed' && cut.soundBed && (
        <span
          className={cut.soundBed.mixed ? 'text-gray-600 dark:text-gray-400' : 'text-amber-700 dark:text-amber-300'}
          data-testid={`cut-sound-${cut.id}`}
        >
          {cut.soundBed.mixed
            ? interpolate(t('rc3_cut_sound_mixed'), {
                beds: cut.soundBed.beds ?? 0,
                music: cut.soundBed.music ?? 0,
                foley: cut.soundBed.foley ?? 0,
              })
            : interpolate(t('rc3_cut_sound_unmixed'), { error: cut.soundBed.error ?? '' })}
        </span>
      )}
      {cut.status === 'completed' && cut.jlCuts && cut.jlCuts.overlaps.length > 0 && (
        <span
          className={cut.jlCuts.mixed ? 'text-gray-600 dark:text-gray-400' : 'text-amber-700 dark:text-amber-300'}
          data-testid={`cut-jl-${cut.id}`}
          title={cut.jlCuts.overlaps
            .map((o) => `${o.kind} ${o.after}→${o.before} ${o.sec}s${o.captionCarried ? ' +cc' : ''}`)
            .join(', ')}
        >
          {cut.jlCuts.mixed
            ? interpolate(t('rc3_cut_jl'), {
                j: cut.jlCuts.overlaps.filter((o) => o.kind === 'J').length,
                l: cut.jlCuts.overlaps.filter((o) => o.kind === 'L').length,
              })
            : interpolate(t('rc3_cut_jl_unmixed'), { error: cut.jlCuts.error ?? '' })}
        </span>
      )}
      {cut.status === 'completed' && <AudioQaLine qa={cut.audioQa} testId={`cut-audio-qa-${cut.id}`} />}
      {cut.status === 'completed' && cut.vocalLayer && (
        <span
          className={cut.vocalLayer.mixed && !cut.vocalLayer.errors.length ? 'text-gray-600 dark:text-gray-400' : 'text-amber-700 dark:text-amber-300'}
          data-testid={`cut-vocal-${cut.id}`}
        >
          {cut.vocalLayer.mixed || !cut.vocalLayer.error
            ? interpolate(t('rc3_cut_vocal'), { laid: cut.vocalLayer.laid.length, cues: cut.vocalLayer.cues })
            : interpolate(t('rc3_cut_vocal_failed'), { error: cut.vocalLayer.error })}
          {cut.vocalLayer.errors.length > 0 &&
            ` ${interpolate(t('rc3_cut_vocal_errors'), { count: cut.vocalLayer.errors.length })}`}
        </span>
      )}
      {cut.status === 'completed' && cut.dialogueCheck && (
        <span
          className={cut.dialogueCheck.issues.length ? 'text-amber-700 dark:text-amber-300' : 'text-gray-600 dark:text-gray-400'}
          data-testid={`cut-dialogue-check-${cut.id}`}
        >
          {cut.dialogueCheck.issues.length
            ? interpolate(t('rc3_cut_dialogue_issues'), {
                count: cut.dialogueCheck.issues.length,
                lines: cut.dialogueCheck.issues.map((i) => i.lineId).join(', '),
              })
            : interpolate(t('rc3_cut_dialogue_ok'), { lines: cut.dialogueCheck.lines })}
        </span>
      )}
      {cut.status === 'completed' && cut.loudness && (
        <span
          className={cut.loudness.error ? 'text-amber-700 dark:text-amber-300' : 'text-gray-600 dark:text-gray-400'}
          data-testid={`cut-loudness-${cut.id}`}
        >
          {cut.loudness.error
            ? interpolate(t('rc3_cut_loudness_failed'), { error: cut.loudness.error })
            : interpolate(t('rc3_cut_loudness'), {
                lufs: (cut.loudness.lufs ?? 0).toFixed(1),
                tp: (cut.loudness.truePeak ?? 0).toFixed(1),
                target: (cut.loudness.target?.lufs ?? 0).toFixed(0),
              })}
        </span>
      )}
      {cut.status === 'failed' && (
        <span className="text-red-600 dark:text-red-400">
          {t('rc3_cut_status_failed')}
          {cut.error?.message ? `: ${cut.error.message}` : ''}
        </span>
      )}
      {cut.status === 'cancelled' && <span className="text-gray-500">{t('rc3_cut_status_cancelled')}</span>}
      {cut.status === 'completed' && cut.videoKey && (
        <Button variant="outline" className="ml-auto h-auto gap-1 px-3 py-1 text-xs" onClick={() => downloadCut(cut)}>
          <Download size={14} />
          {isRc3CutDeliverable(cut) ? t('rc3_cut_download') : t('rc3_cut_download_not_final')}
        </Button>
      )}
      <ExportVerdict cut={cut} onAccept={onAccept} />
    </div>
  );
}

interface FinalCutProps {
  projectId: string;
  run: Rc3Run;
  direction: Rc3Direction;
  storyboard: Rc3Storyboard;
  frames: Rc3Frame[];
  plan: Rc3VideoPlan;
}

/** The cut of one plan: warnings, the timeline, export, and the cuts made so far. */
function FinalCut({ projectId, run, direction, storyboard, frames, plan }: FinalCutProps) {
  // Audit P1.5 (DUR-05): with the duration planner, the plan fits the target; speed stays 1x.
  const speedLocked = Boolean(useRc3Config()?.durationPlanner);
  const { t } = useLanguage();
  const { toast } = useToast();
  const [clips, setClips] = useState<Rc3Clip[] | null>(null);
  const [edited, setEdited] = useState<TimelineClip[] | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    setClips(null);
    return subscribeToRc3Clips(projectId, run.id, direction.id, storyboard.id, plan.id, setClips);
  }, [projectId, run.id, direction.id, storyboard.id, plan.id]);

  // A cut finishing while this page is open downloads once; the toast says why it started.
  const handleCutUpdate = useCallback(
    (cut: Rc3Cut) => {
      if (cut.status === 'completed' && !isRc3CutDeliverable(cut)) {
        // Audit P0.4: a blocked cut or a silent draft is kept, but not handed over as the video; so is a cut whose
        // scene state could not be read without the export contract (P4-C-4), which has no export check to name.
        toast({
          variant: 'destructive',
          title: isStateUnavailableCut(cut) ? t('rc3_cut_state_unavailable_toast') : t('rc3_cut_blocked_toast'),
        });
      } else if (cut.status === 'completed') {
        downloadCut(cut);
        toast({ title: t('rc3_cut_done_toast') });
      } else if (cut.status === 'failed') {
        toast({
          variant: 'destructive',
          title: t('rc3_cut_status_failed'),
          description: cut.error?.message,
        });
      }
    },
    [toast, t]
  );

  const { cuts, running, submitJob, acceptCut, pendingCompletedUpdates, clearPendingUpdates } = useRc3CutOrchestrator({
    projectId,
    runId: run.id,
    directionId: direction.id,
    storyboardId: storyboard.id,
    planId: plan.id,
    onCutUpdate: handleCutUpdate,
  });

  // Cuts that finished while the page was closed are listed, never replayed as a download (R8).
  useEffect(() => {
    if (pendingCompletedUpdates.length > 0) clearPendingUpdates();
  }, [pendingCompletedUpdates, clearPendingUpdates]);

  const cut = useMemo(
    () =>
      clips === null
        ? null
        : rc3TimelineClips({ plan, clips, frames, storyboard, direction, script: run.script }),
    [plan, clips, frames, storyboard, direction, run.script]
  );

  // The editor keeps its own copy of the clips; a new draw or a changed pick reseeds it (new key
  // remounts it, and it reports its clips again on mount).
  const seedKey = cut ? cut.timelineClips.map((c) => `${c.id}:${cut.videoKeyByShot[c.id]}`).join('|') : '';
  if (cut === null) {
    return <div className="text-sm text-gray-500">…</div>;
  }

  const handleExport = async (options: ExportOptions) => {
    setSubmitting(true);
    const response = await submitJob({
      clips: (edited ?? cut.timelineClips)
        .filter((c) => cut.videoKeyByShot[c.id])
        .map((c) => ({
          shotId: c.id,
          videoKey: cut.videoKeyByShot[c.id],
          trimIn: c.trimIn,
          trimOut: c.trimOut,
          playbackRate: speedLocked ? 1 : c.playbackRate,
          volume: c.volume,
          fadeIn: c.fadeIn,
          fadeOut: c.fadeOut,
          caption: c.caption,
          captionCues: c.captionCues,
        })),
      captionsEnabled: true,
      exportOptions: options,
    });
    setSubmitting(false);
    if (response.success) {
      setDialogOpen(false);
    } else {
      toast({ variant: 'destructive', title: t('rc3_cut_submit_failed'), description: response.error });
    }
  };

  const noteLines = cut.timelineClips.flatMap((clip) =>
    (cut.notes[clip.id] ?? []).map((note) => ({
      key: `${clip.id}:${note}`,
      text: interpolate(t(note === 'stale' ? 'rc3_cut_note_stale' : 'rc3_cut_note_older_draw'), {
        n: clip.label.replace('#', ''),
      }),
    }))
  );
  const latest = cuts[0] ?? null;
  const earlier = cuts.slice(1);
  const runningCut = cuts.find((c) => c.status === 'pending' || c.status === 'running') ?? null;
  const canExport = cut.timelineClips.length > 0 && !running && !submitting;

  return (
    <div className="space-y-4">
      {(cut.leftOut.length > 0 || noteLines.length > 0) && (
        <div
          className="space-y-1 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-800 dark:border-amber-700 dark:bg-amber-900/20 dark:text-amber-200"
          data-testid="cut-notes"
        >
          {cut.leftOut.length > 0 && (
            <p>
              {interpolate(t('rc3_cut_left_out'), { shots: cut.leftOut.map((l) => `#${l.number}`).join(', ') })}
            </p>
          )}
          {noteLines.map((line) => (
            <p key={line.key}>{line.text}</p>
          ))}
        </div>
      )}

      {cut.timelineClips.length === 0 ? (
        <p className="text-sm text-gray-600 dark:text-gray-400">{t('rc3_cut_no_ready_clips')}</p>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="text-xs text-gray-500 dark:text-gray-400">{t('rc3_cut_captions_note')}</span>
            <Button onClick={() => setDialogOpen(true)} disabled={!canExport} className="gap-2">
              {running ? <Loader2 size={16} className="animate-spin" /> : <Download size={16} />}
              {runningCut
                ? interpolate(t('rc3_cut_exporting'), { percent: Math.round(runningCut.progress * 100) })
                : t('rc3_cut_export')}
            </Button>
          </div>
          <ExportDialog
            open={dialogOpen}
            isExporting={submitting}
            onOpenChange={setDialogOpen}
            onConfirm={(options) => void handleExport(options)}
          />
          <div className="rounded-lg bg-[#0E0E0E] p-4">
            <VideoTimelineEditor
              key={seedKey}
              initialClips={cut.timelineClips}
              onClipsChange={setEdited}
              speedLocked={speedLocked}
            />
          </div>
        </>
      )}

      {latest && (
        <div className="space-y-2">
          <div className="text-xs font-bold text-gray-500 dark:text-gray-400">{t('rc3_cut_latest')}</div>
          <CutRow cut={latest} onAccept={acceptCut} />
        </div>
      )}
      {earlier.length > 0 && (
        <details className="space-y-2" data-testid="earlier-cuts">
          <summary className="cursor-pointer text-xs font-bold text-gray-500 dark:text-gray-400">
            {interpolate(t('rc3_cut_earlier'), { n: earlier.length })}
          </summary>
          <div className="space-y-2 pt-2">
            {earlier.map((c) => (
              <CutRow key={c.id} cut={c} onAccept={acceptCut} />
            ))}
          </div>
        </details>
      )}
    </div>
  );
}

/** RC3 stepper step: cut one video plan's clips into one finished video (#1017 D1, D2, D18). */
export default function Rc3FinalCutStep() {
  const { t } = useLanguage();
  const step = useRc3Step();
  const up = useRc3Upstream(step.projectId, step.enabled, 3, step.rc3Selection);
  const [plans, setPlans] = useState<Rc3VideoPlan[]>([]);

  const runId = up.run?.id ?? null;
  const directionId = up.direction?.id ?? null;
  const storyboardId = up.storyboard?.id ?? null;
  useEffect(() => {
    setPlans([]);
    if (!step.enabled || !step.projectId || !runId || !directionId || !storyboardId) return;
    return subscribeToRc3VideoPlans(step.projectId, runId, directionId, storyboardId, setPlans);
  }, [step.enabled, step.projectId, runId, directionId, storyboardId]);

  if (!step.enabled) {
    return <div className="p-6 text-sm text-gray-600 dark:text-gray-400">{t('rc3_script_disabled')}</div>;
  }

  // The plan picked in rc3-video, else the newest (plans arrive newest first).
  const plan = plans.find((p) => p.id === step.rc3Selection.planId) ?? plans[0] ?? null;

  return (
    <div className="mx-auto w-full max-w-6xl space-y-4">
      <h2 className="text-xl font-bold text-gray-900 dark:text-gray-100">{t('rc3_cut_step_title')}</h2>
      <Rc3UpstreamPicker
        labelKey="rc3_step_pick_run"
        missingKey="rc3_step_approve_script_first"
        options={up.runs.map((r) => ({
          id: r.id,
          label: formatRc3RunTag(up.runTags[r.id], (n) => interpolate(t('rc3_script_source_part'), { n })),
        }))}
        selectedId={up.run?.id ?? null}
        onChange={(id) => step.setRc3Selection({ runId: id, directionId: null, storyboardId: null })}
        approveStageId={step.stageIdOf('rc3-script')}
        onGoApprove={step.goToStage}
      />
      {up.run && (
        <Rc3UpstreamPicker
          labelKey="rc3_step_pick_direction"
          missingKey="rc3_step_approve_direction_first"
          options={up.directions.map((d, i) => ({ id: d.id, label: `#${i + 1}` }))}
          selectedId={up.direction?.id ?? null}
          onChange={(id) => step.setRc3Selection({ directionId: id, storyboardId: null })}
          approveStageId={step.stageIdOf('rc3-direction')}
          onGoApprove={step.goToStage}
        />
      )}
      {up.run && up.direction && (
        <Rc3UpstreamPicker
          labelKey="rc3_step_pick_storyboard"
          missingKey="rc3_step_approve_storyboard_first"
          options={up.storyboards.map((s, i) => ({ id: s.id, label: `#${i + 1}` }))}
          selectedId={up.storyboard?.id ?? null}
          onChange={(id) => step.setRc3Selection({ storyboardId: id })}
          approveStageId={step.stageIdOf('rc3-storyboard')}
          onGoApprove={step.goToStage}
        />
      )}
      {up.run && up.direction && up.storyboard && (
        <Rc3UpstreamPicker
          labelKey="rc3_step_pick_video_plan"
          missingKey="rc3_step_make_video_first"
          options={plans.map((p, i) => ({ id: p.id, label: `#${i + 1}` }))}
          selectedId={plan?.id ?? null}
          onChange={(id) => step.setRc3Selection({ planId: id })}
          approveStageId={step.stageIdOf('rc3-video')}
          onGoApprove={step.goToStage}
        />
      )}
      {up.run && up.direction && up.storyboard && plan && step.projectId && (
        <FinalCut
          key={plan.id}
          projectId={step.projectId}
          run={up.run}
          direction={up.direction}
          storyboard={up.storyboard}
          frames={up.frames}
          plan={plan}
        />
      )}
      {step.projectId && (
        // Batch 14: lasting facts proposed when a cut completes, for the PD to decide.
        <LedgerPanel projectId={step.projectId} approver={step.approver} />
      )}
    </div>
  );
}
