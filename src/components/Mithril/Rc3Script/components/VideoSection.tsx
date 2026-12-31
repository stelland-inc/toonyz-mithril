"use client";

import { singleClipVoice } from "../../services/firestore/types";
import { useCallback, useEffect, useRef, useState } from "react";
import { Rc3Progress } from "./Rc3Progress";
import { variantWord } from "./variantWord";
import { useRc3Config } from "@/lib/rc3/useRc3Config";
import { FactSyncPanel } from "./FactSyncPanel";
import { entityLabels, spellId, type StoryEntity } from "../utils/entityLabels";
import { DurationPlanPanel } from "./DurationPlanPanel";
import { VoiceGatePanel } from "./VoiceGatePanel";
import { AlertCircle, CheckCircle, Clock, Cpu, ExternalLink, Film, ImageIcon, Loader2, PencilLine, Play, RefreshCw, ShieldCheck, Square, X, XCircle } from "lucide-react";
import { Input, cn } from "@/ui";
import { Disclosure, FollowColumn, Panel, ReviewPanel, StatusDot, StatusPill, ToolbarRow, type StatusTone } from "@/features/studio/Workspace";
import { requestFix } from "@/lib/nav/fixTarget";
import { showBelow, useFixReveal } from "@/lib/nav/useFixReveal";
import { shotLabel, shotShortLabel } from "../utils/shotLabels";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { isRc3RevoiceEnabled } from "@/lib/rc3/rc3Audio";
import { AudioQaLine } from "./AudioQaLine";
import { DialogueRecordPanel } from "./DialogueRecordPanel";
import { STEP3_CHANGED } from "@/lib/credits/refusal";
import type { TranslationKey } from "@/lib/i18n";
import {
  isRc3ChainCurrent,
  isRc3ClipCurrent,
  isRc3ClipPromptCurrent,
  isRc3FrameApproved,
  rc3PicturesNotReady,
  isRc3StoryboardApproved,
  isRc3VideoPlanCurrent,
  rc3ShotInputChanged,
  type Rc3ShotInputCause,
  markRc3ClipDraw,
  markRc3ClipVoiceChecked,
  rc3ChosenDraw,
  rc3CurrentPrompt,
  saveRc3DialogueDelivery,
  saveRc3LineDirection,
  subscribeToRc3Clips,
  subscribeToRc3VideoPlans,
  saveRc3PlanBudget,
} from "../../services/firestore/rc3Runs";
import type { ReadState } from "../../services/firestore/liveList";
import { ReadStateBox } from "./ReadStateBox";
import type {
  Rc3AssetSource,
  Rc3Clip,
  Rc3ClipChecks,
  Rc3ClipStatus,
  Rc3Direction,
  Rc3Frame,
  Rc3NotReadyShot,
  Rc3Issue,
  Rc3Run,
  Rc3Storyboard,
  Rc3VideoPlan,
  Rc3VideoPlanStatus,
} from "../../services/firestore/types";
import { useRc3ClipOrchestrator, type Rc3ClipJobUpdate } from "../hooks/useRc3ClipOrchestrator";
import {
  useRc3VideoRequestOrchestrator,
  type Rc3VideoRequestJobUpdate,
} from "../hooks/useRc3VideoRequestOrchestrator";
import { usePromptReadingTranslation, type PromptReadingTranslation } from "../../hooks/usePromptReadingTranslation";
import { useRc3PromptEdit } from "../hooks/useRc3PromptEdit";
import { useRc3LiveAssetSources } from "../hooks/useRc3LiveAssetSources";
import type { Rc3SpeakerVoices } from "../hooks/useRc3SpeakerVoices";
import { DeliveryTagEditor, LipsyncBadgeView } from "../../shared/LipsyncControls";
import { Rc3LanguageFlag, Rc3ReadingText, Rc3ShowOriginalToggle } from "./Rc3Reading";
import { rc3SceneTextsForRun, type Rc3SceneTexts } from "@/lib/rc3/sceneText";
import { rc3ClipVoicesCurrent } from "@/lib/rc3/voices";
import { rc3CallUrl } from "../utils/brief";
import { beatTextById, dialogueBeatIds, sheetImageUrl } from "../utils/direction";
import { DialogueFitPanel } from "./DialogueFitPanel";
import {
  CLIP_WAITS_FOR_PICTURE,
  AUDIO_COPYRIGHT_REFUSED,
  isRc3PlanPromptEditable,
  CLIP_NOT_AS_APPROVED,
  LINE_DOES_NOT_FIT,
  rc3ClipWaitsFor,
  lipsyncBadge,
  promptDiffersFromModel,
  rc3ClipErrorText,
  rc3ClipRequestId,
  VOICE_PREPARE_FAILED,
} from "../utils/video";
import { ApprovedClipHeld, ClipTextWarning, ClipWaitsForPicture } from "./ApprovedClipNotes";
import { rc3VoiceChange, type Rc3VoiceChange } from "../utils/voiceVersion";
import { formatUsd, makeAgainEstimate, planClipsEstimate, revoiceEstimate, sumEstimates } from "../utils/clipCost";
import { pageDateTime } from "../utils/pageDate";
import { PlanCostLimit } from "./PlanCostLimit";
import { useRc3VoiceProfiles } from "../hooks/useRc3VoiceProfiles";
import type { Rc3VoiceProfile } from "../../services/firestore/rc3VoiceBible";
import {
  ClipPromptEditor,
  ClipPromptOriginal,
  PromptEditErrors,
  PromptEditLog,
  type Rc3PromptEditApi,
} from "./ClipPromptEditor";
import { ReviewContinue } from "./ReviewContinue";
import { FramesNeedLook } from "./FramesNeedLook";
import { VisualQaLine } from "./VisualQaLine";
import { ClipJoinLine } from "./ClipJoinLine";
import { RoomWarningsLine } from "./RoomWarningsLine";
import { IssueList, TechnicalDetails } from "./DirectionReviewRail";
import { actionFailureText, jobFailureText, saidNotNow } from "@/lib/credits/refusal";

const STATUS_KEYS: Record<Rc3VideoPlanStatus, TranslationKey> = {
  running: "rc3_video_status_running",
  blocked: "rc3_video_status_blocked",
  review: "rc3_video_status_review",
  failed: "rc3_video_status_failed",
  ready: "rc3_video_status_ready",
};

const STATUS_TONES: Record<Rc3VideoPlanStatus, StatusTone> = {
  running: "running",
  blocked: "blocked",
  review: "blocked",
  failed: "failed",
  ready: "ready",
};

/** Batch 2 (warn-only): what the free ffmpeg checks found on the shipped clip. */
function ClipChecksLine({
  checks,
  shotId,
  t,
}: {
  checks: Rc3ClipChecks;
  shotId: string;
  t: (key: TranslationKey) => string;
}) {
  const similarity = checks.openingSimilarity == null ? "-" : checks.openingSimilarity.toFixed(2);
  const lines: string[] = [];
  if (checks.flags.includes("IN_CLIP_CUT")) {
    lines.push(interpolate(t("rc3_video_check_cut"), { times: checks.cuts.join(", ") }));
  }
  if (checks.flags.includes("FADE_TO_BLACK")) {
    const times = checks.blackSegments.map(([start, end]) => `${start}–${end}`).join(", ");
    lines.push(interpolate(t("rc3_video_check_fade"), { times }));
  }
  if (checks.flags.includes("OPENING_NOT_FRAME")) {
    lines.push(interpolate(t("rc3_video_check_opening"), { value: similarity }));
  }
  if (checks.flags.includes("LIGHT_JUMP") && checks.lightJumps?.length) {
    const times = checks.lightJumps.map(([start, end]) => `${start}–${end}`).join(", ");
    lines.push(interpolate(t("rc4_video_check_light"), { times }));
  }
  if (lines.length === 0) {
    return (
      <p className="text-xs text-ink-muted" data-testid={`clip-checks-${shotId}`}>
        {interpolate(t("rc3_video_check_ok"), { value: similarity })}
      </p>
    );
  }
  return (
    <ul
      className="list-disc rounded border py-1 pl-6 pr-3 text-xs border-status-draft/30 bg-status-draft/10 text-status-draft"
      data-testid={`clip-checks-${shotId}`}
    >
      {lines.map((line) => (
        <li key={line}>{line}</li>
      ))}
    </ul>
  );
}

// Batch 2: why a clip was sent in the reference mode instead of first-frame mode.

/** Audio V4: the clip's timing source, as the PD reads it. */
const TIMING_SOURCE_KEYS: Record<string, TranslationKey> = {
  alignment: "rc3_video_timing_alignment",
  stt: "rc3_video_timing_stt",
  "placed-alignment": "rc3_video_timing_placed_alignment",
  "placed-stt": "rc3_video_timing_placed_stt",
};

const MODE_REASON_KEYS: Record<string, TranslationKey> = {
  no_frame: "rc3_video_mode_reason_no_frame",
  reference_audio: "rc3_video_mode_reason_reference_audio",
  character_not_in_frame: "rc3_video_mode_reason_character_not_in_frame",
};

const CLIP_STATUS_KEYS: Record<Rc3ClipStatus, TranslationKey> = {
  queued: "rc3_video_clip_queued",
  submitting: "rc3_video_clip_submitting",
  queued_for_provider: "rc3_video_clip_queued_for_provider",
  generating: "rc3_video_clip_generating",
  done: "rc3_video_clip_done",
  failed: "rc3_video_clip_failed",
};

const IN_FLIGHT: Rc3ClipStatus[] = ["submitting", "queued_for_provider", "generating"];

/**
 * Its job is running or waiting for its turn. A chain's later clips are queued with no job of their own; a queued clip
 * that has one was started, so the page shows it as being made, offers Stop, and not a second start (the server refuses
 * that anyway).
 */
const clipInFlight = (clip: Rc3Clip | undefined): boolean =>
  Boolean(clip && (IN_FLIGHT.includes(clip.status) || (clip.status === "queued" && clip.jobId)));

type ClipState = "done" | "review" | "failed" | "busy" | "waiting";

// #1069: whole cuts only; a cut to check still counts as made, a failed one does not.
export function overallClipProgress(counts: Record<ClipState, number>, total: number) {
  const done = counts.done + counts.review;
  return { done, total, percent: total ? Math.floor((done * 100) / total) : 0 };
}

/** Recorded cost of the plan's clips, redo history included (same sum the backend caps on). */
function spentUsd(clips: Rc3Clip[]): number {
  return clips.reduce(
    (sum, clip) => sum + (clip.costUsd ?? 0) + clip.history.reduce((h, entry) => h + (entry.costUsd ?? 0), 0),
    0
  );
}


function formatDrawnAt(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : pageDateTime(date);
}

/**
 * The draws of one shot (#1017 D5): the current one and the earlier ones that kept a file,
 * newest first. The PD picks which one the final cut uses; the pick is the only thing written.
 */
function DrawList({ clip, onPick }: { clip: Rc3Clip; onPick: (videoKey: string | null) => Promise<void> }) {
  const { t } = useLanguage();
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const earlier = [...clip.history].reverse().filter((entry) => entry.videoKey);
  if (earlier.length === 0) return null;
  const used = rc3ChosenDraw(clip)?.videoKey ?? null;

  const pick = async (videoKey: string | null) => {
    setSaving(true);
    setFailed(false);
    try {
      await onPick(videoKey);
    } catch {
      setFailed(true);
    } finally {
      setSaving(false);
    }
  };

  const row = (key: string, label: string, entry: { videoKey: string | null; videoUrl: string | null; costUsd: number | null; drawnAt: string | null }, pickKey: string | null) => (
    <li key={key} className="space-y-2 rounded-2xl border border-line bg-black/30 p-2.5" data-testid={`draw-${key}`}>
      <div className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
        {label && <span className="font-bold">{label}</span>}
        <span>{formatDrawnAt(entry.drawnAt)}</span>
        {entry.costUsd != null && <span className="font-mono">${entry.costUsd.toFixed(2)}</span>}
        {entry.videoKey === used ? (
          <span
            className="rounded-full px-2 py-0.5 font-semibold bg-status-completed/15 text-status-completed"
            data-testid={`draw-used-${key}`}
          >
            {t("rc3_video_draw_used")}
          </span>
        ) : (
          <Button
            variant="outline"
            size="sm"
            className="ml-auto"
            onClick={() => pick(pickKey)}
            disabled={saving}
            data-testid={`draw-use-${key}`}
          >
            {t("rc3_video_draw_use")}
          </Button>
        )}
      </div>
      {entry.videoUrl && <video src={entry.videoUrl} controls preload="none" className="aspect-video w-full rounded-xl bg-black" />}
    </li>
  );

  return (
    <details className="space-y-3 rounded-2xl border border-line bg-white/[0.02] p-3" data-testid={`draws-${clip.shotId}`}>
      <summary className="cursor-pointer select-none text-xs font-medium text-ink-muted hover:text-ink">
        {interpolate(t("rc3_video_history"), { n: String(earlier.length) })}
      </summary>
      <ul className="mt-3 grid gap-2 sm:grid-cols-2">
        {clip.videoKey && row("current", t("rc3_video_draw_current"), clip, null)}
        {earlier.map((entry) =>
          row(entry.videoKey as string, "", entry, entry.videoKey)
        )}
      </ul>
      {failed && <p className="text-xs text-status-failed">{t("rc3_video_draw_save_failed")}</p>}
    </details>
  );
}

