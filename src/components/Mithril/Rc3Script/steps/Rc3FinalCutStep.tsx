'use client';

import { singleClipVoice } from '../../services/firestore/types';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, CheckCircle, Clapperboard, Download, Film, History, Loader2, Scissors } from 'lucide-react';
import { Input, cn } from '@/ui';
import { Panel, WorkspaceTitle, WorkspaceToolbar } from '@/features/studio/Workspace';

import { Button } from '@/features/studio/StudioButton';
import { useLanguage } from '@/contexts/LanguageContext';
import { AudioQaLine } from '../components/AudioQaLine';
import { FirstViewerPanel } from '../components/FirstViewerPanel';
import { ReadStateBox } from '../components/ReadStateBox';
import { useToast } from '@/hooks/use-toast';
import { interpolate } from '@/lib/i18n';
import type { ExportOptions } from '@/utils/video/exportSpec';
import { rc3SceneTextsForRun } from '@/lib/rc3/sceneText';
import { ExpertSwitch } from '@/features/app/ExpertSwitch';
import {
  saveRc3Captions,
  saveRc3TimelineEdit,
  setRc3PlanMusic,
  subscribeToRc3Clips,
  subscribeToRc3VideoPlans,
} from '../../services/firestore/rc3Runs';
import type {
  Rc3AssetSource,
  Rc3Clip,
  Rc3Cut,
  Rc3Direction,
  Rc3Frame,
  Rc3MusicTrack,
  Rc3Run,
  Rc3Storyboard,
  Rc3TimelineEdit,
  Rc3VideoPlan,
} from '../../services/firestore/types';
import type { ReadState } from '../../services/firestore/liveList';
import ExportDialog from '../../VideoTimeline/ExportDialog';
import type { TimelineClip } from '../../VideoTimeline/mockClips';
import VideoTimelineEditor from '../../VideoTimeline/VideoTimelineEditor';
import { Rc3MusicPanel } from '../components/Rc3MusicPanel';
import { Rc3StopJob } from '../components/Rc3StopJob';
import { Rc3FinalApprovalPanel } from '../components/Rc3FinalApprovalPanel';
import { useRc3FinalApproval } from '../hooks/useRc3FinalApproval';
import { approveFinalCut, withdrawFinalApproval } from '../utils/finalApprovalApi';
import { finalApprovalMadeFrom, shotNumber } from '../utils/finalApprovalMadeFrom';
import type { SourceState } from '../utils/sourceVersion';
import type { Rc3RunTag } from '../utils/runLabel';
import { useRc3CutOrchestrator } from '../hooks/useRc3CutOrchestrator';
import { useRc3MusicOrchestrator } from '../hooks/useRc3MusicOrchestrator';
import { useRc3SpeakerVoices, type Rc3SpeakerVoices } from '../hooks/useRc3SpeakerVoices';
import { useRc3Upstream } from '../hooks/useRc3Upstream';
import { useRc3Config } from '@/lib/rc3/useRc3Config';
import {
  isRc3CutDeliverable,
  isStateUnavailableCut,
  STATE_UNAVAILABLE,
  rc3CutMusic,
  rc3MusicLengthSec,
  rc3MutedShotIds,
  rc3TimelineClips,
  rc3TimelineSeconds,
  rc3TimelineShots,
  type Rc3CutNote,
} from '../utils/finalCut';
import {
  isUntouchedTimeline,
  rc3CutSubmitClips,
  restoreTimeline,
  sameTimelineEdit,
  shotIdOf,
  timelineEditFrom,
  withoutRemoved,
} from '../utils/timelineEdit';
import { useRc3VoiceProfiles } from '../hooks/useRc3VoiceProfiles';
import { actionFailureText, jobFailureText, saidNotNow } from '@/lib/credits/refusal';
import type { TranslationKey } from '@/lib/i18n';
import { formatRc3RunTag } from '../utils/runLabel';
import { Rc3UpstreamPicker } from './Rc3UpstreamPicker';
import { directionUnavailableNotice } from './directionUnavailable';
import { useRc3Step } from './useRc3Step';
import { LedgerPanel } from '../components/LedgerPanel';

const CUT_NOTE_KEYS: Record<Rc3CutNote, TranslationKey> = {
  stale: 'rc3_cut_note_stale',
  older_draw: 'rc3_cut_note_older_draw',
  // Owner decision R3: the draw's line was spoken with an older voice than the Voice Bible has now.
  old_voice: 'rc3_cut_note_old_voice',
};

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

/** How long the timeline waits after the last edit before it is saved on the plan. */
export const TIMELINE_SAVE_DELAY_MS = 800;

type TimelineSaveState = 'idle' | 'saving' | 'saved' | 'error';

// The step bar reads whether a cut is final too, so the rule lives with the cut helpers (utils/finalCut).
export { isRc3CutDeliverable };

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
      <div className="basis-full space-y-1.5 rounded-2xl border border-line bg-white/[0.02] px-4 py-3" data-testid={`cut-verdict-${cut.id}`} data-verdict={STATE_UNAVAILABLE}>
        <div className="font-semibold text-status-draft">{t('rc3_cut_verdict_state_unavailable')}</div>
        <div className="text-xs text-ink-muted">{t('rc3_cut_verdict_state_unavailable_why')}</div>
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
  const tone = m.verdict === 'pass' || accepted ? 'text-status-completed' : 'text-status-draft';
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
    if (!result.success) setError(actionFailureText(result.error));
  };
  return (
    <div className="basis-full space-y-1.5 rounded-2xl border border-line bg-white/[0.02] px-4 py-3" data-testid={`cut-verdict-${cut.id}`} data-verdict={m.verdict}>
      <div className={`font-semibold ${tone}`}>{label}</div>
      {why.length > 0 && <div className="text-xs text-ink-muted">{why.join(' · ')}</div>}
      {accepted && (
        <div className="text-xs text-ink-muted">
          {interpolate(t('rc3_cut_verdict_accepted_reason'), { reason: m.override?.reason ?? '' })}
        </div>
      )}
      {m.verdict === 'blocked' && !accepted && onAccept && (
        <div className="flex flex-wrap items-center gap-2">
          <Input
            wrapperClassName="min-w-0 flex-1 basis-[16rem]"
            className="h-9 rounded-lg px-3 text-small"
            placeholder={t('rc3_cut_accept_reason_placeholder')}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            data-testid={`cut-accept-reason-${cut.id}`}
          />
          <Button
            variant="outline"
            size="sm"
            disabled={busy || reason.trim().length < 10}
            onClick={accept}
            data-testid={`cut-accept-${cut.id}`}
          >
            {t('rc3_cut_accept')}
          </Button>
          {error && <span className="text-xs text-status-failed">{error}</span>}
        </div>
      )}
    </div>
  );
}