interface ShotRowProps {
  shotId: string;
  jobId: string;
  /** The shot speaks a dialogue beat, so a delivery tag applies (#1009). */
  hasDialogue: boolean;
  /** The PD's saved tag for this job, or "". */
  deliveryTag: string;
  onSaveDelivery: (jobId: string, tag: string) => Promise<void>;
  lengthSec: number;
  referenceIds: string[];
  clip: Rc3Clip | undefined;
  /** The clip opened on the last frame of the clip before it, which was made again since. */
  beforeChanged?: boolean;
  /** The last picture now on the clip this one's join was compared with. */
  joinBeforeKey?: string | null;
  frame: Rc3Frame | undefined;
  storyboard: Rc3Storyboard;
  direction: Rc3Direction;
  plan: Rc3VideoPlan;
  beatTexts: Record<string, string>;
  canRedo: boolean;
  /** Stage 6: the shots whose picture this clip waits for; empty while the server's switch is off. */
  waitsFor: string[];
  onGoStoryboard?: () => void;
  onRedo: (shotId: string) => void;
  /** Audio V5: re-voice the finished clip's line (shown only with the re-voice flag). */
  onRevoice?: (shotId: string) => void;
  /** #1017 R3: use this draw in the final cut; null returns the shot to its current draw. */
  onPickDraw: (shotId: string, videoKey: string | null) => Promise<void>;
  /** CC-13 (owner 2026-12-16): the person listened to this render and found its voice right; absent without an approver. */
  onVoiceChecked?: (shotId: string, videoKey: string) => Promise<void>;
  /** #998: the edit API when the PD may edit prompts (D1, D6), else null. */
  edit: Rc3PromptEditApi | null;
  /** #1010 D8: one reading layer per section; `showOriginal` is the section's toggle. */
  reading: PromptReadingTranslation;
  showOriginal: boolean;
  /** Not the open clip: kept mounted, not shown. */
  hidden?: boolean;
  /** The readable name of an entity id (story pack names, variants told apart). */
  nameOf: (id: string) => string;
  /** #1027 S6, S7: why the shot's prompt may be out of date (frame, direction, script); render is blocked. */
  inputCauses: Rc3ShotInputCause[];
  /** #1027 S12: the direction's sheet images as they are now; undefined while the docs load. */
  assetSources: Record<string, Rc3AssetSource> | undefined;
  /** Owner decision R3: the Voice Bible as it is now (empty when none is read). */
  voiceProfiles?: Rc3VoiceProfile[];
  /** #1037 D9: each shot's on-screen texts now; undefined for a run that never had the feature. */
  sceneTexts: Record<string, Rc3SceneTexts> | undefined;
  /** #1033: each speaker's voice now; the voice-changed badge needs it. Null while loading. */
  speakerVoices?: Rc3SpeakerVoices | null;
}

/**
 * CC-13 (owner, 2026-12-15): the label of a clip whose voice comes after its first frame, about the clip's current
 * video only: waiting for its voice, held after a failed re-voice (Re-voice tries again), or needing a listen (it keeps
 * the voice made with the video) until its owner marks the voice checked (owner, 2026-12-16). None once voiced, or for
 * any other clip. The final cut uses the current video unless the person picked another draw; the cut refuses a held,
 * waiting or unchecked draw on its own (`voice_after_pending`).
 */
export function voiceAfterLabel(clip: Rc3Clip | undefined): TranslationKey | null {
  const mark = clip?.voiceAfter;
  if (!mark || !clip?.videoKey || mark.videoKey !== clip.videoKey) return null;
  if (mark.status === "failed") return "rc3_video_voice_held";
  if (mark.status === "unavailable") {
    return clip.voiceChecked?.videoKey === clip.videoKey ? "rc3_video_voice_checked" : "rc3_video_voice_listen";
  }
  // The re-voice could not be started: the person starts it (review L-3).
  if (mark.status === "needed") return mark.queued === false ? "rc3_video_voice_waiting_retry" : "rc3_video_voice_waiting";
  return null;
}

/** Owner decision R1: the clip's error in plain words where the code is known, else the server's message. */
function clipErrorLine(clip: Rc3Clip | undefined, t: (key: TranslationKey) => string): string | null {
  const error = clip?.error;
  if (error && typeof error === "object" && error.code === VOICE_PREPARE_FAILED) return t("rc3_video_error_voice_prepare_failed");
  if (error && typeof error === "object" && error.code === LINE_DOES_NOT_FIT) {
    // E2E 2026-11-18 (L-2): the line, the shot's lip-sync limit and what to do, in plain words.
    const fit = clip?.lipsyncFit;
    if (!fit) return t("rc3_video_error_line_does_not_fit_plain");
    return interpolate(t("rc3_video_error_line_does_not_fit"), {
      line: fit.lineSec.toFixed(1),
      limit: fit.limitSec.toFixed(1),
    });
  }
  return rc3ClipErrorText(clip, t);
}

/**
 * 2026-12-15 (owner): Seedance's copyright filter refused the audio it made. Usually a one-off (the filter checks the
 * output, which differs each render), so: try again, in amber, not red; a hint if it repeats; the request id for support.
 */
function ClipTryAgainNotice({ clip, testId, t }: { clip: Rc3Clip | undefined; testId: string; t: (key: TranslationKey) => string }) {
  const requestId = rc3ClipRequestId(clip);
  return (
    <div className="space-y-1 text-status-draft" data-testid={testId}>
      <p className="text-sm">
        <strong>{t("rc3_video_error_try_again")}</strong> {t("rc3_video_error_audio_copyright")}
      </p>
      <p className="text-xs text-ink-muted">{t("rc3_video_error_audio_copyright_hint")}</p>
      {requestId && (
        <p className="select-all font-mono text-[11px] text-ink-subtle" data-testid={`${testId}-request-id`}>
          {interpolate(t("rc3_video_error_request_id"), { id: requestId })}
        </p>
      )}
    </div>
  );
}

/** Owner decision R3: what an older voice means for this clip, and what brings it to the current one. */
function VoiceChangeNote({
  change,
  revoiceShown,
  testId,
}: {
  change: Rc3VoiceChange;
  revoiceShown: boolean;
  testId: string;
}) {
  const { t } = useLanguage();
  const what = change.versionChanged
    ? interpolate(t("rc3_video_voice_old_version"), { name: change.name, was: String(change.was ?? "?"), now: String(change.now) })
    : interpolate(t("rc3_video_voice_old_settings"), { name: change.name });
  const fix = !change.approved
    ? t("rc3_video_voice_old_approve_first")
    : revoiceShown
      ? t("rc3_video_voice_old_revoice")
      : t("rc3_video_voice_old_make_again");
  return (
    <p className="text-xs text-status-draft" data-testid={testId}>
      {what} {fix}
    </p>
  );
}

const CAUSE_KEYS: Record<Rc3ShotInputCause, TranslationKey> = {
  frame: "rc3_video_frame_text_changed",
  direction: "rc3_video_note_direction",
  script: "rc3_video_note_script",
};