/** #1105 R11: the approve control of one export row, with the confirm that names the codes the page can foresee. */
function ApproveAsFinal({
  cut,
  foreseen,
  onApprove,
  testIdPrefix = 'cut-approve',
}: {
  cut: Rc3Cut;
  foreseen: { leftOut: number; stale: number };
  onApprove: (jobId: string, reason: string) => Promise<{ success: boolean; error?: string }>;
  /** The same form also stands beside the project's earlier video. */
  testIdPrefix?: string;
}) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const codeLines: string[] = [];
  if (foreseen.leftOut > 0) codeLines.push(interpolate(t('rc3_final_code_shots_left_out'), { n: foreseen.leftOut }));
  if (foreseen.stale > 0) codeLines.push(interpolate(t('rc3_final_code_clips_stale'), { n: foreseen.stale }));
  const accepted = Boolean(cut.manifest?.override?.reason);
  // The server asks for a reason when a code is present; an accepted cut brings the one given at accept.
  const needsReason = codeLines.length > 0 && !accepted;
  const confirm = async () => {
    setBusy(true);
    setError(null);
    const result = await onApprove(cut.id, reason.trim());
    setBusy(false);
    if (result.success) setOpen(false);
    else setError(actionFailureText(result.error));
  };
  if (!open) {
    return (
      <Button variant="outline" size="sm" onClick={() => setOpen(true)} data-testid={`${testIdPrefix}-${cut.id}`}>
        {t('rc3_final_approve')}
      </Button>
    );
  }
  return (
    <div className="basis-full space-y-1.5 rounded-2xl border border-line bg-white/[0.02] px-4 py-3" data-testid={`${testIdPrefix}-confirm-${cut.id}`}>
      {codeLines.length > 0 && <div className="text-xs text-status-draft">{codeLines.join(' · ')}</div>}
      {codeLines.length > 0 && accepted && <div className="text-xs text-ink-muted">{t('rc3_final_reason_from_accept')}</div>}
      <div className="flex flex-wrap items-center gap-2">
        {needsReason && (
          <Input
            wrapperClassName="min-w-0 flex-1 basis-[16rem]"
            className="h-9 rounded-lg px-3 text-small"
            placeholder={t('rc3_final_reason_placeholder')}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            data-testid={`${testIdPrefix}-reason-${cut.id}`}
          />
        )}
        <Button
          size="sm"
          disabled={busy || (needsReason && reason.trim().length < 10)}
          onClick={() => void confirm()}
          data-testid={`${testIdPrefix}-confirm-button-${cut.id}`}
        >
          {t('rc3_final_approve')}
        </Button>
        <Button variant="outline" size="sm" disabled={busy} onClick={() => setOpen(false)}>
          {t('cancel')}
        </Button>
        {error && <span className="text-xs text-status-failed">{error}</span>}
      </div>
    </div>
  );
}