function ShotRow({
  shotId,
  jobId,
  hasDialogue,
  deliveryTag,
  onSaveDelivery,
  lengthSec,
  referenceIds,
  clip,
  frame,
  storyboard,
  direction,
  plan,
  beatTexts,
  canRedo,
  waitsFor,
  onGoStoryboard,
  onRedo,
  onRevoice,
  onPickDraw,
  onVoiceChecked,
  edit,
  reading,
  showOriginal,
  hidden = false,
  beforeChanged = false,
  joinBeforeKey,
  nameOf,
  inputCauses,
  assetSources,
  voiceProfiles = [],
  sceneTexts,
  speakerVoices,
}: ShotRowProps) {
  const frameTextChanged = inputCauses.length > 0;
  const { t } = useLanguage();
  const config = useRc3Config();
  const voiceIdentity = Boolean(config?.voiceIdentity);
  const ownPictures = Boolean(config?.clipFromApproved);
  const [editing, setEditing] = useState(false);
  const shot = direction.direction?.shots.find((s) => s.shot_id === shotId);
  const status: Rc3ClipStatus = clip?.status ?? "queued";
  const busy = clipInFlight(clip);
  const currentPrompt = rc3CurrentPrompt(plan, shotId);
  const edited = promptDiffersFromModel(plan, shotId);
  // A clip made from an older prompt gets its own label; the frame label stays for the other
  // reasons (#998 D3). The clip's storyboard digest is not compared (#1026 S6).
  // Stage 6: what this text says otherwise than the approved positions, as found when it was edited or last sent; of the
  // picture and the text the shot has now only.
  const textWarnings =
    clip?.approvedClip && clip.providerPrompt === currentPrompt && clip.frameImageKey === frame?.imageKey
      ? clip.approvedClip.instruction
      : edited && plan.promptWarnings?.[shotId]?.imageKey === frame?.imageKey
        ? plan.promptWarnings?.[shotId]?.found
        : undefined;
  const olderPrompt = Boolean(clip?.videoUrl && !isRc3ClipPromptCurrent(clip, plan));
  const stale = Boolean(
    clip?.videoUrl &&
      frame &&
      !(
        isRc3FrameApproved(frame, storyboard, assetSources, sceneTexts) &&
        clip.frameImageKey === frame.imageKey
      )
  );
  // #1033 R7: the clip spoke with a voice that is not the speaker's voice now. Shown only for a
  // clip that has its video; the redo is the PD's call (nothing re-renders by itself).
  const voiceChanged = Boolean(
    clip?.videoUrl && speakerVoices && !rc3ClipVoicesCurrent(clip, speakerVoices.voices, speakerVoices.picks)
  );
  const error = clipErrorLine(clip, t);
  const tryAgain = status === "failed" && typeof clip?.error === "object" && clip.error?.code === AUDIO_COPYRIGHT_REFUSED;
  const skipped = clip?.skipped ?? [];
  const submitUrl = clip?.submitKey ? rc3CallUrl(clip.submitKey) : null;
  // Audit P1.6 (VOX-12): a clip that shipped silent is its own render, with voice identity on.
  const revoiceShown = Boolean(
    onRevoice &&
      isRc3RevoiceEnabled() &&
      clip?.status === "done" &&
      (clip.rawVideoKey || (voiceIdentity && clip.dialogueAudio !== "voice" && clip.videoKey))
  );
  const voiceAfterKey = voiceAfterLabel(clip);
  const [checkingVoice, setCheckingVoice] = useState(false);
  // Owner decision R3: the line was spoken with an older voice than the Voice Bible has now.
  const voiceChange = clip?.dialogueAudio === "voice" ? rc3VoiceChange(singleClipVoice(clip.lipsyncVoice), voiceProfiles) : null;
  // Owner decision R3: what Make again and Re-voice may cost, from the server's rates.
  const renderCost = makeAgainEstimate(config?.clipCost, lengthSec, hasDialogue);
  const revoiceCost = revoiceEstimate(config?.clipCost, clip?.durationSec ?? lengthSec, clip?.lipsyncDelivery?.spoken);
  const withCost = (label: string, cost: string | null) => (cost ? `${label} (${cost})` : label);
  const renderCostText = renderCost
    ? renderCost.high > renderCost.low
      ? interpolate(t("rc3_video_cost_range"), { low: formatUsd(renderCost.low), high: formatUsd(renderCost.high) })
      : interpolate(t("rc3_video_cost_about"), { usd: formatUsd(renderCost.low) })
    : null;
  const revoiceCostText = revoiceCost !== null ? interpolate(t("rc3_video_cost_about"), { usd: formatUsd(revoiceCost) }) : null;

  const readable = (value: string) =>
    /^[A-Z][A-Z0-9_]*(:[A-Z0-9_]+)?$/.test(value) ? nameOf(value.replace(/^[A-Z]+:/, "")) : value;
  const sectionTitle = "mb-2 text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle";

  return (
    <li
      // overflow-clip, not hidden: the prompt editor's save row floats (sticky) inside this card.
      className={cn("min-w-0 overflow-clip rounded-3xl border border-line bg-surface-raised/40 shadow-card", hidden && "hidden")}
      data-testid={`clip-${shotId}`}
    >
      <header className="flex flex-wrap items-center gap-2.5 border-b border-line px-5 py-4">
        <h4 className="text-title-md font-semibold text-ink" title={shotId}>
          {shotLabel(t, shotId)}
        </h4>
        <span className="text-xs text-ink-muted">
          {t("rc3_video_length")}: {lengthSec}s
        </span>
        {plan.speechTiming?.[shotId] && (
          // Batch 10: the shot was timed to its measured line.
          <span className="text-xs text-ink-muted" data-testid={`speech-fit-${shotId}`}>
            {plan.speechTiming[shotId].lengthenedFrom
              ? interpolate(t("rc3_video_speech_lengthened"), {
                  line: plan.speechTiming[shotId].lineSec,
                  from: plan.speechTiming[shotId].lengthenedFrom ?? 0,
                })
              : interpolate(t("rc3_video_speech_fits"), { line: plan.speechTiming[shotId].lineSec })}
          </span>
        )}
        <span className="text-xs text-ink-muted">{t(CLIP_STATUS_KEYS[status])}</span>
        <Rc3Progress progress={clip?.progress} busy={busy} testId={`clip-progress-${shotId}`} />
        {clip?.reusedFrom && (
          // Batch 13: the same inputs made this clip before; nothing was paid again.
          <span className="text-xs text-ink-muted" data-testid={`clip-reused-${shotId}`}>
            {interpolate(t("rc3_video_reused"), { shot: clip.reusedFrom.shotId })}
          </span>
        )}
        {busy && <Loader2 className="h-3 w-3 animate-spin text-brand-strong" />}
        {stale && (
          <span className="rounded-full px-2 py-0.5 text-xs font-semibold bg-status-draft/15 text-status-draft" data-testid={`clip-stale-${shotId}`}>
            {t("rc3_video_clip_stale")}
          </span>
        )}
        {beforeChanged && (
          <span className="rounded-full px-2 py-0.5 text-xs font-semibold bg-status-draft/15 text-status-draft" data-testid={`clip-before-changed-${shotId}`}>
            {t("rc3_video_clip_before_changed")}
          </span>
        )}
        {voiceChanged && (
          <span
            className="rounded bg-amber-100 px-2 py-0.5 text-xs font-bold text-amber-800 dark:bg-amber-900/40 dark:text-amber-300"
            data-testid={`clip-voice-changed-${shotId}`}
          >
            {t("rc3_video_clip_voice_changed")}
          </span>
        )}
        {olderPrompt && (
          <span className="rounded-full px-2 py-0.5 text-xs font-semibold bg-status-draft/15 text-status-draft" data-testid={`clip-older-prompt-${shotId}`}>
            {t("rc3_video_prompt_older")}
          </span>
        )}
        {clip?.carriedFrom && (
          <span className="rounded-full bg-white/[0.06] px-2 py-0.5 text-xs font-bold text-ink-muted" data-testid={`clip-carried-${shotId}`}>
            {t("rc3_carried_chip")}
          </span>
        )}
        {voiceChange && (
          <span className="rounded-full px-2 py-0.5 text-xs font-semibold bg-status-draft/15 text-status-draft" data-testid={`clip-old-voice-${shotId}`}>
            {t("rc3_video_voice_old")}
          </span>
        )}
        {voiceAfterKey && (
          // CC-13 (owner, 2026-12-15): the clip's voice comes after its first frame.
          <span
            className={
              voiceAfterKey === "rc3_video_voice_held"
                ? "rounded-full px-2 py-0.5 text-xs font-semibold bg-status-failed/15 text-status-failed"
                : voiceAfterKey === "rc3_video_voice_checked"
                  ? "rounded-full px-2 py-0.5 text-xs font-semibold bg-status-completed/15 text-status-completed"
                  : "rounded-full px-2 py-0.5 text-xs font-semibold bg-status-draft/15 text-status-draft"
            }
            data-testid={`clip-voice-after-${shotId}`}
          >
            {voiceAfterKey === "rc3_video_voice_checked"
              ? interpolate(t(voiceAfterKey), { name: clip?.voiceChecked?.by.name || "?" })
              : t(voiceAfterKey)}
          </span>
        )}
        {voiceAfterKey === "rc3_video_voice_listen" && onVoiceChecked && clip?.videoKey && (
          // CC-13 (owner 2026-12-16): the cut waits until the owner listened and found the voice right.
          <Button
            size="sm"
            variant="outline"
            disabled={checkingVoice}
            onClick={async () => {
              setCheckingVoice(true);
              try {
                await onVoiceChecked(shotId, clip.videoKey as string);
              } finally {
                setCheckingVoice(false);
              }
            }}
            data-testid={`clip-voice-check-${shotId}`}
          >
            {t("rc3_video_voice_check")}
          </Button>
        )}
        <Rc3LanguageFlag check={clip?.providerTextCheck} testId={`lang-flag-${shotId}`} />
        {clip?.sceneTextCheck?.ok === false && (
          <span
            className="rounded bg-amber-100 px-2 py-0.5 text-xs font-bold text-amber-800 dark:bg-amber-900/40 dark:text-amber-300"
            data-testid={`clip-scene-text-${shotId}`}
          >
            {t("rc3_scene_text_mismatch")}
            <span className="ml-1 font-normal" data-testid={`clip-scene-text-expected-${shotId}`}>
              {t("rc3_scene_text_expected")}: {clip.sceneTextCheck.expected.map((line) => `'${line}'`).join(" ")}
            </span>
          </span>
        )}
        {clip?.sceneTextNoRoom && (
          <span
            className="rounded bg-amber-100 px-2 py-0.5 text-xs font-bold text-amber-800 dark:bg-amber-900/40 dark:text-amber-300"
            data-testid={`clip-scene-text-no-room-${shotId}`}
          >
            {t("rc3_scene_text_no_room")}
          </span>
        )}
        <LipsyncBadgeView badge={lipsyncBadge(clip)} testId={`lipsync-${shotId}`} />
        {clip?.costUsd != null && (
          <span className="ml-auto font-mono text-xs text-ink-subtle">
            {t("rc3_video_cost")}: ${clip.costUsd.toFixed(2)}
          </span>
        )}
      </header>

      <div className="space-y-5 p-5">
        {/* The clip and what the checks found */}
        <div className="space-y-2">
          {clip?.videoUrl && status !== "failed" ? (
            <video src={clip.videoUrl} controls preload="metadata" className="aspect-video w-full rounded-2xl border border-line bg-black" />
          ) : (
            <div className="flex aspect-video items-center justify-center rounded-2xl border border-dashed border-line-strong bg-black/40 px-4 text-center text-sm text-ink-muted">
              {tryAgain ? (
                <ClipTryAgainNotice clip={clip} testId={`clip-try-again-${shotId}`} t={t} />
              ) : status === "failed" && error ? (
                <span className="flex flex-col items-center gap-3">
                  <span className="text-status-failed">{error}</span>
                  {typeof clip?.error === "object" && clip.error?.code === CLIP_NOT_AS_APPROVED && (
                    <ApprovedClipHeld found={clip.approvedClip?.found} shotId={shotId} />
                  )}
                  {typeof clip?.error === "object" && clip.error?.code === "BUDGET_REACHED" && (
                    <Button variant="outline" size="sm" onClick={() => requestFix({ stage: 44, id: "plan-cost-limit" })}>
                      {t("rc3_video_limit_change")}
                    </Button>
                  )}
                </span>
              ) : (
                t(CLIP_STATUS_KEYS[status])
              )}
            </div>
          )}
          <AudioQaLine qa={clip?.audioQa} testId={`clip-audio-qa-${shotId}`} />
          {clip?.dialogueLayers && (clip.dialogueLayers.placed.length > 0 || clip.dialogueLayers.overflow.length > 0 || clip.dialogueLayers.error) && (
            <p className="text-xs text-ink-muted" data-testid={`clip-layers-${shotId}`}>
              {clip.dialogueLayers.placed.length > 0 &&
                interpolate(t("rc3_video_layers"), {
                  lines: clip.dialogueLayers.placed
                    .map((l) => `${l.lineId} (${l.speaker}) ${l.startSec.toFixed(1)}-${l.endSec.toFixed(1)}s`)
                    .join(", "),
                })}
              {clip.dialogueLayers.overflow.length > 0 && (
                <span className="ml-2 text-status-draft">
                  {interpolate(t("rc3_video_layers_overflow"), {
                    lines: clip.dialogueLayers.overflow.map((l) => l.lineId).join(", "),
                  })}
                </span>
              )}
              {clip.dialogueLayers.error && (
                <span className="ml-2 text-status-draft">
                  {interpolate(t("rc3_video_layers_failed"), { error: clip.dialogueLayers.error })}
                </span>
              )}
            </p>
          )}
          {(clip?.lipsyncTiming || clip?.lipsyncFallback) && (
            <p className="text-xs text-ink-muted" data-testid={`clip-timing-${shotId}`}>
              {clip.lipsyncTiming &&
                interpolate(t("rc3_video_timing"), {
                  source: t(TIMING_SOURCE_KEYS[clip.lipsyncTiming.source] ?? "rc3_video_timing_stt"),
                })}
              {clip.lipsyncTiming?.alignmentLoss != null &&
                ` · ${interpolate(t("rc3_video_timing_loss"), { loss: clip.lipsyncTiming.alignmentLoss.toFixed(2) })}`}
              {clip.lipsyncTiming?.onsetErrorMs &&
                ` · ${interpolate(t("rc3_video_timing_onset"), {
                  median: Math.round(clip.lipsyncTiming.onsetErrorMs.medianMs),
                  p95: Math.round(clip.lipsyncTiming.onsetErrorMs.p95Ms),
                })}`}
              {clip.lipsyncFallback === "closed_mouth" && (
                <span className="ml-2 text-status-draft">{t("rc3_video_fallback_closed_mouth")}</span>
              )}
            </p>
          )}
          {clip?.lipsyncLanguage?.primary && (
            <p className="text-xs text-ink-muted" data-testid={`clip-language-${shotId}`}>
              {t("rc3_video_language")}: {[clip.lipsyncLanguage.primary, ...clip.lipsyncLanguage.secondary].join(" + ")}
              {(clip.lipsyncLanguage.flags?.romanisedKorean ?? []).length > 0 && (
                <span className="ml-2 text-status-draft" data-testid={`clip-romanised-${shotId}`}>
                  {interpolate(t("rc3_video_romanised_korean"), {
                    words: (clip.lipsyncLanguage.flags?.romanisedKorean ?? []).join(", "),
                  })}
                </span>
              )}
            </p>
          )}
          {clip?.lipsyncDelivery?.spoken && (
            <p className="text-xs text-ink-muted" data-testid={`clip-delivery-${shotId}`}>
              {t("rc3_video_delivery")}: <span className="font-mono">{clip.lipsyncDelivery.spoken}</span>
              {clip.lipsyncDelivery.voiceSettings &&
                ` (${Object.entries(clip.lipsyncDelivery.voiceSettings)
                  .map(([k, v]) => `${k} ${v}`)
                  .join(", ")})`}
            </p>
          )}
          {/* rc4_line_acting: how every other speaker of the shot was directed. */}
          {[...(clip?.lipsyncVoices ?? []), ...(clip?.dialogueLayers?.placed ?? [])].map((voice, i) =>
            voice.directed?.spoken ? (
              <p key={i} className="text-xs text-ink-muted" data-testid={`clip-delivery-${shotId}-${i}`}>
                {t("rc3_video_delivery")} ({nameOf(voice.speaker)}): <span className="font-mono">{voice.directed.spoken}</span>
              </p>
            ) : null
          )}
          {voiceChange && (
            <VoiceChangeNote change={voiceChange} revoiceShown={revoiceShown} testId={`clip-old-voice-note-${shotId}`} />
          )}
          {clip?.videoUrl && tryAgain && <ClipTryAgainNotice clip={clip} testId={`clip-try-again-${shotId}`} t={t} />}
          {clip?.videoUrl && status === "failed" && error && !tryAgain && <div className="text-sm text-status-failed">{error}</div>}
          {clip?.clipChecks && <ClipChecksLine checks={clip.clipChecks} shotId={shotId} t={t} />}
          {clip?.status === "done" && <VisualQaLine check={clip.visualQa} testId={`clip-qa-${shotId}`} />}
          {clip?.status === "done" && (
            <ClipJoinLine check={clip.joinCheck} beforeFrameKey={joinBeforeKey} testId={`clip-join-${shotId}`} />
          )}
          {clip?.status === "done" && <RoomWarningsLine trace={clip.envTrace} testId={`clip-room-${shotId}`} />}
          {clip?.redoSuggested && (
            <p className="text-xs font-semibold text-status-failed" data-testid={`clip-redo-suggested-${shotId}`}>
              {interpolate(t("rc3_video_redo_suggested"), { fix: clip.redoSuggested.corrections.join("; ") })}
            </p>
          )}
        </div>

        <ClipWaitsForPicture shotId={shotId} waitsFor={waitsFor} onGoStoryboard={onGoStoryboard} />

        {/* Make it again, or re-voice it */}
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            className="gap-2"
            onClick={() => onRedo(shotId)}
            disabled={!canRedo || busy || frameTextChanged}
            aria-describedby={clip?.videoUrl ? `clip-redo-hint-${shotId}` : undefined}
            data-testid={`clip-redo-${shotId}`}
          >
            <RefreshCw className="h-4 w-4" />
            {withCost(clip?.videoUrl ? t("rc3_video_regenerate") : t("rc3_video_generate_one"), renderCostText)}
          </Button>
          {revoiceShown && clip && onRevoice && (
            <Button
              variant="outline"
              data-testid={`clip-revoice-${shotId}`}
              onClick={() => onRevoice(shotId)}
              disabled={!canRedo || busy || clip.revoice?.status === "queued" || clip.revoice?.status === "running"}
              aria-describedby={`clip-revoice-hint-${shotId}`}
            >
              {withCost(t("rc3_video_revoice"), revoiceCostText)}
            </Button>
          )}
          {clip?.revoice && (
            <span
              className={clip.revoice.status === "failed" ? "text-xs text-status-failed" : "text-xs text-ink-muted"}
              data-testid={`clip-revoice-status-${shotId}`}
            >
              {clip.revoice.status === "failed"
                ? interpolate(t("rc3_video_revoice_failed"), {
                    error:
                      clip.revoice.error?.code === VOICE_PREPARE_FAILED
                        ? t("rc3_video_revoice_error_voice_prepare_failed")
                        : clip.revoice.error?.code === STEP3_CHANGED
                          ? t("rc3_job_refused_step3_changed")
                          : jobFailureText(clip.revoice.error?.message),
                  })
                : t(
                    clip.revoice.status === "done"
                      ? clip.revoice.unchanged
                        ? "rc3_video_revoice_unchanged"
                        : "rc3_video_revoice_done"
                      : clip.revoice.status === "running"
                        ? "rc3_video_revoice_running"
                        : "rc3_video_revoice_queued"
                  )}
            </span>
          )}
          {submitUrl && (
            <a href={submitUrl} target="_blank" rel="noreferrer" className="ml-auto inline-flex items-center gap-1 text-xs text-brand-strong underline-offset-4 hover:underline">
              {t("rc3_video_submit_open")}
              <ExternalLink className="size-3" aria-hidden />
            </a>
          )}
        </div>
        {/* Owner decision R3: what each action redoes and what it may cost, before it is clicked. */}
        {(clip?.videoUrl || revoiceShown) && (
          <div className="space-y-1 text-xs text-ink-muted">
            {clip?.videoUrl && (
              <p id={`clip-redo-hint-${shotId}`} data-testid={`clip-redo-hint-${shotId}`}>
                {renderCost && renderCost.renders > 1
                  ? interpolate(t("rc3_video_make_again_hint_line"), { renders: String(renderCost.renders) })
                  : t("rc3_video_make_again_hint")}
              </p>
            )}
            {revoiceShown && (
              <p id={`clip-revoice-hint-${shotId}`} data-testid={`clip-revoice-hint-${shotId}`}>
                {t("rc3_video_revoice_hint")}
              </p>
            )}
          </div>
        )}

        {/* What the clip was made from */}
        <div className="grid gap-4 sm:grid-cols-2">
          {frame?.imageUrl && (
            <div>
              <div className={sectionTitle}>
                {t("rc3_video_frame")}
                {clip?.frameMode === "chain" ? (
                  <span className="ml-1 font-normal normal-case tracking-normal" data-testid={`frame-mode-${shotId}`}>
                    ({interpolate(t("rc3_video_chained_from"), { shot: clip.chainedFrom ?? "" })})
                  </span>
                ) : clip?.frameMode === "first_frame" ? (
                  <span className="ml-1 font-normal normal-case tracking-normal" data-testid={`frame-mode-${shotId}`}>
                    ({t(clip.frameModeReason === "chain_drifted" ? "rc3_video_chain_drifted" : "rc3_video_first_frame_bound")})
                  </span>
                ) : clip?.frameMode === "omni_reference" ? (
                  <span className="ml-1 font-normal normal-case tracking-normal" data-testid={`frame-mode-${shotId}`}>
                    ({interpolate(t("rc3_video_reference_mode"), {
                      reason: t(MODE_REASON_KEYS[clip.frameModeReason ?? ""] ?? "rc3_video_mode_reason_no_frame"),
                    })})
                  </span>
                ) : (
                  clip?.imageBinding && (
                    <span className="ml-1 font-mono font-normal normal-case tracking-normal">
                      ({interpolate(t("rc3_video_binding_image_n"), { n: "1" })})
                    </span>
                  )
                )}
              </div>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={frame.imageUrl} alt={shotId} loading="lazy" className="aspect-video w-full rounded-xl border border-line bg-black object-contain" />
            </div>
          )}
          {clip?.lastFrameUrl && (
            <div data-testid={`last-frame-${shotId}`}>
              <div className={sectionTitle}>{t("rc3_video_last_frame")}</div>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={clip.lastFrameUrl} alt={`${shotId} last frame`} loading="lazy" className="aspect-video w-full rounded-xl border border-line bg-black object-contain" />
            </div>
          )}
          <div className="sm:col-span-2">
            <div className={sectionTitle}>{t("rc3_video_refs")}</div>
            {(clip?.frameMode === "first_frame" || clip?.frameMode === "chain") && (
              <div className="mb-2 text-xs text-ink-muted" data-testid={`sheets-not-sent-${shotId}`}>
                {t("rc3_video_sheets_not_sent")}
              </div>
            )}
            {referenceIds.length === 0 ? (
              <div className="text-sm text-ink-subtle">-</div>
            ) : (
              <ul className="flex flex-wrap gap-2.5">
                {referenceIds.map((assetId) => {
                  const source = direction.assetSources[assetId];
                  const url = sheetImageUrl(source?.imageRef);
                  const imageNumber = clip?.imageRoster?.find((r) => r.assetId === assetId)?.n;
                  return (
                    <li key={assetId} className="flex items-center gap-2 rounded-2xl border border-line bg-black/20 p-1.5 pr-3 text-sm text-ink">
                      {url && (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img src={url} alt={source?.name ?? assetId} loading="lazy" className="size-12 rounded-xl object-cover" />
                      )}
                      <span className="flex flex-col gap-0.5">
                        <span className="text-xs font-medium">{readable(source?.name ?? assetId)}</span>
                        {imageNumber !== undefined && (
                          <span className="font-mono text-[10px] text-ink-subtle" data-testid={`image-number-${shotId}-${assetId}`}>
                            {interpolate(t("rc3_video_binding_image_n"), { n: String(imageNumber) })}
                          </span>
                        )}
                      </span>
                      {skipped.includes(assetId) && (
                        <span className="rounded-lg px-2 py-0.5 font-mono text-xs bg-status-draft/15 text-status-draft">
                          {interpolate(t("rc3_video_no_sheet"), { id: assetId })}
                        </span>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </div>

        {shot && shot.primary_beat_ids.length > 0 && (
          <section>
            <h5 className={sectionTitle}>{t("rc3_video_beats")}</h5>
            <ul className="space-y-2">
              {shot.primary_beat_ids.map((beatId) => (
                <li key={beatId} className="rounded-xl border-l-2 border-brand-strong/50 bg-white/[0.03] px-4 py-2.5 text-sm leading-relaxed text-ink">
                  <span className="mr-2 font-mono text-[10px] text-ink-subtle">{beatId}</span>
                  {beatTexts[beatId] ?? ""}
                </li>
              ))}
            </ul>
          </section>
        )}

        {/* The instructions the video AI gets */}
        <section className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_video_prompt_label")}</span>
            {edited && (
              <span className="rounded-full px-2 py-0.5 text-xs font-semibold bg-brand/15 text-brand-strong" data-testid={`prompt-edited-${shotId}`}>
                {t("rc3_video_prompt_badge")}
              </span>
            )}
          </div>
          {edit && editing && currentPrompt !== null ? (
            <ClipPromptEditor shotId={shotId} prompt={plan.promptSourceKo?.[shotId] ?? currentPrompt} edit={edit} onClose={() => setEditing(false)} />
          ) : currentPrompt !== null ? (
            <Rc3ReadingText
              text={currentPrompt}
              sourceKo={plan.promptSourceKo?.[shotId]}
              kind="video"
              reading={reading}
              showOriginal={showOriginal}
              as="p"
              className="whitespace-pre-wrap rounded-2xl border border-line bg-white/[0.02] px-4 py-3 text-sm leading-relaxed text-ink"
              testId={`prompt-${shotId}`}
            />
          ) : (
            <p className="text-sm text-ink-subtle">{t("rc3_video_prompt_none")}</p>
          )}
          {clip?.providerPrompt && clip.providerPrompt !== currentPrompt && (
            <div className="space-y-1" data-testid={`prompt-sent-${shotId}`}>
              <div className="text-xs font-medium text-ink-muted">{t("rc3_video_prompt_sent_with")}</div>
              <Rc3ReadingText
                text={clip.providerPrompt}
                kind="video"
                reading={reading}
                showOriginal={showOriginal}
                as="p"
                className="whitespace-pre-wrap rounded-2xl border border-line bg-white/[0.02] px-4 py-3 text-sm text-ink"
              />
            </div>
          )}
          {clip?.imageBinding && clip.sentPrompt && clip.sentPrompt !== clip.providerPrompt && (
            <details className="space-y-1 rounded-2xl border border-line bg-white/[0.02] p-3 text-sm" data-testid={`binding-${shotId}`}>
              <summary className="cursor-pointer text-xs font-medium text-ink-muted">{t("rc3_video_binding_title")}</summary>
              <ul className="mt-2 list-disc pl-5 text-ink">
                {(clip.imageRoster ?? []).map((r) => (
                  <li key={r.n}>
                    {interpolate(t("rc3_video_binding_image_n"), { n: String(r.n) })}:{" "}
                    {r.role === "start" || r.role === "first_frame" ? t("rc3_video_frame") : (r.name ?? t("rc3_video_binding_unnamed"))}
                  </li>
                ))}
              </ul>
              <Rc3ReadingText
                text={clip.sentPrompt}
                kind="video"
                reading={reading}
                showOriginal={showOriginal}
                as="p"
                className="whitespace-pre-wrap rounded-xl bg-white/[0.03] px-3 py-2 text-ink"
                testId={`sent-prompt-${shotId}`}
              />
              {(clip.unboundTags ?? []).length > 0 && (
                <p className="text-xs text-ink-muted" data-testid={`binding-removed-${shotId}`}>
                  {interpolate(t("rc3_video_binding_removed"), { tags: (clip.unboundTags ?? []).join(", ") })}
                </p>
              )}
            </details>
          )}
          {frameTextChanged && (
            // #1026 S4, S9: this shot's frame text moved since its prompt was written; render waits for the PD.
            <div
              className="space-y-2 rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-3 text-sm text-status-draft"
              data-testid={`frame-text-changed-${shotId}`}
            >
              {inputCauses.map((cause) => (
                <p key={cause} data-testid={`shot-note-${cause}-${shotId}`}>
                  {t(CAUSE_KEYS[cause])}
                </p>
              ))}
              {edit && !editing && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => edit.keep(shotId)}
                  disabled={edit.pending}
                  data-testid={`prompt-keep-${shotId}`}
                >
                  {t("rc3_video_prompt_keep")}
                </Button>
              )}
            </div>
          )}
          {edit && !editing && currentPrompt !== null && (
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                className="gap-1.5"
                onClick={() => {
                  edit.clearError();
                  setEditing(true);
                }}
                disabled={edit.pending}
              >
                <PencilLine aria-hidden className="size-3.5" />
                {t("rc3_video_prompt_edit")}
              </Button>
              {edited && (
                <Button variant="outline" size="sm" onClick={() => edit.reset(shotId)} disabled={edit.pending}>
                  {t("rc3_video_prompt_reset_shot")}
                </Button>
              )}
            </div>
          )}
          {hasDialogue && plan.status === "ready" && (
            <DeliveryTagEditor
              testId={`delivery-${shotId}`}
              inputTestId={`delivery-input-${shotId}`}
              value={deliveryTag}
              onSave={(tag) => onSaveDelivery(jobId, tag)}
            />
          )}
          {ownPictures && <ClipTextWarning found={textWarnings} edited={edited} shotId={shotId} />}
          {edited && <ClipPromptOriginal plan={plan} shotId={shotId} />}
          {edit && <PromptEditErrors edit={edit} shotId={shotId} />}
        </section>

        {clip && <DrawList clip={clip} onPick={(videoKey) => onPickDraw(shotId, videoKey)} />}
      </div>
    </li>
  );
}

/** Slice 6: the outputs the video plan lists. */
const PLAN_SYNC_LAYERS = ["clip", "cut"] as const;

interface PlanDetailProps {
  projectId: string;
  run: Rc3Run;
  direction: Rc3Direction;
  storyboard: Rc3Storyboard;
  frames: Rc3Frame[];
  plan: Rc3VideoPlan;
  approved: boolean;
  seriesId?: string | null;
  onShortenLine?: (beatId: string) => void;
  speakerVoices?: Rc3SpeakerVoices | null;
  onChangeVoice?: (variantId: string) => void;
  /** The session user, recorded by the server as who checked a voice; null hides the voice check. */
  approver?: { id: string; name: string } | null;
  /** Opens the Storyboard step, where a picture a clip waits for is drawn or approved. */
  onGoStoryboard?: () => void;
  /** #1120: the shots a clip was refused for; empty once a submit goes through. */
  onNotReady: (notReady: Rc3NotReadyShot[]) => void;
}

function PlanDetail({
  projectId,
  run,
  direction,
  storyboard,
  frames,
  plan,
  approved,
  seriesId = null,
  onShortenLine,
  speakerVoices,
  onChangeVoice,
  approver = null,
  onGoStoryboard,
  onNotReady,
}: PlanDetailProps) {
  const { t } = useLanguage();
  // Audit P3.1: the PD directs each lip-synced line when the backend runs voice delivery.
  const planConfig = useRc3Config();
  const voiceDelivery = Boolean(planConfig?.voiceDelivery);
  // Slice 6: fact synchronisation runs (the server says so only while its switch is on).
  const factSync = Boolean(planConfig?.factSync);
  const [clips, setClips] = useState<Rc3Clip[]>([]);
  // Before the clips are read every shot looks unmade, so Generate would count, and pay for, shots that have one.
  const [clipsState, setClipsState] = useState<ReadState>("loading");
  // Owner decision R3: the Voice Bible as it is now, read only when a clip carries a Voice Bible record.
  const voiceProfiles = useRc3VoiceProfiles(projectId, seriesId, clips.some((clip) => singleClipVoice(clip.lipsyncVoice)?.profile));
  const [clipError, setClipError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [playlist, setPlaylist] = useState<Rc3Clip[] | null>(null);
  const [playIndex, setPlayIndex] = useState(0);
  const [confirmingReset, setConfirmingReset] = useState(false);
  const [showOriginal, setShowOriginal] = useState(false);
  // The clip open beside the grid; the first one still to make or check until the PD picks.
  const [openShotId, setOpenShotId] = useState<string | null>(null);
  const reading = usePromptReadingTranslation(projectId);
  const playerRef = useRef<HTMLVideoElement | null>(null);

  const editApi = useRc3PromptEdit({
    projectId,
    runId: run.id,
    directionId: direction.id,
    storyboardId: storyboard.id,
    planId: plan.id,
    baseRevision: plan.promptRevision ?? 0,
  });

  useEffect(() => {
    setClips([]);
    setClipsState("loading");
    return subscribeToRc3Clips(
      projectId,
      run.id,
      direction.id,
      storyboard.id,
      plan.id,
      (read, answered) => {
        setClips(read);
        if (answered !== false) setClipsState("ready");
      },
      () => setClipsState("error")
    );
  }, [projectId, run.id, direction.id, storyboard.id, plan.id]);

  const handleJobUpdate = useCallback((update: Rc3ClipJobUpdate) => {
    if (update.status === "failed" || update.status === "cancelled") {
      setClipError(`${update.shotId ? shotLabel(t, update.shotId) : ""}: ${jobFailureText(update.error ?? update.status)}`);
    }
  }, []);

  const { submitJob, cancelJob, pendingCompletedUpdates, clearPendingUpdates } = useRc3ClipOrchestrator({
    projectId,
    runId: run.id,
    directionId: direction.id,
    storyboardId: storyboard.id,
    planId: plan.id,
    onJobUpdate: handleJobUpdate,
  });

  // Jobs that finished while this page was closed: apply once, then clear.
  useEffect(() => {
    if (pendingCompletedUpdates.length === 0) return;
    pendingCompletedUpdates.forEach(handleJobUpdate);
    clearPendingUpdates();
  }, [pendingCompletedUpdates, handleJobUpdate, clearPendingUpdates]);

  const jobs = plan.plan?.jobs ?? [];
  const shotIds = jobs.map((job) => job.shot_ids[0]);
  const clipByShot = new Map(clips.map((clip) => [clip.shotId, clip]));
  const current = isRc3VideoPlanCurrent(plan, storyboard);
  const anyInFlight = clips.some(clipInFlight);
  // #998 D1, D6: the page mirrors the backend; a queued clip also blocks an edit.
  const editable = isRc3PlanPromptEditable(plan, storyboard, direction, run, clips);
  const assetSources = useRc3LiveAssetSources(projectId, direction);
  const sceneTexts = rc3SceneTextsForRun(run, direction.direction);
  // Stage 6 (the server's switch): a clip waits for its own picture and that of the shot it goes straight on from, not for
  // every one. Off, nothing waits here and `approved` counts them all, as before.
  const ownPictures = Boolean(planConfig?.clipFromApproved);
  const notReady = ownPictures ? rc3PicturesNotReady(storyboard, frames, direction.stagingRecord, assetSources, sceneTexts) : new Set<string>();
  // The server may know of a picture that is not ready for a reason this page does not: such a clip waits until a picture changes.
  const picturesNow = frames.map((f) => `${f.shotId}:${f.imageKey}:${f.approval?.imageKey}`).join("|");
  const [refusedFor, setRefusedFor] = useState<{ pictures: string; shots: string[] }>({ pictures: "", shots: [] });
  const waitsFor = (id: string) => {
    if (!ownPictures) return [];
    const known = rc3ClipWaitsFor(plan, id, notReady);
    return known.length === 0 && refusedFor.pictures === picturesNow && refusedFor.shots.includes(id) ? [id] : known;
  };
  const noteRefused = (id: string, code?: string) => {
    if (code !== CLIP_WAITS_FOR_PICTURE) return;
    setRefusedFor((before) => ({ pictures: picturesNow, shots: [...(before.pictures === picturesNow ? before.shots : []), id] }));
  };
  const waits = (id: string) => waitsFor(id).length > 0;
  const picturesOk = ownPictures || approved;
  // #1026 S9: shots whose frame text moved wait for the PD; Generate starts at the next other shot.
  const inputCauses = rc3ShotInputChanged(plan, storyboard, direction, run.script);
  const changedShots = new Set(Object.keys(inputCauses).filter((id) => inputCauses[id].length > 0));
  const nextShot =
    shotIds.find((id) => clipByShot.get(id)?.status !== "done" && !changedShots.has(id) && !waits(id)) ??
    shotIds.find((id) => !changedShots.has(id) && !waits(id));
  const canGenerate =
    clipsState === "ready" && plan.status === "ready" && current && picturesOk && (!ownPictures || Boolean(nextShot)) && !submitting && !anyInFlight;
  const clipCurrent = (clip: Rc3Clip, frame: Rc3Frame) =>
    isRc3ClipCurrent(clip, frame, storyboard, plan, {
      assetSources,
      direction: direction.direction,
      script: run.script,
      voices: speakerVoices?.voices,
      picks: speakerVoices?.picks,
      sceneTexts,
      clips,
    });
  // #1027 S16: a done clip that is still current and has no note is kept; the rest are rendered.
  const kept = (id: string) => {
    const clip = clipByShot.get(id);
    const frame = frames.find((f) => f.shotId === id);
    return Boolean(clip?.status === "done" && clip.videoUrl && frame && !changedShots.has(id) && clipCurrent(clip, frame));
  };
  const keptCount = shotIds.filter(kept).length;
  const toRenderCount = shotIds.filter((id) => !kept(id) && !changedShots.has(id) && !waits(id)).length;
  const waitingCount = shotIds.filter(waits).length;
  const spent = spentUsd(clips);
  const plannedClipsUsd = planClipsEstimate(planConfig?.clipCost, plan.plan?.jobs);
  const beatTexts = beatTextById(run.script);
  const dialogueBeats = dialogueBeatIds(run.script);
  const saveDelivery = (jobId: string, tag: string) =>
    saveRc3DialogueDelivery(projectId, run.id, direction.id, storyboard.id, plan.id, jobId, tag);

  // Audit P0.1: when the voice provider is not ready, Generate is refused before anything is
  // paid; the PD may then choose a silent draft, which is recorded on the plan and the cut.
  const [audioBlocked, setAudioBlocked] = useState<string | null>(null);
  // Handoff P0 (paid): what Generate's chain makes, as rc3 create_rc3_clip_job queues it: this shot, then every later
  // shot with no clip or a failed one, skipping shots whose input changed. The paid dialog shows this number.
  const unmade = (id: string) => {
    const clip = clipByShot.get(id);
    return (!clip || clip.status === "failed") && !changedShots.has(id) && !waits(id);
  };
  const chainShots = (from: string): string[] => {
    const start = shotIds.indexOf(from);
    return start < 0 ? [from] : [from, ...shotIds.slice(start + 1).filter(unmade)];
  };
  // What those clips may cost, from the server's rates: the same figure the clip's own button shows.
  const speaks = (shotIdsOfJob: string[]) =>
    shotIdsOfJob.some((id) =>
      direction.direction?.shots
        .find((shot) => shot.shot_id === id)
        ?.primary_beat_ids.some((beatId) => dialogueBeats.has(beatId))
    );
  const estimateFor = (ids: string[]) =>
    sumEstimates(
      ids.map((id) => {
        const job = jobs.find((j) => j.shot_ids[0] === id);
        return job ? makeAgainEstimate(planConfig?.clipCost, job.request_duration_sec, speaks(job.shot_ids)) : null;
      })
    );
  const withEstimate = (estimate: { low: number; high: number } | null) =>
    estimate ? { estimate: { low: estimate.low, high: estimate.high } } : {};
  const unmadeShots = shotIds.filter(unmade);
  // "Not now" in the confirmation is the person's own choice: nothing went wrong, so nothing is said in red.
  const showRefusal = (response: { success: boolean; error?: string; notReady?: Rc3NotReadyShot[] }, shotId?: string) => {
    if (response.success || response.notReady?.length || saidNotNow(response.error)) return;
    const text = actionFailureText(response.error);
    setClipError(shotId ? `${shotLabel(t, shotId)}: ${text}` : text);
  };

  const handleGenerate = async (audioMode?: "silent_draft") => {
    if (!nextShot) return;
    setSubmitting(true);
    setClipError(null);
    const shotId = nextShot;
    const chain = chainShots(nextShot);
    const response = await submitJob(nextShot, true, undefined, {
      ...(audioMode ? { audioMode } : {}),
      chainCount: chain.length,
      ...withEstimate(estimateFor(chain)),
    });
    setSubmitting(false);
    noteRefused(shotId, response.code);
    setAudioBlocked(!response.success && response.code === "AUDIO_PROVIDER_UNAVAILABLE" ? response.error ?? "" : null);
    onNotReady(response.notReady ?? []);
    showRefusal(response);
  };

  // Stop: cancel the clip job(s) in flight. The chain ends with the cancelled job, and the
  // backend marks the shots still queued failed (they restart with Generate). The Seedance task
  // already submitted keeps running on their side; only the next shots are saved.
  const handleStop = async () => {
    setStopping(true);
    setClipError(null);
    const inFlight = clips.filter((clip) => clipInFlight(clip) && clip.jobId);
    const results = await Promise.all(inFlight.map((clip) => cancelJob(clip.jobId as string)));
    const failed = results.find((result) => !result.success);
    if (failed) {
      setClipError(`${t("rc3_video_stop_failed")}: ${actionFailureText(failed.error)}`);
      setStopping(false);
    }
  };

  useEffect(() => {
    if (!anyInFlight) setStopping(false);
  }, [anyInFlight]);

  const handlePickDraw = (shotId: string, videoKey: string | null) =>
    markRc3ClipDraw(projectId, run.id, direction.id, storyboard.id, plan.id, shotId, videoKey);

  const handleRedo = async (shotId: string) => {
    setClipError(null);
    const estimate = estimateFor([shotId]);
    const response = estimate
      ? await submitJob(shotId, false, undefined, withEstimate(estimate))
      : await submitJob(shotId, false);
    noteRefused(shotId, response.code);
    onNotReady(response.notReady ?? []);
    showRefusal(response, shotId);
  };

  // CC-13 (owner 2026-12-16): the owner listened to a clip that keeps the voice made with the video; the server checks
  // they may decide and records who and when.
  const handleVoiceChecked = async (shotId: string, videoKey: string) => {
    if (!approver) return;
    setClipError(null);
    try {
      await markRc3ClipVoiceChecked(projectId, run.id, direction.id, storyboard.id, plan.id, shotId, videoKey, approver);
    } catch (error) {
      console.warn("[rc3 video] the voice check could not be saved", error);
      setClipError(`${shotLabel(t, shotId)}: ${actionFailureText(error)}`);
    }
  };

  // Audio V5: the line again, onto the clip's own render; no Seedance call.
  const handleRevoice = async (shotId: string) => {
    setClipError(null);
    const reason = { reason: "re-voiced by the PD" };
    const clip = clipByShot.get(shotId);
    const lengthSec = clip?.durationSec ?? jobs.find((job) => job.shot_ids[0] === shotId)?.request_duration_sec ?? 0;
    const usd = revoiceEstimate(planConfig?.clipCost, lengthSec, clip?.lipsyncDelivery?.spoken);
    const response = usd !== null
      ? await submitJob(shotId, false, reason, withEstimate({ low: usd, high: usd }))
      : await submitJob(shotId, false, reason);
    onNotReady(response.notReady ?? []);
    showRefusal(response, shotId);
  };

  // Play-in-order: the current clips of the plan, in direction order, in one player (R8).
  const playable = () =>
    shotIds
      .map((id) => {
        const clip = clipByShot.get(id);
        const frame = frames.find((f) => f.shotId === id);
        return clip && clip.status === "done" && clip.videoUrl && frame && clipCurrent(clip, frame)
          ? clip
          : null;
      })
      .filter((clip): clip is Rc3Clip => clip !== null);

  const handlePlayAll = () => {
    const list = playable();
    setPlaylist(list);
    setPlayIndex(0);
  };

  const handleEnded = () => {
    if (!playlist) return;
    if (playIndex + 1 < playlist.length) setPlayIndex(playIndex + 1);
  };

  useEffect(() => {
    // Autoplay the next clip once the source has switched.
    if (playlist && playIndex > 0) void playerRef.current?.play?.()?.catch?.(() => undefined);
  }, [playlist, playIndex]);

  const labels = entityLabels(
    ((run.storyPack as { entities?: StoryEntity[] } | null)?.entities) ?? [],
    (token) => variantWord(t, token)
  );
  const generation = plan.generation;
  const total = plan.totalSec;
  const target = plan.targetSec;

  const nameOf = (id: string) => labels[id] ?? spellId(id);

  // What each clip needs, for the grid badges and the counts (display only).
  const clipState = (shotId: string): ClipState => {
    const clip = clipByShot.get(shotId);
    if (!clip) return "waiting";
    if (clipInFlight(clip)) return "busy";
    if (clip.status === "failed") return "failed";
    if (clip.status !== "done") return "waiting";
    const frame = frames.find((f) => f.shotId === shotId);
    const stale = Boolean(
      clip.videoUrl &&
        frame &&
        // #1026 S6 (merge of origin/sandbox): the clip's storyboard digest is not compared, as in ShotRow.
        !(isRc3FrameApproved(frame, storyboard, assetSources, sceneTexts) && clip.frameImageKey === frame.imageKey)
    );
    const olderPrompt = Boolean(clip.videoUrl && !isRc3ClipPromptCurrent(clip, plan));
    return stale || olderPrompt || !isRc3ChainCurrent(clip, clips) ? "review" : "done";
  };
  const counts = shotIds.reduce(
    (acc, id) => {
      acc[clipState(id)] += 1;
      return acc;
    },
    { done: 0, review: 0, failed: 0, busy: 0, waiting: 0 } as Record<ClipState, number>
  );
  const firstOpen = shotIds.find((id) => clipState(id) !== "done") ?? shotIds[0];
  const activeShotId = openShotId && shotIds.includes(openShotId) ? openShotId : (firstOpen ?? null);
  const CLIP_BADGE: Record<ClipState, { icon: typeof CheckCircle; className: string; tone: StatusTone; key: TranslationKey }> = {
    done: { icon: CheckCircle, className: "bg-status-completed text-white", tone: "ready", key: "rc3_video_state_done" },
    review: { icon: AlertCircle, className: "bg-status-draft text-canvas", tone: "blocked", key: "rc3_video_state_review" },
    failed: { icon: XCircle, className: "bg-status-failed text-white", tone: "failed", key: "rc3_video_state_failed" },
    busy: { icon: Loader2, className: "bg-brand text-white", tone: "running", key: "rc3_video_state_busy" },
    waiting: { icon: Clock, className: "bg-surface-overlay text-ink-muted", tone: "neutral", key: "rc3_video_state_waiting" },
  };
  const progress = overallClipProgress(counts, jobs.length);
  // "2 clips could not be made", clicked anywhere in the studio, opens the first such clip here.
  useFixReveal((id) => {
    const at = (state: ClipState) => shotIds.find((shotId) => clipState(shotId) === state);
    if (!id.startsWith("clip:")) return;
    const shotId = id === "clip:failed" ? at("failed") : id === "clip:changed" ? at("review") : firstOpen;
    if (!shotId) return false;
    setOpenShotId(shotId);
  });
  // Nothing here asks for an action: the results fold to one line and the clips come first.
  const reviewIsQuiet = !plan.error && plan.planChecks.length === 0 && plan.status !== "review" && (plan.planWarnings?.length ?? 0) === 0;
  const metaLabel = "text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle";

  return (
    <div className="space-y-5" data-testid="video-plan-detail">
      {/* Slice 6: clips and finished videos made from approved details that changed since; only while the switch is on. */}
      <FactSyncPanel
        enabled={factSync}
        projectId={projectId}
        runId={run.id}
        directionId={direction.id}
        storyboardId={storyboard.id}
        planId={plan.id}
        layers={PLAN_SYNC_LAYERS}
        refresh={clips.map((clip) => `${clip.shotId}:${clip.videoKey ?? ""}:${clip.chosenVideoKey ?? ""}`).join(",")}
        testId="plan-fact-sync"
      />
      {/* Where the plan stands, what it costs, and the main actions */}
      <section className="space-y-4 rounded-3xl border border-line bg-surface-raised/30 p-5 shadow-card">
        <div className="flex flex-wrap items-center gap-2.5">
          <StatusPill tone={STATUS_TONES[plan.status]}>{t(STATUS_KEYS[plan.status])}</StatusPill>
          {plan.autoStart?.approvedBy && (
            <span className="text-xs text-ink-muted" data-testid="plan-auto-started">
              {interpolate(t("rc3_auto_started_by"), { name: plan.autoStart.approvedBy.name })}
            </span>
          )}
          {!current && (
            <span className="rounded-full px-2.5 py-1 text-xs font-semibold bg-status-draft/15 text-status-draft" data-testid="plan-stale">
              {t("rc3_video_plan_stale")}
            </span>
          )}
          {jobs.length > 0 && (
            <span className="flex flex-wrap items-center gap-1.5">
              <span className="rounded-full border border-line bg-white/[0.04] px-2.5 py-1 text-xs font-medium tabular-nums text-ink-muted">
                {interpolate(t("rc3_video_count_total"), { n: String(jobs.length) })}
              </span>
              {(["done", "review", "failed", "busy"] as const).map((state) =>
                counts[state] > 0 ? (
                  <span key={state} className="inline-flex items-center gap-1.5 rounded-full border border-line bg-white/[0.04] px-2.5 py-1 text-xs font-medium tabular-nums text-ink-muted">
                    <StatusDot tone={CLIP_BADGE[state].tone} className="animate-none" />
                    {interpolate(t(`rc3_video_count_${state}` as TranslationKey), { n: String(counts[state]) })}
                  </span>
                ) : null
              )}
            </span>
          )}
          {generation && plan.status === "ready" && (
            <div className="ml-auto flex flex-wrap items-center gap-2">
              {plan.audioMode === "silent_draft" && (
                <span className="rounded-full px-2.5 py-1 text-xs font-semibold bg-status-draft/15 text-status-draft" data-testid="plan-silent-draft">
                  {t("rc3_video_silent_draft_badge")}
                </span>
              )}
              {clipError && <span className="text-sm text-status-failed">{clipError}</span>}
              {clipsState === "error" && (
                <span role="alert" className="text-sm text-status-failed" data-testid="clips-unreadable">
                  {t("rc3_read_failed")}
                </span>
              )}
              <Button variant="outline" className="gap-2" onClick={handlePlayAll}>
                <Play className="h-4 w-4" />
                {t("rc3_video_play_all")}
              </Button>
              {anyInFlight && (
                <Button variant="outline" className="gap-2" onClick={handleStop} disabled={stopping}>
                  <Square className="h-4 w-4" />
                  {t("rc3_video_stop")}
                </Button>
              )}
              <Button className="gap-2" onClick={() => handleGenerate()} disabled={!canGenerate}>
                {submitting || anyInFlight ? <Loader2 className="h-4 w-4 animate-spin" /> : <Film className="h-4 w-4" />}
                {submitting || anyInFlight ? t("rc3_video_generating") : t("rc3_video_generate")}
              </Button>
              {clipsState === "ready" && shotIds.length > 0 && (
                <span className="text-sm text-ink-muted" data-testid="render-count">
                  {interpolate(t("rc3_video_render_count"), { count: toRenderCount, kept: keptCount })}
                </span>
              )}
            </div>
          )}
        </div>

        {waitingCount > 0 && (
          <p className="text-sm text-status-draft" data-testid="clips-waiting">
            {interpolate(t("rc4_clip_waits_count"), { n: waitingCount })}
          </p>
        )}

        {jobs.length > 0 && (
          <div className="space-y-2" data-testid="video-overall-progress">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <span className={metaLabel}>{t("rc3_video_progress")}</span>
              <span className="flex items-baseline gap-2 tabular-nums">
                <span className="text-sm font-semibold text-ink">{progress.percent}%</span>
                <span className="text-xs text-ink-muted">
                  {interpolate(t("rc3_video_progress_done"), { done: progress.done, total: progress.total })}
                </span>
              </span>
            </div>
            <div
              role="progressbar"
              aria-label={t("rc3_video_progress")}
              aria-valuenow={progress.percent}
              aria-valuemin={0}
              aria-valuemax={100}
              className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.06]"
            >
              <div
                className={cn("h-full rounded-full transition-[width]", progress.percent === 100 ? "bg-status-completed" : "bg-brand-gradient")}
                style={{ width: `${progress.percent}%` }}
              />
            </div>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-x-10 gap-y-2.5">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <div className={metaLabel}>{t("rc3_video_cost")}</div>
            <div className="text-sm text-ink-muted">
              {t("rc3_video_cap")}: <span className="font-mono text-xs text-ink">${plan.budgetUsd.toFixed(2)}</span>{" "}
              · {t("rc3_video_spent")}: <span className="font-mono text-xs text-ink">${spent.toFixed(2)}</span>
            </div>
            {/* Handoff P1-6: what the plan's clips are estimated at against the budget (text: the page keeps one bar). */}
            {plannedClipsUsd !== null && (
              <p
                className={cn("text-xs leading-relaxed", plannedClipsUsd > plan.budgetUsd ? "text-status-draft" : "text-ink-subtle")}
                data-testid="video-planned-cost"
              >
                {interpolate(
                  t(plannedClipsUsd > plan.budgetUsd ? "rc3_video_planned_over" : "rc3_video_planned"),
                  { amount: formatUsd(plannedClipsUsd), cap: formatUsd(plan.budgetUsd) }
                )}
              </p>
            )}
            {plan.status === "ready" && (
              <PlanCostLimit
                budgetUsd={plan.budgetUsd}
                spentUsd={spent}
                remaining={{ count: unmadeShots.length, usd: estimateFor(unmadeShots)?.low ?? null }}
                onSave={(budgetUsd) => saveRc3PlanBudget(projectId, run.id, direction.id, storyboard.id, plan.id, budgetUsd)}
              />
            )}
          </div>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <div className={metaLabel}>{t("rc3_video_length")}</div>
            {total != null ? (
              <div className="text-sm text-ink-muted">
                {t("rc3_video_total")}: <span className="font-mono text-xs text-ink">{total}s</span>
                {target != null && (
                  <span className="text-xs text-ink-subtle">
                    {" "}
                    ({t("rc3_video_target")} {target}s)
                  </span>
                )}
              </div>
            ) : (
              <div className="text-sm text-ink-subtle">—</div>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <div className={metaLabel}>{t("rc3_video_aspect")}</div>
            <div className="text-sm text-ink-muted">
              <span className="font-mono text-xs text-ink">{plan.aspectRatio}</span>
              {plan.frameAspectRatio && <span className="font-mono text-xs"> ({plan.frameAspectRatio})</span>}
            </div>
          </div>
        </div>
      </section>

      {audioBlocked !== null && (
        <div
          className="flex flex-wrap items-center gap-3 rounded-2xl border border-status-draft/30 bg-status-draft/10 p-4 text-sm text-status-draft"
          data-testid="clip-audio-blocked"
        >
          <span className="min-w-0 flex-1">{t("rc3_video_audio_blocked_hint")}</span>
          <Button
            variant="outline"
            onClick={() => handleGenerate("silent_draft")}
            disabled={submitting}
            data-testid="clip-generate-silent-draft"
          >
            {t("rc3_video_generate_silent_draft")}
          </Button>
        </div>
      )}

      {playlist && (
        <section className="space-y-3 rounded-3xl border border-line bg-black/40 p-4 shadow-card" data-testid="video-player">
          {playlist.length === 0 ? (
            <p className="text-sm text-ink-subtle">{t("rc3_video_play_none")}</p>
          ) : (
            <>
              <div className="flex items-center gap-3 text-sm text-ink">
                <span className="font-semibold">{t("rc3_video_now_playing")}:</span>
                <span className="font-mono" data-testid="video-now-playing">{playlist[playIndex].shotId}</span>
                <span className="text-xs text-ink-subtle">
                  {playIndex + 1} / {playlist.length}
                </span>
              </div>
              <video
                ref={playerRef}
                key={playlist[playIndex].shotId}
                src={playlist[playIndex].videoUrl ?? undefined}
                controls
                autoPlay
                onEnded={handleEnded}
                className="aspect-video max-h-[70vh] w-full rounded-2xl bg-black"
                data-testid="video-player-element"
              />
            </>
          )}
          <Button variant="outline" size="sm" className="gap-2" onClick={() => setPlaylist(null)}>
            <X className="h-4 w-4" />
            {t("rc3_video_play_close")}
          </Button>
        </section>
      )}

      <DialogueFitPanel
        plan={plan}
        run={run}
        direction={direction}
        onShortenLine={onShortenLine}
        speakerVoices={speakerVoices}
        onChangeVoice={onChangeVoice}
      />

      {/* Review: problems, warnings, waivers and the way past a review */}
      <ReviewPanel
        title={t("rc3_ws_checks")}
        icon={ShieldCheck}
        quiet={reviewIsQuiet}
        aside={
          !reviewIsQuiet ? undefined : plan.issues.length > 0 ? (
            <span className="text-[12px] font-medium text-status-draft">{interpolate(t("rc3_review_notes_count"), { n: plan.issues.length })}</span>
          ) : (
            plan.plan && (
              <span className="inline-flex items-center gap-1.5 text-[12px] font-medium text-status-completed">
                <CheckCircle className="size-3.5" aria-hidden />
                {t("rc3_review_clear_short")}
              </span>
            )
          )
        }
      >
        <div className="space-y-4">
          {plan.error && (
            <div className="rounded-xl border border-status-failed/30 bg-status-failed/10 px-3 py-2.5 text-sm text-status-failed">
              <span className="font-semibold" title={[plan.error.stage, plan.error.message].filter(Boolean).join(": ")}>{t("rc3_script_error")}</span>{": "}
              {plan.errorCode === STEP3_CHANGED ? t("rc3_job_refused_step3_changed") : jobFailureText(plan.error.message)}
            </div>
          )}
          {plan.plan &&
            (plan.planChecks.length > 0 ? (
              <section className="space-y-2">
                <h5 className="text-xs font-semibold uppercase tracking-[0.08em] text-status-failed">{t("rc3_video_checks")}</h5>
                <div className="rounded-xl border border-status-failed/25 bg-status-failed/10 px-3.5 py-2.5 text-sm leading-relaxed text-ink">
                  <p>{interpolate(t("rc3_video_check_errors_plain"), { n: plan.planChecks.length })}</p>
                  <TechnicalDetails label={t("rc3_state_review_details")}>{plan.planChecks.join(" · ")}</TechnicalDetails>
                </div>
              </section>
            ) : (
              <p className="flex items-center gap-2 text-sm font-medium text-status-completed">
                <CheckCircle className="size-4 shrink-0" aria-hidden />
                {t("rc3_video_checks_clean")}
              </p>
            ))}
          {plan.waived.length > 0 && (
            <section className="space-y-1.5 text-sm text-ink-muted">
              <span className="font-semibold">{t("rc3_video_waived")}:</span>{" "}
              <span title={plan.waived.join(", ")}>{t("rc3_video_waived_note")}</span>
            </section>
          )}
          {plan.planWarnings?.includes("SPEECH_DOES_NOT_FIT") && (
            <p className="rounded-xl border border-status-draft/25 bg-status-draft/[0.08] px-3 py-2.5 text-xs text-status-draft" data-testid="plan-speech-too-long">
              {interpolate(t("rc3_video_speech_too_long"), { shots: (plan.speechTooLong ?? []).join(", ") })}
            </p>
          )}
          {plan.planWarnings?.includes("OVER_TARGET") && (
            <p className="rounded-xl border border-status-draft/25 bg-status-draft/[0.08] px-3 py-2.5 text-xs text-status-draft" data-testid="plan-over-target">
              {interpolate(t("rc3_video_over_target"), { total: total ?? 0, target: target ?? 0 })}
            </p>
          )}
          <IssueList title={t("rc3_video_issues")} issues={plan.issues} onOpenShot={setOpenShotId} />
          <ReviewContinue
            kind="video"
            status={plan.status}
            checkErrorCount={plan.planChecks.length}
            hasResult={Boolean(plan.plan && plan.generation)}
            override={plan.reviewOverride}
            projectId={projectId}
            runId={run.id}
            directionId={direction.id}
            storyboardId={storyboard.id}
            planId={plan.id}
            testId="plan-review"
          />
        </div>
      </ReviewPanel>

      {/* Timing, voices and lines */}
      <div className="space-y-4 text-sm text-ink-muted empty:hidden">
        <DurationPlanPanel duration={plan.duration} />
        <VoiceGatePanel projectId={projectId} runId={run.id} gate={plan.voiceGate} />
        {/* Audit P2.2 (UX-13): names, never raw ids; a child and an adult stay apart. */}
        <DialogueRecordPanel
          record={plan.dialogueRecord}
          names={(id) => labels[id] ?? spellId(id)}
          direction={plan.lineDirection}
          onDirect={
            voiceDelivery && plan.status === "ready"
              ? (lineId, value) => saveRc3LineDirection(projectId, run.id, direction.id, storyboard.id, plan.id, lineId, value)
              : undefined
          }
        />
      </div>

      {jobs.length > 0 && (
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 px-1">
            {editable ? <p className="max-w-3xl text-sm text-ink-muted">{t("rc3_video_prompt_intro")}</p> : <span />}
            <Rc3ShowOriginalToggle reading={reading} value={showOriginal} onChange={setShowOriginal} />
          </div>
          {editable && editApi.conflict && (
            <p className="rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-3 text-sm font-medium text-status-draft" role="alert">
              {t("rc3_video_prompt_conflict")}
            </p>
          )}
          <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_32rem]">
            {/* Every clip at a glance */}
            <nav aria-label={t("rc3_video_shots")} className="rounded-3xl border border-line bg-surface-raised/30 p-3 shadow-card">
              <h3 className="flex items-center gap-2 px-2 pb-3 pt-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-ink-subtle">
                <Film aria-hidden className="size-3.5 text-brand-strong" />
                {t("rc3_video_shots")}
              </h3>
              <ul className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 2xl:grid-cols-4">
                {jobs.map((job) => {
                  const shotId = job.shot_ids[0];
                  const frame = frames.find((f) => f.shotId === shotId);
                  const state = clipState(shotId);
                  const badge = CLIP_BADGE[state];
                  const BadgeIcon = badge.icon;
                  const active = shotId === activeShotId;
                  return (
                    <li key={shotId}>
                      <button
                        type="button"
                        aria-pressed={active}
                        aria-label={`${shotLabel(t, shotId)}, ${t(badge.key)}`}
                        title={shotId}
                        onClick={() => {
                          setOpenShotId(shotId);
                          showBelow("clip:open");
                        }}
                        className={cn(
                          "group relative block aspect-video w-full overflow-hidden rounded-2xl border bg-black/50 outline-none transition-[border-color,box-shadow] duration-200 focus-visible:ring-2 focus-visible:ring-brand-strong/60",
                          active ? "border-brand-strong shadow-[0_0_0_2px_rgb(var(--m-brand-strong)/0.45)]" : "border-line hover:border-white/25"
                        )}
                      >
                        {frame?.imageUrl ? (
                          // eslint-disable-next-line @next/next/no-img-element
                          <img src={frame.imageUrl} alt="" loading="lazy" className="h-full w-full object-cover transition-transform duration-500 group-hover:scale-[1.03]" />
                        ) : (
                          <span className="flex h-full items-center justify-center text-ink-subtle">
                            <ImageIcon aria-hidden className="size-6" strokeWidth={1.5} />
                          </span>
                        )}
                        <span aria-hidden className="absolute inset-x-0 bottom-0 flex items-center justify-between bg-gradient-to-t from-black/80 to-transparent px-2 pb-1.5 pt-5 text-[11px] text-white/85">
                          <span className="inline-flex items-center gap-1">
                            <Film className="size-3" />
                            <span data-text={`${job.request_duration_sec}s`} className="font-label before:content-[attr(data-text)]" />
                          </span>
                        </span>
                        <span
                          aria-hidden
                          data-text={shotShortLabel(shotId)}
                          className="absolute left-2 top-2 rounded-md bg-canvas/75 px-1.5 py-0.5 font-label text-[11px] text-white backdrop-blur before:content-[attr(data-text)]"
                        />
                        <span aria-hidden className={cn("absolute right-2 top-2 flex size-6 items-center justify-center rounded-full shadow", badge.className)}>
                          <BadgeIcon className={cn("size-3.5", state === "busy" && "animate-spin")} />
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </nav>

            {/* The open clip. Every clip stays mounted (as before); only the open one is shown. */}
            <FollowColumn from="xl" data-fix-also="clip:open clip:changed clip:failed">
              <ul className="min-w-0">
              {jobs.map((job) => {
                const shotId = job.shot_ids[0];
                return (
                  <ShotRow
                    key={shotId}
                    shotId={shotId}
                    jobId={job.job_id}
                    hasDialogue={speaks(job.shot_ids)}
                    deliveryTag={plan.dialogueDelivery?.[job.job_id] ?? ""}
                    onSaveDelivery={saveDelivery}
                    lengthSec={job.request_duration_sec}
                    referenceIds={job.reference_ids}
                    clip={clipByShot.get(shotId)}
                    joinBeforeKey={clipByShot.get(clipByShot.get(shotId)?.joinCheck?.previousShot ?? "")?.lastFrameKey}
                    beforeChanged={Boolean(clipByShot.get(shotId)?.videoUrl) && !isRc3ChainCurrent(clipByShot.get(shotId) as Rc3Clip, clips)}
                    frame={frames.find((f) => f.shotId === shotId)}
                    storyboard={storyboard}
                    direction={direction}
                    plan={plan}
                    beatTexts={beatTexts}
                    canRedo={clipsState === "ready" && plan.status === "ready" && current && picturesOk && !waits(shotId) && !submitting}
                    waitsFor={waitsFor(shotId)}
                    onGoStoryboard={onGoStoryboard}
                    onRedo={handleRedo}
                    onRevoice={handleRevoice}
                    onPickDraw={handlePickDraw}
                    onVoiceChecked={approver ? handleVoiceChecked : undefined}
                    edit={editable ? editApi : null}
                    reading={reading}
                    showOriginal={showOriginal}
                    hidden={shotId !== activeShotId}
                    nameOf={nameOf}
                    inputCauses={inputCauses[shotId] ?? []}
                    assetSources={assetSources}
                    voiceProfiles={voiceProfiles}
                    sceneTexts={sceneTexts}
                    speakerVoices={speakerVoices}
                  />
                );
              })}
            </ul>
            </FollowColumn>
          </div>

          {((editable && plan.edited) || (plan.edits?.length ?? 0) > 0) && (
            <Panel title={t("rc3_direction_edits_title")} icon={PencilLine}>
              <div className="space-y-3">
                {editable && plan.edited && (
                  <div className="flex flex-wrap items-center gap-2">
                    {confirmingReset ? (
                      <>
                        <span className="text-sm text-ink-muted">{t("rc3_video_prompt_reset_all_confirm")}</span>
                        <Button
                          size="sm"
                          onClick={async () => {
                            const result = await editApi.reset();
                            if (result.success) setConfirmingReset(false);
                          }}
                          disabled={editApi.pending}
                        >
                          {t("rc3_video_prompt_reset_all_yes")}
                        </Button>
                        <Button variant="outline" size="sm" onClick={() => setConfirmingReset(false)}>
                          {t("rc3_video_prompt_cancel")}
                        </Button>
                      </>
                    ) : (
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => {
                          editApi.clearError();
                          setConfirmingReset(true);
                        }}
                        disabled={editApi.pending}
                      >
                        {t("rc3_video_prompt_reset_all")}
                      </Button>
                    )}
                    <PromptEditErrors edit={editApi} shotId={null} />
                  </div>
                )}
                {(plan.edits?.length ?? 0) > 0 && <PromptEditLog edits={plan.edits ?? []} />}
              </div>
            </Panel>
          )}
        </section>
      )}

      {(plan.calls.length > 0 || plan.model) && (
        <Disclosure title={t("rc3_script_calls")} icon={Cpu}>
          {plan.model && (
            <p className="border-b border-line px-5 py-3 text-xs text-ink-subtle">
              {t("rc3_script_model")}: <span className="font-mono text-ink-muted">{plan.model.provider} / {plan.model.model}</span>
            </p>
          )}
          <ul className="divide-y divide-line text-sm text-ink-muted">
            {plan.calls.map((call) => {
              const url = rc3CallUrl(call.s3Key);
              return (
                <li key={call.s3Key} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-3">
                  <span className="text-ink">{t("rc3_video_call")}</span>
                  <span className="font-mono text-xs">{call.promptVersion}</span>
                  <span className="font-mono text-xs">{(call.latencyMs / 1000).toFixed(1)}s</span>
                  {call.usage && <span className="font-mono text-xs">{call.usage.totalTokens} tok</span>}
                  {call.status === "failed" && (
                    <span className="text-xs font-semibold text-status-failed">{t("rc3_script_call_failed")}</span>
                  )}
                  {url && (
                    <a href={url} target="_blank" rel="noreferrer" className="ml-auto inline-flex items-center gap-1 text-xs text-brand-strong underline-offset-4 hover:underline">
                      {t("rc3_script_call_open")}
                      <ExternalLink className="size-3" aria-hidden />
                    </a>
                  )}
                </li>
              );
            })}
          </ul>
        </Disclosure>
      )}
    </div>
  );
}

interface VideoSectionProps {
  projectId: string;
  run: Rc3Run;
  direction: Rc3Direction;
  storyboard: Rc3Storyboard;
  /** The storyboard's frame docs; the section shows once every one is approved. */
  frames: Rc3Frame[];
  /** The plan the PD picked earlier (#1017 D2); the newest plan when null or no longer there. */
  selectedPlanId?: string | null;
  /** Called when the PD clicks a plan button or a new plan starts, so later steps can use it. */
  onSelectPlan?: (planId: string) => void;
  /** Owner decision R3: the project's series, where its Voice Bible lives (else the project's own). */
  seriesId?: string | null;
  /** #1030 R8: open this dialogue beat in the script step's beat editor. */
  onShortenLine?: (beatId: string) => void;
  /** #1033: each speaker's voice now. The clip currency rule and the voice line need it. */
  speakerVoices?: Rc3SpeakerVoices | null;
  /** #1033 D12: open this character's row on the Sheets step. */
  onChangeVoice?: (variantId: string) => void;
  /**
   * CC-13 (owner 2026-12-16): the session user, who may mark a clip's voice checked; null or absent hides it. #1120: also
   * written as the approver of frames accepted from a refusal.
   */
  approver?: { id: string; name: string } | null;
  /** #1120: the way to the Storyboard step, from a refusal; none where the page is already on it. */
  onGoStoryboard?: () => void;
}

/**
 * RC3 Video (#983): builds the generation plan on an approved storyboard under a hard cost
 * cap, runs 06, and generates one silent Seedance clip per shot. The section stays hidden
 * until every frame is approved (or a plan already exists). The backend refuses
 * independently; nothing here writes Firestore.
 */
export function VideoSection({
  projectId,
  run,
  direction,
  storyboard,
  frames,
  selectedPlanId = null,
  onSelectPlan,
  seriesId = null,
  onShortenLine,
  speakerVoices,
  onChangeVoice,
  approver = null,
  onGoStoryboard,
}: VideoSectionProps) {
  const { t } = useLanguage();
  const config = useRc3Config();
  const [plans, setPlans] = useState<Rc3VideoPlan[]>([]);
  // Whether `plans` is the answer: before it, an empty list is not "none", and building one could pay twice.
  const [readState, setReadState] = useState<ReadState>("loading");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [capText, setCapText] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [jobError, setJobError] = useState<string | null>(null);
  // #1120: the shots the last video plan or clip was refused for.
  const [notReady, setNotReady] = useState<Rc3NotReadyShot[]>([]);

  useEffect(() => {
    setPlans([]);
    setReadState("loading");
    setSelectedId(null);
    return subscribeToRc3VideoPlans(
      projectId,
      run.id,
      direction.id,
      storyboard.id,
      (read, answered) => {
        setPlans(read);
        if (answered !== false) setReadState("ready");
      },
      () => setReadState("error")
    );
  }, [projectId, run.id, direction.id, storyboard.id]);

  const handleJobUpdate = useCallback((update: Rc3VideoRequestJobUpdate) => {
    if (update.status === "failed" || update.status === "cancelled") {
      setJobError(jobFailureText(update.error ?? update.status));
    }
  }, []);

  const { submitJob, cancelJob, pendingCompletedUpdates, clearPendingUpdates } = useRc3VideoRequestOrchestrator({
    projectId,
    runId: run.id,
    directionId: direction.id,
    storyboardId: storyboard.id,
    onJobUpdate: handleJobUpdate,
  });

  // Jobs that finished while this page was closed: apply once, then clear.
  useEffect(() => {
    if (pendingCompletedUpdates.length === 0) return;
    pendingCompletedUpdates.forEach(handleJobUpdate);
    clearPendingUpdates();
  }, [pendingCompletedUpdates, handleJobUpdate, clearPendingUpdates]);

  const approved = isRc3StoryboardApproved(
    storyboard,
    frames,
    undefined,
    rc3SceneTextsForRun(run, direction.direction)
  );
  if (!approved && plans.length === 0) {
    // Stage 6: only reached with some pictures ready; planning still needs every one, so the page says so.
    if (!config?.clipFromApproved || readState !== "ready") return null;
    return (
      <div
        className="flex flex-wrap items-center gap-3 rounded-2xl border border-status-draft/30 bg-status-draft/10 p-4 text-sm text-ink"
        data-testid="video-plan-needs-pictures"
      >
        <span className="min-w-0 flex-1">{t("rc4_clip_plan_needs_all")}</span>
        {onGoStoryboard && (
          <Button variant="outline" size="sm" onClick={onGoStoryboard}>
            {t("rc4_clip_waits_go")}
          </Button>
        )}
      </div>
    );
  }

  const selected =
    plans.find((plan) => plan.id === selectedId) ??
    plans.find((plan) => plan.id === selectedPlanId) ??
    plans[0] ??
    null;
  const running = selected?.status === "running";
  const cap = Number(capText);
  const capValid = Number.isFinite(cap) && cap > 0;
  const canBuild = readState === "ready" && approved && capValid && !submitting && !plans.some((plan) => plan.status === "running");

  const handleBuild = async () => {
    setSubmitting(true);
    setSubmitError(null);
    setJobError(null);
    setNotReady([]);
    const response = await submitJob(cap);
    setSubmitting(false);
    if (!response.success) {
      // #1120: a refusal that lists its shots is shown shot by shot, in sentences.
      if (response.notReady?.length) setNotReady(response.notReady);
      else if (!saidNotNow(response.error)) setSubmitError(actionFailureText(response.error));
      return;
    }
    if (response.jobId) {
      setSelectedId(response.jobId);
      onSelectPlan?.(response.jobId);
    }
  };

  return (
    <section className="space-y-5" data-testid="video-section">
      <ToolbarRow>
        <div className="flex min-w-0 flex-wrap items-center gap-2.5">
          <h4 className="text-small font-medium text-ink-muted">{t("rc3_video_title")}</h4>
          {plans.length > 0 && (
            <div role="group" aria-label={t("rc3_video_list")} className="flex flex-wrap gap-1.5">
              {plans.map((plan, index) => {
                const active = plan.id === selected?.id;
                return (
                  <button
                    key={plan.id}
                    type="button"
                    aria-pressed={active}
                    onClick={() => {
                      setSelectedId(plan.id);
                      onSelectPlan?.(plan.id);
                    }}
                    className={cn(
                      "inline-flex h-8 items-center gap-1.5 rounded-full border px-3 font-mono text-xs outline-none transition-colors focus-visible:ring-2 focus-visible:ring-brand-strong/60",
                      active ? "border-transparent bg-brand text-white" : "border-line-strong bg-white/[0.03] text-ink-muted hover:text-ink"
                    )}
                  >
                    <StatusDot tone={STATUS_TONES[plan.status]} className={active ? "bg-white" : undefined} />
                    #{plans.length - index}
                  </button>
                );
              })}
            </div>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {/* Handoff §5 Step 6: never a silently disabled Plan button; an empty limit says what is needed. */}
          {approved && !capValid && (
            <span
              id="video-cap-reason"
              role="status"
              // With a plan already there it is only a hint: said to the field itself, not a line of the toolbar.
              className={cn("text-sm", plans.length === 0 ? "text-status-draft" : "sr-only")}
              data-testid="video-cap-reason"
            >
              {/* With a plan already there, a second one is optional: a hint, not a warning. */}
              {t(plans.length === 0 ? "rc3_video_cap_required" : "rc3_video_cap_required_again")}
            </span>
          )}
          {submitError && <span className="text-sm text-status-failed">{submitError}</span>}
          {jobError && (
            <span className="text-sm text-status-failed">
              {t("rc3_script_job_failed")}: {jobError}
            </span>
          )}
          <label className="flex items-center gap-2.5 text-small">
            <span className="font-medium text-ink-muted">{t("rc3_video_cap_label")}</span>
            <Input
              type="number"
              min="0"
              step="0.5"
              value={capText}
              onChange={(event) => setCapText(event.target.value)}
              wrapperClassName="w-24"
              className="h-9 rounded-lg px-3 text-small tabular-nums [color-scheme:dark]"
              data-testid="video-cap-input"
              data-fix-id="video-cap"
              aria-invalid={approved && !capValid && (plans.length === 0 || capText !== "") ? true : undefined}
              aria-describedby={approved && !capValid ? "video-cap-reason" : undefined}
            />
          </label>
          {running && selected && (
            <Button variant="outline" onClick={() => cancelJob(selected.jobId)}>
              {t("rc3_video_cancel")}
            </Button>
          )}
          <Button variant={plans.length === 0 ? "default" : "outline"} className="gap-2" onClick={handleBuild} disabled={!canBuild}>
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle className="h-4 w-4" />}
            {submitting ? t("rc3_video_building") : t("rc3_video_build")}
          </Button>
        </div>
      </ToolbarRow>

      {notReady.length > 0 && (
        <FramesNeedLook
          projectId={projectId}
          runId={run.id}
          directionId={direction.id}
          storyboardId={storyboard.id}
          approverName={approver?.name ?? null}
          frames={frames}
          notReady={notReady}
          onChange={setNotReady}
          onGoStoryboard={onGoStoryboard}
        />
      )}

      {(plans.length === 0 || readState === "error") && <ReadStateBox state={readState} loadingKey="rc3_video_loading" />}
      {plans.length === 0 ? (
        readState === "ready" && (
          <div className="flex min-h-[14rem] flex-col items-center justify-center gap-3 rounded-3xl border border-dashed border-line-strong bg-white/[0.015] px-6 py-10 text-center">
            <span aria-hidden className="flex size-12 items-center justify-center rounded-2xl bg-brand/15 text-brand-strong [&_svg]:size-5">
              <Film />
            </span>
            <p className="max-w-sm text-sm text-ink-muted">{t("rc3_video_none")}</p>
          </div>
        )
      ) : (
        selected && (
          <PlanDetail
            key={selected.id}
            projectId={projectId}
            run={run}
            direction={direction}
            storyboard={storyboard}
            frames={frames}
            plan={selected}
            approved={approved}
            seriesId={seriesId}
            onShortenLine={onShortenLine}
            speakerVoices={speakerVoices}
            onChangeVoice={onChangeVoice}
            approver={approver}
            onGoStoryboard={onGoStoryboard}
            onNotReady={setNotReady}
          />
        )
      )}
    </section>
  );
}