function CutRow({
  cut,
  onAccept,
  approved = false,
  foreseen,
  onApprove,
  onFirstViewer,
}: {
  cut: Rc3Cut;
  onAccept?: (jobId: string, reason: string) => Promise<{ success: boolean; error?: string }>;
  /** This is the cut the picked part's final approval holds. */
  approved?: boolean;
  foreseen?: { leftOut: number; stale: number };
  onApprove?: (jobId: string, reason: string) => Promise<{ success: boolean; error?: string }>;
  /** Part 4: present while a finished cut can be shown to a first viewer. */
  onFirstViewer?: (jobId: string, durationSec: number | null) => Promise<{ success: boolean; error?: string; code?: string }>;
}) {
  const { t } = useLanguage();
  const when = cut.createdAt ? new Date(cut.createdAt.seconds * 1000).toLocaleString() : '';
  const deliverable = cut.status === 'completed' && isRc3CutDeliverable(cut);
  const fact = 'rounded-full border border-line bg-white/[0.03] px-2.5 py-1';
  const weakSeams = (cut.seams ?? []).filter((s) => s.weak);
  return (
    <div
      className="flex flex-wrap items-center gap-2.5 rounded-2xl border border-line bg-surface-raised/40 px-4 py-3.5 text-sm"
      data-testid={`cut-${cut.id}`}
    >
      <span
        aria-hidden
        className={cn(
          'flex size-9 shrink-0 items-center justify-center rounded-xl',
          deliverable ? 'bg-status-completed/15 text-status-completed' : cut.status === 'failed' ? 'bg-status-failed/15 text-status-failed' : 'bg-white/[0.05] text-ink-muted'
        )}
      >
        {cut.status === 'pending' || cut.status === 'running' ? <Loader2 className="size-4 animate-spin" /> : <Film className="size-4" />}
      </span>
      <span className="text-ink">{when}</span>
      {cut.durationSec !== null && (
        <span className="text-ink-muted">{interpolate(t('rc3_cut_length'), { sec: cut.durationSec.toFixed(1) })}</span>
      )}
      {cut.leftOut.length > 0 && (
        <span className="text-status-draft">{interpolate(t('rc3_cut_left_out_count'), { n: cut.leftOut.length })}</span>
      )}
      {cut.status === 'failed' && (
        <span className="text-status-failed">
          {t('rc3_cut_status_failed')}
          {cut.error?.message ? `: ${jobFailureText(cut.error.message)}` : ''}
        </span>
      )}
      {cut.status === 'cancelled' && <span className="text-ink-subtle">{t('rc3_cut_status_cancelled')}</span>}
      {cut.status === 'completed' && cut.videoKey && (
        <Button variant={deliverable ? 'default' : 'outline'} size="sm" className="ml-auto gap-1.5" onClick={() => downloadCut(cut)}>
          <Download size={14} />
          {isRc3CutDeliverable(cut) ? t('rc3_cut_download') : t('rc3_cut_download_not_final')}
        </Button>
      )}
      {approved && (
        <span
          className="inline-flex items-center gap-1.5 rounded-full border border-status-completed/30 bg-status-completed/10 px-2.5 py-1 text-xs font-semibold text-status-completed"
          data-testid={`cut-approved-${cut.id}`}
        >
          <CheckCircle className="size-3.5" aria-hidden />
          {t('rc3_final_approved')}
        </span>
      )}
      {!approved && deliverable && onApprove && foreseen && cut.status === 'completed' && cut.videoKey && (
        <ApproveAsFinal cut={cut} foreseen={foreseen} onApprove={onApprove} />
      )}
      {/* What the export found in the sound */}
      {cut.status === 'completed' && (cut.soundBed || weakSeams.length > 0 || cut.jlCuts || cut.vocalLayer || cut.dialogueCheck || cut.loudness || cut.audioQa) && (
        <div className="flex basis-full flex-wrap items-center gap-1.5 text-xs">
          {cut.soundBed && (
            <span className={cn(fact, cut.soundBed.mixed ? 'text-ink-muted' : 'text-status-draft')} data-testid={`cut-sound-${cut.id}`}>
              {cut.soundBed.mixed
                ? interpolate(t('rc3_cut_sound_mixed'), {
                    beds: cut.soundBed.beds ?? 0,
                    music: cut.soundBed.music ?? 0,
                    foley: cut.soundBed.foley ?? 0,
                  })
                : interpolate(t('rc3_cut_sound_unmixed'), { error: cut.soundBed.error ?? '' })}
            </span>
          )}
          {cut.jlCuts && cut.jlCuts.overlaps.length > 0 && (
            <span
              className={cn(fact, cut.jlCuts.mixed ? 'text-ink-muted' : 'text-status-draft')}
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
          {weakSeams.length > 0 && (
            <span className={cn(fact, 'text-status-draft')} data-testid={`cut-seams-${cut.id}`}>
              {interpolate(t('rc3_cut_seams_weak'), { shots: weakSeams.map((s) => `${s.after} → ${s.before}`).join(', ') })}
            </span>
          )}
          <AudioQaLine qa={cut.audioQa} testId={`cut-audio-qa-${cut.id}`} />
          {cut.vocalLayer && (
            <span
              className={cn(fact, cut.vocalLayer.mixed && !cut.vocalLayer.errors.length ? 'text-ink-muted' : 'text-status-draft')}
              data-testid={`cut-vocal-${cut.id}`}
            >
              {cut.vocalLayer.mixed || !cut.vocalLayer.error
                ? interpolate(t('rc3_cut_vocal'), { laid: cut.vocalLayer.laid.length, cues: cut.vocalLayer.cues })
                : interpolate(t('rc3_cut_vocal_failed'), { error: cut.vocalLayer.error })}
              {cut.vocalLayer.errors.length > 0 && ` ${interpolate(t('rc3_cut_vocal_errors'), { count: cut.vocalLayer.errors.length })}`}
            </span>
          )}
          {cut.dialogueCheck && (
            <span
              className={cn(fact, cut.dialogueCheck.issues.length ? 'text-status-draft' : 'text-ink-muted')}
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
          {cut.loudness && (
            <span className={cn(fact, cut.loudness.error ? 'text-status-draft' : 'text-ink-muted')} data-testid={`cut-loudness-${cut.id}`}>
              {cut.loudness.error
                ? interpolate(t('rc3_cut_loudness_failed'), { error: cut.loudness.error })
                : interpolate(t('rc3_cut_loudness'), {
                    lufs: (cut.loudness.lufs ?? 0).toFixed(1),
                    tp: (cut.loudness.truePeak ?? 0).toFixed(1),
                    target: (cut.loudness.target?.lufs ?? 0).toFixed(0),
                  })}
            </span>
          )}
        </div>
      )}
      <ExportVerdict cut={cut} onAccept={onAccept} />
      {onFirstViewer && cut.status === 'completed' && cut.videoKey && <FirstViewerPanel cut={cut} onAsk={onFirstViewer} />}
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
  /** Owner decision R3: the project's series, where its Voice Bible lives (else the project's own). */
  seriesId?: string | null;
  /** The direction's sheet images as they are now (#1027 S12). */
  assetSources: Record<string, Rc3AssetSource>;
  /** Each speaker's voice now (#1033 R7); null until loaded. */
  speakerVoices: Rc3SpeakerVoices | null;
  /** #1105: what the final-approval panel needs from the step. */
  approver?: { id: string; name: string } | null;
  sourceState?: SourceState | readonly string[] | null;
  runTags?: Record<string, Rc3RunTag>;
  directionSeq?: Record<string, number>;
  /** The project's `finalVideoUrl`, for the legacy line. */
  legacyVideoUrl?: string | null;
  /** Show the chain an approval was made from (sets the step's picks). */
  onOpenChain?: (ids: { runId: string; directionId: string; storyboardId: string; planId: string }) => void;
  /** To the Video step, where a left-out shot gets its clip. */
  onGoVideo?: () => void;
}

/** The cut of one plan: warnings, the timeline, export, and the cuts made so far. */
function FinalCut({
  projectId,
  run,
  direction,
  storyboard,
  frames,
  plan,
  seriesId = null,
  assetSources,
  speakerVoices,
  approver = null,
  sourceState = null,
  runTags = {},
  directionSeq = {},
  legacyVideoUrl = null,
  onOpenChain,
  onGoVideo,
}: FinalCutProps) {
  // Audit P1.5 (DUR-05): with the duration planner, the plan fits the target; speed stays 1x.
  const serverConfig = useRc3Config();
  const speedLocked = Boolean(serverConfig?.durationPlanner);
  const { t } = useLanguage();
  const { toast } = useToast();
  // Handoff open item: captions are on unless the PD turns them off; the choice is kept on the plan (free to save).
  const [captionsChoice, setCaptionsChoice] = useState<boolean | null>(null);
  const [clips, setClips] = useState<Rc3Clip[] | null>(null);
  const [clipsFailed, setClipsFailed] = useState(false);
  // Owner decision R3: the Voice Bible as it is now, read only when a draw carries a Voice Bible record.
  const voiceProfiles = useRc3VoiceProfiles(
    projectId,
    seriesId,
    (clips ?? []).some((clip) => singleClipVoice(clip.lipsyncVoice)?.profile || clip.history.some((h) => h.lipsyncVoice?.profile))
  );
  // The editor's clips, with the seed they were edited from: clips of an older seed are never read with newer draws.
  const [edited, setEdited] = useState<{ seedKey: string; clips: TimelineClip[] } | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    setClips(null);
    setClipsFailed(false);
    return subscribeToRc3Clips(
      projectId,
      run.id,
      direction.id,
      storyboard.id,
      plan.id,
      // Before the answer the cut stays unread: an empty one would say no shot has a clip.
      (read, answered) => {
        if (answered !== false) setClips(read);
      },
      () => setClipsFailed(true)
    );
  }, [projectId, run.id, direction.id, storyboard.id, plan.id]);

  // A cut finishing while this page is open is announced, never downloaded: since #1105 an export is a candidate until
  // it is approved as final, and its row in the export list has the download and the approve buttons.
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
        toast({ title: t('rc3_cut_done_toast') });
      } else if (cut.status === 'failed') {
        toast({
          variant: 'destructive',
          title: t('rc3_cut_status_failed'),
          description: cut.error?.message ? jobFailureText(cut.error.message) : undefined,
        });
      }
    },
    [toast, t]
  );

  const { cuts, running, submitJob, cancelJob, acceptCut, askFirstViewer, pendingCompletedUpdates, clearPendingUpdates } = useRc3CutOrchestrator({
    projectId,
    runId: run.id,
    directionId: direction.id,
    storyboardId: storyboard.id,
    planId: plan.id,
    onCutUpdate: handleCutUpdate,
  });

  const firstViewer = serverConfig?.firstViewer ? askFirstViewer : undefined;

  // #1105: the final approval of each story part, read against what this step holds for the plan it shows.
  const partIndex = run.source?.partIndex ?? 0;
  const digests = Array.isArray(sourceState) ? sourceState : ((sourceState as SourceState | null)?.digests ?? null);
  const partCount = digests?.length ?? 0;
  const live = useMemo(
    () =>
      clips === null
        ? null
        : { run, direction, storyboard, frames, clips, plan, cuts, assetSources, cut: null },
    [clips, run, direction, storyboard, frames, plan, cuts, assetSources]
  );
  const finals = useRc3FinalApproval({ projectId, enabled: true, partCount, sourceState, live });
  const finalOfPart = finals.ofPart(partIndex);
  const finalApproval = finalOfPart.approval;
  const partChips = Array.from({ length: Math.max(partCount, 1) }, (_, i) => ({ n: i + 1, state: finals.ofPart(i).state }));
  const approvedCutId = finalOfPart.state === 'approved' ? (finalApproval?.cut.cutId ?? null) : null;
  const approverName = approver?.name ?? '';
  const approveCut = useCallback(
    (jobId: string, reason: string) => approveFinalCut({ projectId, cutJobId: jobId, approverName, reason: reason || undefined }),
    [projectId, approverName]
  );

  // #1044: always offered since intent/1080-rc3-switches-are-too-many-to-set (no NEXT_PUBLIC_RC3_MUSIC_ENABLED).
  const music = plan.music;
  const musicEnabled = !!music?.enabled;
  const planRef = useRef(plan);
  planRef.current = plan;
  // Tracks this tab asked for: when one lands it is picked (D8). A track that lands for an
  // enabled plan with nothing picked is picked too, so a reload mid-job still ends picked.
  const pickWhenDone = useRef<Set<string>>(new Set());
  // The first track of a film: making it is asking for music, so it is switched on as it lands (audit gap 10). Later
  // ones only replace it, since the switch may have been turned off meanwhile.
  const firstTrack = useRef<string | null>(null);
  const planMusic = useCallback(
    (fields: Parameters<typeof setRc3PlanMusic>[5]) =>
      setRc3PlanMusic(projectId, run.id, direction.id, storyboard.id, plan.id, fields),
    [projectId, run.id, direction.id, storyboard.id, plan.id]
  );

  const handleTrackUpdate = useCallback(
    (track: Rc3MusicTrack) => {
      if (track.status === 'completed') {
        const current = planRef.current.music;
        if (pickWhenDone.current.delete(track.id) || (current?.enabled && !current.trackId)) {
          const first = firstTrack.current === track.id;
          void planMusic(first ? { trackId: track.id, enabled: true } : { trackId: track.id });
        }
      } else if (track.status === 'failed') {
        pickWhenDone.current.delete(track.id);
        toast({ variant: 'destructive', title: t('rc3_music_failed'), description: track.error?.message });
      }
    },
    [planMusic, toast, t]
  );

  const {
    tracks: musicTracks,
    running: musicJobRunning,
    submitJob: submitMusicJob,
    cancelJob: cancelMusicJob,
    pendingCompletedUpdates: pendingTracks,
    clearPendingUpdates: clearPendingTracks,
  } = useRc3MusicOrchestrator({
    projectId,
    runId: run.id,
    directionId: direction.id,
    storyboardId: storyboard.id,
    planId: plan.id,
    onTrackUpdate: handleTrackUpdate,
  });
  const musicRunning = musicJobRunning;
  useEffect(() => {
    if (pendingTracks.length > 0) clearPendingTracks();
  }, [pendingTracks, clearPendingTracks]);

  // Cuts that finished while the page was closed are listed, never replayed as a download (R8).
  useEffect(() => {
    if (pendingCompletedUpdates.length > 0) clearPendingUpdates();
  }, [pendingCompletedUpdates, clearPendingUpdates]);

  const cut = useMemo(
    () =>
      clips === null
        ? null
        : rc3TimelineClips({
            plan,
            clips,
            frames,
            storyboard,
            direction,
            script: run.script,
            voiceProfiles,
            assetSources,
            voices: speakerVoices?.voices,
            picks: speakerVoices?.picks,
            sceneTexts: rc3SceneTextsForRun(run, direction.direction),
            mutedShotIds: music?.mutedShotIds,
          }),
    // The mutes only seed the editor on mount (the key below); a mute edit must not rebuild it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [plan, clips, frames, storyboard, direction, run, voiceProfiles, assetSources, speakerVoices]
  );

  // The editor keeps its own copy of the clips; a new draw or a changed pick reseeds it (new key
  // remounts it, and it reports its clips again on mount).
  const seedKey = cut ? cut.timelineClips.map((c) => `${c.id}:${cut.videoKeyByShot[c.id]}`).join('|') : '';
  const cutRef = useRef(cut);
  cutRef.current = cut;
  // The PD's timeline as last edited here (saved or not), and as last saved on the plan.
  const latestEditRef = useRef<Rc3TimelineEdit | null>(null);
  const savedEditRef = useRef<Rc3TimelineEdit | null>(plan.timelineEdit ?? null);
  // Withdrawing clears the project's video; the project this page read at load still names it.
  const [clearedVideoUrl, setClearedVideoUrl] = useState<string | null>(null);
  // Counts the clips put back: each one rebuilds the editor from the timeline with that clip in it.
  const [putBacks, setPutBacks] = useState(0);
  // The editor's seed: the saved timeline over the ready clips. A shot whose draw changed loses its edits (`reset`);
  // every other shot keeps them. Computed once per seed (a plan snapshot from our own save never reseeds).
  const seed = useMemo(
    () =>
      cut
        ? restoreTimeline(cut.timelineClips, cut.videoKeyByShot, latestEditRef.current ?? planRef.current.timelineEdit, {
            speedLocked,
          })
        : null,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [seedKey, speedLocked, putBacks]
  );
  // A clip taken out stays out after a reload, where Undo no longer reaches it: this puts it back, whole.
  const putBack = (shotIds: string[]) => {
    const edit = latestEditRef.current ?? planRef.current.timelineEdit;
    if (!edit) return;
    latestEditRef.current = withoutRemoved(edit, shotIds);
    setPutBacks((n) => n + 1);
  };
  const handleClipsChange = useCallback(
    (clips: TimelineClip[]) =>
      setEdited((prev) => (prev && prev.seedKey === seedKey && prev.clips === clips ? prev : { seedKey, clips })),
    [seedKey]
  );
  const visibleClips =
    edited && edited.seedKey === seedKey ? edited.clips : (seed?.clips ?? cut?.timelineClips ?? null);

  // Mutes picked in the editor are saved on the plan (merge, no job), so they survive a reload.
  useEffect(() => {
    if (!musicEnabled || !edited || edited.seedKey !== seedKey) return;
    const muted = rc3MutedShotIds(edited.clips);
    const saved = [...(planRef.current.music?.mutedShotIds ?? [])].sort();
    if (muted.join('|') !== saved.join('|')) void planMusic({ mutedShotIds: muted });
  }, [edited, seedKey, musicEnabled, planMusic]);

  // The timeline is saved on the plan a moment after the last edit (whole field, no job), and restored on load.
  const [saveState, setSaveState] = useState<TimelineSaveState>('idle');
  const pendingEditRef = useRef<Rc3TimelineEdit | null>(null);
  const saveTimeline = useCallback(
    async (edit: Rc3TimelineEdit) => {
      pendingEditRef.current = null;
      setSaveState('saving');
      try {
        await saveRc3TimelineEdit(projectId, run.id, direction.id, storyboard.id, plan.id, edit);
        savedEditRef.current = edit;
        // A newer edit waiting for its own save keeps "Saving…".
        if (sameTimelineEdit(latestEditRef.current, edit)) setSaveState('saved');
      } catch (error) {
        console.error('[RC3 final cut] the timeline could not be saved', error);
        if (sameTimelineEdit(latestEditRef.current, edit)) setSaveState('error');
      }
    },
    [projectId, run.id, direction.id, storyboard.id, plan.id]
  );
  useEffect(() => {
    const current = cutRef.current;
    if (!current || !edited || edited.seedKey !== seedKey) return;
    const edit = timelineEditFrom(edited.clips, current.videoKeyByShot, current.timelineClips);
    latestEditRef.current = edit;
    if (sameTimelineEdit(edit, savedEditRef.current)) {
      pendingEditRef.current = null;
      return;
    }
    // Nothing saved and nothing changed: the plan is not written just because the page was opened.
    if (!savedEditRef.current && isUntouchedTimeline(edited.clips, current.timelineClips)) return;
    pendingEditRef.current = edit;
    setSaveState('saving');
    const timer = setTimeout(() => void saveTimeline(edit), TIMELINE_SAVE_DELAY_MS);
    return () => clearTimeout(timer);
  }, [edited, seedKey, saveTimeline]);
  // An edit still waiting when the page closes is saved then (no state left to update).
  useEffect(
    () => () => {
      const edit = pendingEditRef.current;
      if (edit) void saveRc3TimelineEdit(projectId, run.id, direction.id, storyboard.id, plan.id, edit).catch(() => {});
    },
    [projectId, run.id, direction.id, storyboard.id, plan.id]
  );

  if (cut === null || visibleClips === null) {
    return <ReadStateBox state={clipsFailed ? 'error' : 'loading'} loadingKey="rc3_read_loading" />;
  }

  const timelineClips = visibleClips;
  const timelineSec = rc3TimelineSeconds(timelineClips);
  const pickedTrack = musicTracks.find((track) => track.id === music?.trackId) ?? null;

  const startTrack = async () => {
    const response = await submitMusicJob({
      lengthSec: rc3MusicLengthSec(timelineSec),
      ...(serverConfig?.storyMusic ? { shots: rc3TimelineShots(timelineClips) } : {}),
    });
    if (response.success && response.jobId) {
      pickWhenDone.current.add(response.jobId);
      if (!musicTracks.some((track) => track.status === 'completed')) firstTrack.current = response.jobId;
    } else if (!saidNotNow(response.error)) {
      toast({ variant: 'destructive', title: t('rc3_music_submit_failed'), description: actionFailureText(response.error) });
    }
  };

  // The switch only turns music on or off: it never starts a paid job. With no finished track it cannot be turned
  // on; the panel's "Make a music track" button asks for one (final-cut fix 2026-12-18).
  const handleMusicToggle = (on: boolean) => {
    const hasFinished = musicTracks.some((track) => track.status === 'completed');
    if (on && !hasFinished) return;
    void planMusic({ enabled: on });
  };

  const captionsOn = captionsChoice ?? plan.captionsEnabled !== false;
  const handleCaptionsToggle = (on: boolean) => {
    setCaptionsChoice(on);
    saveRc3Captions(projectId, run.id, direction.id, storyboard.id, plan.id, on).catch((err) => {
      console.warn('[final cut] caption choice not saved', err);
      setCaptionsChoice(null);
      toast({ title: t('rc3_cut_captions_save_failed'), variant: 'destructive' });
    });
  };

  const handleExport = async (options: ExportOptions) => {
    setSubmitting(true);
    const response = await submitJob({
      // Every entry the timeline shows: split halves and copies too, each with its own trim (one shot may repeat).
      clips: rc3CutSubmitClips(timelineClips, cut.videoKeyByShot, { speedLocked }),
      captionsEnabled: captionsOn,
      exportOptions: options,
      music: rc3CutMusic({
        enabled: musicEnabled,
        trackId: music?.trackId ?? null,
        tracks: musicTracks,
        clips: timelineClips,
      }),
      free: serverConfig?.exportFree,
    });
    setSubmitting(false);
    if (response.success) {
      setDialogOpen(false);
    } else if (!saidNotNow(response.error)) {
      toast({ variant: 'destructive', title: t('rc3_cut_submit_failed'), description: actionFailureText(response.error) });
    }
  };

  const noteLines = cut.timelineClips.flatMap((clip) =>
    (cut.notes[clip.id] ?? []).map((note) => ({
      key: `${clip.id}:${note}`,
      text: interpolate(t(CUT_NOTE_KEYS[note]), {
        n: clip.label.replace('#', ''),
        name: cut.oldVoices[clip.id]?.name ?? '',
      }),
    }))
  );
  // Shots whose saved edits were dropped because their clip now uses another draw.
  const resetLabels = (seed?.reset ?? []).map(
    (shotId) => cut.timelineClips.find((c) => c.id === shotId)?.label ?? shotId
  );
  const onTimeline = new Set(timelineClips.map((c) => shotIdOf(c.id)));
  const takenOut = cut.timelineClips.filter((c) => !onTimeline.has(c.id));
  const latest = cuts[0] ?? null;
  const earlier = cuts.slice(1);
  const runningCut = cuts.find((c) => c.status === 'pending' || c.status === 'running') ?? null;
  const canExport = timelineClips.length > 0 && !running && !submitting && !musicRunning;

  // What the export will hold: the timeline as edited, not the plan's own order.
  const clipsCount = timelineClips.length;
  const totalSec = timelineClips.reduce(
    (sum, c) => sum + Math.max(0, c.trimOut - c.trimIn) / (speedLocked ? 1 : (c.playbackRate ?? 1)),
    0
  );
  const latestFinal = latest && latest.status === 'completed' && isRc3CutDeliverable(latest);
  const staleCount = noteLines.filter((l) => l.key.endsWith(':stale')).length;
  const foreseenFor = (c: Rc3Cut) => ({ leftOut: c.leftOut.length, stale: staleCount });
  const chain = finalOfPart.chain;
  const madeFrom = finalApproval
    ? finalApprovalMadeFrom({
        approval: finalApproval,
        run: chain?.run ?? null,
        direction: chain?.direction ?? null,
        storyboard: chain?.storyboard ?? null,
        frames: chain?.frames ?? [],
        runTags,
        directionSeq,
        partLabel: (n) => interpolate(t('rc3_script_source_part'), { n }),
      })
    : null;
  const legacy =
    legacyVideoUrl && legacyVideoUrl !== clearedVideoUrl && !finals.visible.some((h) => h.current)
      ? {
          videoUrl: legacyVideoUrl,
          // The form of the export's own row: it asks for the reason the server needs, and says why it was refused.
          approve: (() => {
            const match = cuts.find((c) => c.videoUrl === legacyVideoUrl && c.status === 'completed' && isRc3CutDeliverable(c));
            return match ? (
              <ApproveAsFinal cut={match} foreseen={foreseenFor(match)} onApprove={approveCut} testIdPrefix="legacy-approve" />
            ) : undefined;
          })(),
        }
      : null;

  const approvalPanel = (
    <Rc3FinalApprovalPanel
      approval={finalApproval}
      changes={finalOfPart.changes}
      madeFrom={madeFrom}
      shotNumberOf={(id) => shotNumber(chain?.storyboard ?? storyboard, id)}
      parts={partChips}
      legacy={legacy}
      onOpenChain={
        finalApproval && onOpenChain
          ? () =>
              onOpenChain({
                runId: finalApproval.cut.runId,
                directionId: finalApproval.cut.directionId,
                storyboardId: finalApproval.cut.storyboardId,
                planId: finalApproval.cut.planId,
              })
          : undefined
      }
      onWithdraw={async () => {
        const result = await withdrawFinalApproval({ projectId, partIndex });
        if (result.success) setClearedVideoUrl(legacyVideoUrl);
        return result;
      }}
    />
  );

  return (
    <div className="space-y-5">
      {/* An approved video comes first; with none yet, the work does, and the approval waits below the exports. */}
      {(finalApproval || legacy) && approvalPanel}

      {/* The episode at a glance, and the export */}
      <section className="flex flex-wrap items-center gap-3 rounded-3xl border border-line bg-surface-raised/30 px-5 py-4 shadow-card">
        <span className="rounded-full border border-line bg-white/[0.04] px-3 py-1.5 text-xs font-medium tabular-nums text-ink-muted">
          {interpolate(t('rc3_cut_count_clips'), { n: String(clipsCount) })}
        </span>
        {clipsCount > 0 && (
          <span className="rounded-full border border-line bg-white/[0.04] px-3 py-1.5 text-xs font-medium tabular-nums text-ink-muted">
            {interpolate(t('rc3_cut_total_length'), { sec: totalSec.toFixed(1) })}
          </span>
        )}
        {latestFinal ? (
          <span
            className={cn(
              'inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-semibold',
              finalOfPart.state === 'approved'
                ? 'border-status-completed/30 bg-status-completed/10 text-status-completed'
                : 'border-line bg-white/[0.04] text-ink-muted'
            )}
            data-testid="cut-state-badge"
          >
            <CheckCircle className="size-3.5" aria-hidden />
            {t(finalOfPart.state === 'approved' ? 'rc3_final_approved' : 'rc3_final_not_approved')}
          </span>
        ) : (
          canExport && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-brand-strong/30 bg-brand/10 px-3 py-1.5 text-xs font-semibold text-brand-strong">
              <Scissors className="size-3.5" aria-hidden />
              {t('rc3_cut_state_ready')}
            </span>
          )
        )}
        {cut.timelineClips.length > 0 && (
          <div className="flex items-center gap-2 text-xs" data-testid="timeline-save-state" data-state={saveState}>
            {saveState === 'saving' && (
              <span className="inline-flex items-center gap-1.5 text-ink-subtle">
                <Loader2 size={12} className="animate-spin" aria-hidden />
                {t('rc3_cut_timeline_saving')}
              </span>
            )}
            {saveState === 'saved' && (
              <span className="inline-flex items-center gap-1.5 text-ink-subtle">
                <CheckCircle size={12} aria-hidden />
                {t('rc3_cut_timeline_saved')}
              </span>
            )}
            {saveState === 'error' && (
              <span className="inline-flex items-center gap-1.5 text-status-failed">
                {t('rc3_cut_timeline_save_failed')} ·
                <button
                  type="button"
                  className="underline underline-offset-2 hover:text-ink"
                  onClick={() => latestEditRef.current && void saveTimeline(latestEditRef.current)}
                  data-testid="timeline-save-retry"
                >
                  {t('rc3_cut_timeline_save_retry')}
                </button>
              </span>
            )}
          </div>
        )}
        {clipsCount > 0 && (
          <div className="ml-auto flex flex-wrap items-center gap-3">
            <span data-testid="cut-captions" className="inline-flex items-center gap-2">
              <ExpertSwitch className="inline-flex" checked={captionsOn} onChange={handleCaptionsToggle} label={t('rc3_cut_captions_switch')} />
              <span className="text-xs text-ink-subtle">{t(captionsOn ? 'rc3_cut_captions_note' : 'rc3_cut_captions_off_note')}</span>
            </span>
            <Rc3StopJob
              jobId={(runningCut ?? latest)?.id ?? null}
              status={(runningCut ?? latest)?.status ?? null}
              label={t('rc3_cut_cancel')}
              onStop={cancelJob}
              testId="cut-stop"
            />
            <Button data-fix-id="final-export" onClick={() => setDialogOpen(true)} disabled={!canExport} className="h-10 gap-2 px-5">
              {running ? <Loader2 size={16} className="animate-spin" /> : <Download size={16} />}
              {runningCut
                ? interpolate(t('rc3_cut_exporting'), { percent: Math.round(runningCut.progress * 100) })
                : t('rc3_cut_export')}
            </Button>
          </div>
        )}
      </section>

      {(cut.leftOut.length > 0 || noteLines.length > 0) && (
        <div
          className="space-y-1 rounded-2xl border border-status-draft/25 bg-status-draft/[0.08] px-4 py-3 text-sm text-status-draft"
          data-testid="cut-notes"
        >
          {cut.leftOut.length > 0 && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <p className="min-w-0 flex-1">{interpolate(t('rc3_cut_left_out'), { shots: cut.leftOut.map((l) => `#${l.number}`).join(', ') })}</p>
              {onGoVideo && (
                <Button size="sm" variant="outline" onClick={onGoVideo}>
                  {t('rc3_step_make_video_go')}
                  <ArrowRight aria-hidden className="size-3.5" />
                </Button>
              )}
            </div>
          )}
          {noteLines.length > 2 ? (
            <details>
              <summary className="cursor-pointer select-none rounded outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/60">
                {interpolate(t('rc3_cut_notes_count'), { n: noteLines.length })}
              </summary>
              <ul className="grid gap-x-6 gap-y-1 pt-2 text-ink-muted lg:grid-cols-2">
                {noteLines.map((line) => (
                  <li key={line.key}>{line.text}</li>
                ))}
              </ul>
            </details>
          ) : (
            noteLines.map((line) => <p key={line.key}>{line.text}</p>)
          )}
        </div>
      )}

      {cut.timelineClips.length === 0 ? (
        <div className="flex min-h-[14rem] flex-col items-center justify-center gap-3 rounded-3xl border border-dashed border-line-strong bg-white/[0.015] px-6 py-10 text-center">
          <span aria-hidden className="flex size-12 items-center justify-center rounded-2xl bg-brand/15 text-brand-strong [&_svg]:size-5">
            <Clapperboard />
          </span>
          <p className="max-w-sm text-sm text-ink-muted">{t('rc3_cut_no_ready_clips')}</p>
        </div>
      ) : (
        <>
          <ExportDialog
            open={dialogOpen}
            isExporting={submitting}
            onOpenChange={setDialogOpen}
            onConfirm={(options) => void handleExport(options)}
          />
          {takenOut.length > 0 && (
            <div
              className="flex flex-wrap items-center gap-2 rounded-2xl border border-line bg-white/[0.02] px-4 py-2.5 text-xs text-ink-muted"
              data-testid="timeline-taken-out"
            >
              <span>{t('rc3_cut_taken_out')}</span>
              {takenOut.map((c) => (
                <Button key={c.id} variant="outline" className="h-7 px-2.5 text-xs" onClick={() => putBack([c.id])}>
                  {interpolate(t('rc3_cut_put_back'), { shot: c.label })}
                </Button>
              ))}
              {takenOut.length > 1 && (
                <Button variant="outline" className="h-7 px-2.5 text-xs" onClick={() => putBack(takenOut.map((c) => c.id))}>
                  {t('rc3_cut_put_back_all')}
                </Button>
              )}
            </div>
          )}
          {resetLabels.length > 0 && (
            <p
              className="rounded-2xl border border-status-draft/25 bg-status-draft/[0.08] px-4 py-2 text-xs text-status-draft"
              data-testid="timeline-reset-note"
            >
              {interpolate(t('rc3_cut_timeline_reset'), { shots: resetLabels.join(', ') })}
            </p>
          )}
          <section className="overflow-hidden rounded-3xl border border-line bg-black/50 p-4 shadow-card [&_.aspect-video]:mx-auto [&_.aspect-video]:max-w-[min(100%,calc((100vh_-_22rem)*16/9))]">
            <VideoTimelineEditor
              key={`${seedKey}:${putBacks}`}
              initialClips={seed?.clips ?? cut.timelineClips}
              onClipsChange={handleClipsChange}
              speedLocked={speedLocked}
              musicEnabled={musicEnabled}
              musicUrl={musicEnabled && pickedTrack?.status === 'completed' ? pickedTrack.audioUrl : null}
            />
          </section>
          <Rc3MusicPanel
            enabled={musicEnabled}
            tracks={musicTracks}
            pickedTrackId={music?.trackId ?? null}
            running={musicJobRunning}
            timelineSec={timelineSec}
            onToggle={handleMusicToggle}
            onNewTrack={() => void startTrack()}
            onUse={(trackId) => void planMusic({ trackId })}
            onCancel={cancelMusicJob}
          />
        </>
      )}

      {(latest || earlier.length > 0) && (
        <Panel data-fix-id="final-exports" title={t('rc3_cut_exports_title')} icon={History}>
          <div className="space-y-3">
            {latest && (
              <div className="space-y-2">
                <div className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t('rc3_cut_latest')}</div>
                <CutRow cut={latest} onAccept={acceptCut} approved={latest.id === approvedCutId} foreseen={foreseenFor(latest)} onApprove={approveCut} onFirstViewer={firstViewer} />
              </div>
            )}
            {earlier.length > 0 && (
              <details className="space-y-2 rounded-2xl border border-line bg-white/[0.02] p-3" data-testid="earlier-cuts">
                <summary className="cursor-pointer select-none text-xs font-medium text-ink-muted hover:text-ink">
                  {interpolate(t('rc3_cut_earlier'), { n: earlier.length })}
                </summary>
                <div className="space-y-2 pt-3">
                  {earlier.map((c) => (
                    <CutRow key={c.id} cut={c} onAccept={acceptCut} approved={c.id === approvedCutId} foreseen={foreseenFor(c)} onApprove={approveCut} onFirstViewer={firstViewer} />
                  ))}
                </div>
              </details>
            )}
          </div>
        </Panel>
      )}

      {!finalApproval && !legacy && approvalPanel}
    </div>
  );
}

/** RC3 stepper step: cut one video plan's clips into one finished video (#1017 D1, D2, D18). */
export default function Rc3FinalCutStep() {
  const { t } = useLanguage();
  const step = useRc3Step();
  const up = useRc3Upstream(step.projectId, step.enabled, 3, step.rc3Selection, step.sourceState);
  // S3-007 R-M3: the direction picker's options, also used to name the direction shown instead of one left out. Labelled
  // by the Direction step's numbers, as the Storyboard and Video steps label them (owner decision of 2026-11-24), so
  // the notice and the picker never give one number to two directions.
  const directionOptions = up.directions.map((d, i) => ({ id: d.id, label: `#${up.directionSeq?.[d.id] ?? i + 1}` }));
  const [plans, setPlans] = useState<Rc3VideoPlan[]>([]);
  const [plansState, setPlansState] = useState<ReadState>('loading');
  const speakerVoices = useRc3SpeakerVoices(step.enabled ? step.projectId : null, up.run);

  const runId = up.run?.id ?? null;
  const directionId = up.direction?.id ?? null;
  const storyboardId = up.storyboard?.id ?? null;
  useEffect(() => {
    setPlans([]);
    setPlansState('loading');
    if (!step.enabled || !step.projectId || !runId || !directionId || !storyboardId) return;
    return subscribeToRc3VideoPlans(
      step.projectId,
      runId,
      directionId,
      storyboardId,
      (read, answered) => {
        setPlans(read);
        if (answered !== false) setPlansState('ready');
      },
      () => setPlansState('error')
    );
  }, [step.enabled, step.projectId, runId, directionId, storyboardId]);

  if (!step.enabled) {
    return <div className="p-6 text-sm text-ink-muted">{t('rc3_script_disabled')}</div>;
  }

  // The plan picked in rc3-video, else the newest (plans arrive newest first).
  const plan = plans.find((p) => p.id === step.rc3Selection.planId) ?? plans[0] ?? null;

  return (
    <div className="mx-auto w-full max-w-[88rem] space-y-5">
      <WorkspaceToolbar>
      <WorkspaceTitle icon={Scissors} title={t('rc3_cut_step_title')} />
      <Rc3UpstreamPicker
        labelKey="rc3_step_pick_run"
        missingKey="rc3_step_approve_script_first"
        options={up.runs.map((r) => ({
          id: r.id,
          label: formatRc3RunTag(up.runTags[r.id], (n) => interpolate(t('rc3_script_source_part'), { n })),
        }))}
        state={up.runsState}
        selectedId={up.run?.id ?? null}
        onChange={(id) => step.setRc3Selection({ runId: id, directionId: null, storyboardId: null })}
        approveStageId={step.stageIdOf('rc3-script')}
        onGoApprove={step.goToStage}
      />
      {up.run && (
        <Rc3UpstreamPicker
          labelKey="rc3_step_pick_direction"
          missingKey="rc3_step_approve_direction_first"
          options={directionOptions}
          notice={directionUnavailableNotice(up, directionOptions, t)}
          state={up.directionsState}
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
          state={up.storyboardsState}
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
          state={plansState}
          selectedId={plan?.id ?? null}
          onChange={(id) => step.setRc3Selection({ planId: id })}
          approveStageId={step.stageIdOf('rc3-video')}
          onGoApprove={step.goToStage}
        />
      )}
      </WorkspaceToolbar>
      {up.run && up.direction && up.storyboard && plan && step.projectId && (
        <FinalCut
          key={plan.id}
          projectId={step.projectId}
          run={up.run}
          direction={up.direction}
          storyboard={up.storyboard}
          frames={up.frames}
          plan={plan}
          seriesId={step.seriesId ?? null}
          assetSources={up.assetSources}
          speakerVoices={speakerVoices}
          approver={step.approver}
          sourceState={step.sourceState}
          runTags={up.runTags}
          directionSeq={up.directionSeq}
          legacyVideoUrl={step.finalVideoUrl ?? null}
          onOpenChain={(ids) => step.setRc3Selection(ids)}
          onGoVideo={() => {
            const videoStage = step.stageIdOf('rc3-video');
            if (videoStage !== undefined) step.goToStage(videoStage);
          }}
        />
      )}
      {step.projectId && (
        // Batch 14: lasting facts proposed when a cut completes, for the PD to decide.
        <LedgerPanel projectId={step.projectId} approver={step.approver} />
      )}
    </div>
  );
}
