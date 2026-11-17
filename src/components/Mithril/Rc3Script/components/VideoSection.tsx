"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Rc3Progress } from "./Rc3Progress";
import { variantWord } from "./variantWord";
import { useRc3Config } from "@/lib/rc3/useRc3Config";
import { entityLabels, spellId, type StoryEntity } from "../utils/entityLabels";
import { DurationPlanPanel } from "./DurationPlanPanel";
import { VoiceGatePanel } from "./VoiceGatePanel";
import { CheckCircle, Film, Loader2, Play, RefreshCw, Square, X } from "lucide-react";
import { Button } from "@/components/shadcnUI/Button";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { isRc3RevoiceEnabled } from "@/lib/rc3/rc3Audio";
import { AudioQaLine } from "./AudioQaLine";
import { DialogueRecordPanel } from "./DialogueRecordPanel";
import type { TranslationKey } from "@/lib/i18n";
import {
  isRc3ClipCurrent,
  isRc3ClipPromptCurrent,
  isRc3FrameApproved,
  isRc3StoryboardApproved,
  isRc3VideoPlanCurrent,
  markRc3ClipDraw,
  rc3ChosenDraw,
  rc3CurrentPrompt,
  saveRc3DialogueDelivery,
  saveRc3LineDirection,
  subscribeToRc3Clips,
  subscribeToRc3VideoPlans,
} from "../../services/firestore/rc3Runs";
import type {
  Rc3Clip,
  Rc3ClipChecks,
  Rc3ClipStatus,
  Rc3Direction,
  Rc3Frame,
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
import { DeliveryTagEditor, LipsyncBadgeView } from "../../shared/LipsyncControls";
import { Rc3LanguageFlag, Rc3ReadingText, Rc3ShowOriginalToggle } from "./Rc3Reading";
import { rc3CallUrl } from "../utils/brief";
import { beatTextById, dialogueBeatIds, sheetImageUrl } from "../utils/direction";
import { isRc3PlanPromptEditable, lipsyncBadge, promptDiffersFromModel } from "../utils/video";
import {
  ClipPromptEditor,
  ClipPromptOriginal,
  PromptEditErrors,
  PromptEditLog,
  type Rc3PromptEditApi,
} from "./ClipPromptEditor";
import { ReviewContinue } from "./ReviewContinue";
import { VisualQaLine } from "./VisualQaLine";

const STATUS_KEYS: Record<Rc3VideoPlanStatus, TranslationKey> = {
  running: "rc3_video_status_running",
  blocked: "rc3_video_status_blocked",
  review: "rc3_video_status_review",
  failed: "rc3_video_status_failed",
  ready: "rc3_video_status_ready",
};

const STATUS_STYLES: Record<Rc3VideoPlanStatus, string> = {
  running: "bg-blue-100 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300",
  blocked: "bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300",
  review: "bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300",
  failed: "bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300",
  ready: "bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300",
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
  if (lines.length === 0) {
    return (
      <p className="text-xs text-gray-500 dark:text-gray-400" data-testid={`clip-checks-${shotId}`}>
        {interpolate(t("rc3_video_check_ok"), { value: similarity })}
      </p>
    );
  }
  return (
    <ul
      className="list-disc rounded border border-amber-200 bg-amber-50 py-1 pl-6 pr-3 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200"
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

function clipErrorText(clip: Rc3Clip | undefined): string | null {
  if (!clip?.error) return null;
  return typeof clip.error === "string" ? clip.error : clip.error.message;
}

/** Recorded cost of the plan's clips, redo history included (same sum the backend caps on). */
function spentUsd(clips: Rc3Clip[]): number {
  return clips.reduce(
    (sum, clip) => sum + (clip.costUsd ?? 0) + clip.history.reduce((h, entry) => h + (entry.costUsd ?? 0), 0),
    0
  );
}

function IssueList({ title, issues }: { title: string; issues: Rc3Issue[] }) {
  if (issues.length === 0) return null;
  return (
    <section className="space-y-1">
      <h5 className="text-sm font-bold text-amber-700 dark:text-amber-300">{title}</h5>
      <ul className="space-y-1 text-sm text-gray-700 dark:text-gray-300">
        {issues.map((issue, index) => (
          <li key={`${issue.code}-${index}`} className="rounded border border-amber-200 bg-amber-50 px-3 py-2 dark:border-amber-900 dark:bg-amber-950/30">
            <span className="font-mono text-xs font-bold">{issue.code}</span>{" "}
            <span className="font-mono text-xs text-gray-500">{issue.path}</span>{" "}
            <span className="font-mono text-xs text-gray-500">{issue.repair_owner}</span>
            <div>{issue.message}</div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function formatDrawnAt(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleString();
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
    <li key={key} className="space-y-1 rounded border border-gray-200 p-2 dark:border-gray-700" data-testid={`draw-${key}`}>
      <div className="flex flex-wrap items-center gap-2 text-xs text-gray-600 dark:text-gray-400">
        {label && <span className="font-bold">{label}</span>}
        <span>{formatDrawnAt(entry.drawnAt)}</span>
        {entry.costUsd != null && <span className="font-mono">${entry.costUsd.toFixed(2)}</span>}
        {entry.videoKey === used ? (
          <span
            className="rounded bg-green-100 px-2 py-0.5 font-bold text-green-800 dark:bg-green-900/40 dark:text-green-300"
            data-testid={`draw-used-${key}`}
          >
            {t("rc3_video_draw_used")}
          </span>
        ) : (
          <Button
            variant="outline"
            className="h-auto px-2 py-0.5 text-xs"
            onClick={() => pick(pickKey)}
            disabled={saving}
            data-testid={`draw-use-${key}`}
          >
            {t("rc3_video_draw_use")}
          </Button>
        )}
      </div>
      {entry.videoUrl && <video src={entry.videoUrl} controls preload="none" className="max-h-48 w-full rounded bg-black" />}
    </li>
  );

  return (
    <details className="space-y-2" data-testid={`draws-${clip.shotId}`}>
      <summary className="cursor-pointer text-xs text-gray-500">
        {interpolate(t("rc3_video_history"), { n: String(earlier.length) })}
      </summary>
      <ul className="space-y-2">
        {clip.videoKey && row("current", t("rc3_video_draw_current"), clip, null)}
        {earlier.map((entry) =>
          row(entry.videoKey as string, "", entry, entry.videoKey)
        )}
      </ul>
      {failed && <p className="text-xs text-red-600 dark:text-red-400">{t("rc3_video_draw_save_failed")}</p>}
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
  frame: Rc3Frame | undefined;
  storyboard: Rc3Storyboard;
  direction: Rc3Direction;
  plan: Rc3VideoPlan;
  beatTexts: Record<string, string>;
  canRedo: boolean;
  onRedo: (shotId: string) => void;
  /** Audio V5: re-voice the finished clip's line (shown only with the re-voice flag). */
  onRevoice?: (shotId: string) => void;
  /** #1017 R3: use this draw in the final cut; null returns the shot to its current draw. */
  onPickDraw: (shotId: string, videoKey: string | null) => Promise<void>;
  /** #998: the edit API when the PD may edit prompts (D1, D6), else null. */
  edit: Rc3PromptEditApi | null;
  /** #1010 D8: one reading layer per section; `showOriginal` is the section's toggle. */
  reading: PromptReadingTranslation;
  showOriginal: boolean;
}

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
  onRedo,
  onRevoice,
  onPickDraw,
  edit,
  reading,
  showOriginal,
}: ShotRowProps) {
  const { t } = useLanguage();
  const voiceIdentity = Boolean(useRc3Config()?.voiceIdentity);
  const [editing, setEditing] = useState(false);
  const shot = direction.direction?.shots.find((s) => s.shot_id === shotId);
  const status: Rc3ClipStatus = clip?.status ?? "queued";
  const busy = IN_FLIGHT.includes(status);
  const currentPrompt = rc3CurrentPrompt(plan, shotId);
  const edited = promptDiffersFromModel(plan, shotId);
  // A clip made from an older prompt gets its own label; the frame / storyboard label stays for
  // the other reasons (#998 D3).
  const olderPrompt = Boolean(clip?.videoUrl && !isRc3ClipPromptCurrent(clip, plan));
  const stale = Boolean(
    clip?.videoUrl &&
      frame &&
      !(
        isRc3FrameApproved(frame, storyboard) &&
        clip.frameImageKey === frame.imageKey &&
        clip.storyboardDigest === storyboard.storyboardDigest
      )
  );
  const error = clipErrorText(clip);
  const skipped = clip?.skipped ?? [];
  const submitUrl = clip?.submitKey ? rc3CallUrl(clip.submitKey) : null;

  return (
    <li className="space-y-2 rounded border border-gray-200 p-3 dark:border-gray-700" data-testid={`clip-${shotId}`}>
      <div className="flex flex-wrap items-center gap-3">
        <span className="font-mono text-sm font-bold">{shotId}</span>
        <span className="text-xs text-gray-500 dark:text-gray-400">
          {t("rc3_video_length")}: {lengthSec}s
        </span>
        {plan.speechTiming?.[shotId] && (
          // Batch 10: the shot was timed to its measured line.
          <span className="text-xs text-gray-500 dark:text-gray-400" data-testid={`speech-fit-${shotId}`}>
            {plan.speechTiming[shotId].lengthenedFrom
              ? interpolate(t("rc3_video_speech_lengthened"), {
                  line: plan.speechTiming[shotId].lineSec,
                  from: plan.speechTiming[shotId].lengthenedFrom ?? 0,
                })
              : interpolate(t("rc3_video_speech_fits"), { line: plan.speechTiming[shotId].lineSec })}
          </span>
        )}
        <span className="text-xs text-gray-500 dark:text-gray-400">{t(CLIP_STATUS_KEYS[status])}</span>
        <Rc3Progress progress={clip?.progress} busy={busy} testId={`clip-progress-${shotId}`} />
        {clip?.reusedFrom && (
          // Batch 13: the same inputs made this clip before; nothing was paid again.
          <span className="text-xs text-gray-500 dark:text-gray-400" data-testid={`clip-reused-${shotId}`}>
            {interpolate(t("rc3_video_reused"), { shot: clip.reusedFrom.shotId })}
          </span>
        )}
        {busy && <Loader2 className="h-3 w-3 animate-spin" />}
        {stale && (
          <span
            className="rounded bg-amber-100 px-2 py-0.5 text-xs font-bold text-amber-800 dark:bg-amber-900/40 dark:text-amber-300"
            data-testid={`clip-stale-${shotId}`}
          >
            {t("rc3_video_clip_stale")}
          </span>
        )}
        {olderPrompt && (
          <span
            className="rounded bg-amber-100 px-2 py-0.5 text-xs font-bold text-amber-800 dark:bg-amber-900/40 dark:text-amber-300"
            data-testid={`clip-older-prompt-${shotId}`}
          >
            {t("rc3_video_prompt_older")}
          </span>
        )}
        <Rc3LanguageFlag check={clip?.providerTextCheck} testId={`lang-flag-${shotId}`} />
        <LipsyncBadgeView badge={lipsyncBadge(clip)} testId={`lipsync-${shotId}`} />
        {clip?.costUsd != null && (
          <span className="font-mono text-xs text-gray-500">
            {t("rc3_video_cost")}: ${clip.costUsd.toFixed(2)}
          </span>
        )}
      </div>

      {clip?.videoUrl && status !== "failed" ? (
        <video src={clip.videoUrl} controls preload="metadata" className="max-h-80 w-full rounded bg-black" />
      ) : (
        <div className="flex h-20 items-center justify-center rounded bg-gray-100 px-3 text-sm text-gray-500 dark:bg-gray-800 dark:text-gray-400">
          {status === "failed" && error ? (
            <span className="text-red-600 dark:text-red-400">{error}</span>
          ) : (
            t(CLIP_STATUS_KEYS[status])
          )}
        </div>
      )}
      <AudioQaLine qa={clip?.audioQa} testId={`clip-audio-qa-${shotId}`} />
      {clip?.dialogueLayers && (clip.dialogueLayers.placed.length > 0 || clip.dialogueLayers.overflow.length > 0 || clip.dialogueLayers.error) && (
        <p className="text-xs text-gray-600 dark:text-gray-400" data-testid={`clip-layers-${shotId}`}>
          {clip.dialogueLayers.placed.length > 0 &&
            interpolate(t("rc3_video_layers"), {
              lines: clip.dialogueLayers.placed
                .map((l) => `${l.lineId} (${l.speaker}) ${l.startSec.toFixed(1)}-${l.endSec.toFixed(1)}s`)
                .join(", "),
            })}
          {clip.dialogueLayers.overflow.length > 0 && (
            <span className="ml-2 text-amber-700 dark:text-amber-300">
              {interpolate(t("rc3_video_layers_overflow"), {
                lines: clip.dialogueLayers.overflow.map((l) => l.lineId).join(", "),
              })}
            </span>
          )}
          {clip.dialogueLayers.error && (
            <span className="ml-2 text-amber-700 dark:text-amber-300">
              {interpolate(t("rc3_video_layers_failed"), { error: clip.dialogueLayers.error })}
            </span>
          )}
        </p>
      )}
      {(clip?.lipsyncTiming || clip?.lipsyncFallback) && (
        <p className="text-xs text-gray-600 dark:text-gray-400" data-testid={`clip-timing-${shotId}`}>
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
            <span className="ml-2 text-amber-700 dark:text-amber-300">{t("rc3_video_fallback_closed_mouth")}</span>
          )}
        </p>
      )}
      {clip?.lipsyncLanguage?.primary && (
        <p className="text-xs text-gray-600 dark:text-gray-400" data-testid={`clip-language-${shotId}`}>
          {t("rc3_video_language")}: {[clip.lipsyncLanguage.primary, ...clip.lipsyncLanguage.secondary].join(" + ")}
          {(clip.lipsyncLanguage.flags?.romanisedKorean ?? []).length > 0 && (
            <span className="ml-2 text-amber-700 dark:text-amber-300" data-testid={`clip-romanised-${shotId}`}>
              {interpolate(t("rc3_video_romanised_korean"), {
                words: (clip.lipsyncLanguage.flags?.romanisedKorean ?? []).join(", "),
              })}
            </span>
          )}
        </p>
      )}
      {clip?.lipsyncDelivery?.spoken && (
        <p className="text-xs text-gray-600 dark:text-gray-400" data-testid={`clip-delivery-${shotId}`}>
          {t("rc3_video_delivery")}: <span className="font-mono">{clip.lipsyncDelivery.spoken}</span>
          {clip.lipsyncDelivery.voiceSettings &&
            ` (${Object.entries(clip.lipsyncDelivery.voiceSettings)
              .map(([k, v]) => `${k} ${v}`)
              .join(", ")})`}
        </p>
      )}
      {clip?.videoUrl && status === "failed" && error && (
        <div className="text-sm text-red-600 dark:text-red-400">{error}</div>
      )}

      {clip?.clipChecks && <ClipChecksLine checks={clip.clipChecks} shotId={shotId} t={t} />}
      {clip?.status === "done" && <VisualQaLine check={clip.visualQa} testId={`clip-qa-${shotId}`} />}
      {clip?.redoSuggested && (
        <p className="text-xs font-bold text-red-700 dark:text-red-300" data-testid={`clip-redo-suggested-${shotId}`}>
          {interpolate(t("rc3_video_redo_suggested"), { fix: clip.redoSuggested.corrections.join("; ") })}
        </p>
      )}

      <div className="flex flex-wrap gap-4">
        {frame?.imageUrl && (
          <div>
            <div className="text-xs font-bold text-gray-500 dark:text-gray-400">
              {t("rc3_video_frame")}
              {clip?.frameMode === "chain" ? (
                <span className="ml-1 font-normal" data-testid={`frame-mode-${shotId}`}>
                  ({interpolate(t("rc3_video_chained_from"), { shot: clip.chainedFrom ?? "" })})
                </span>
              ) : clip?.frameMode === "first_frame" ? (
                <span className="ml-1 font-normal" data-testid={`frame-mode-${shotId}`}>
                  ({t("rc3_video_first_frame_bound")})
                </span>
              ) : clip?.frameMode === "omni_reference" ? (
                <span className="ml-1 font-normal" data-testid={`frame-mode-${shotId}`}>
                  ({interpolate(t("rc3_video_reference_mode"), {
                    reason: t(MODE_REASON_KEYS[clip.frameModeReason ?? ""] ?? "rc3_video_mode_reason_no_frame"),
                  })})
                </span>
              ) : (
                clip?.imageBinding && (
                  <span className="ml-1 font-mono font-normal">
                    ({interpolate(t("rc3_video_binding_image_n"), { n: "1" })})
                  </span>
                )
              )}
            </div>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={frame.imageUrl} alt={shotId} loading="lazy" className="h-40 rounded object-contain" />
          </div>
        )}
        {clip?.lastFrameUrl && (
          <div data-testid={`last-frame-${shotId}`}>
            <div className="text-xs font-bold text-gray-500 dark:text-gray-400">{t("rc3_video_last_frame")}</div>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={clip.lastFrameUrl} alt={`${shotId} last frame`} loading="lazy" className="h-40 rounded object-contain" />
          </div>
        )}
        <div>
          <div className="text-xs font-bold text-gray-500 dark:text-gray-400">{t("rc3_video_refs")}</div>
          {(clip?.frameMode === "first_frame" || clip?.frameMode === "chain") && (
            <div className="text-xs text-gray-500 dark:text-gray-400" data-testid={`sheets-not-sent-${shotId}`}>
              {t("rc3_video_sheets_not_sent")}
            </div>
          )}
          {referenceIds.length === 0 ? (
            <div className="text-sm text-gray-400">-</div>
          ) : (
            <ul className="flex flex-wrap gap-3">
              {referenceIds.map((assetId) => {
                const source = direction.assetSources[assetId];
                const url = sheetImageUrl(source?.imageRef);
                const imageNumber = clip?.imageRoster?.find((r) => r.assetId === assetId)?.n;
                return (
                  <li key={assetId} className="flex items-center gap-2 text-sm text-gray-800 dark:text-gray-200">
                    {imageNumber !== undefined && (
                      <span
                        className="rounded bg-gray-200 px-1.5 py-0.5 font-mono text-xs text-gray-700 dark:bg-gray-700 dark:text-gray-200"
                        data-testid={`image-number-${shotId}-${assetId}`}
                      >
                        {interpolate(t("rc3_video_binding_image_n"), { n: String(imageNumber) })}
                      </span>
                    )}
                    {url && (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img src={url} alt={source?.name ?? assetId} loading="lazy" className="h-20 w-20 rounded object-cover" />
                    )}
                    <span>{source?.name ?? assetId}</span>
                    {skipped.includes(assetId) && (
                      <span className="rounded bg-amber-100 px-2 py-0.5 font-mono text-xs text-amber-800 dark:bg-amber-900/40 dark:text-amber-300">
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
        <div>
          <div className="text-xs font-bold text-gray-500 dark:text-gray-400">{t("rc3_video_beats")}</div>
          <ul className="space-y-0.5 text-sm text-gray-800 dark:text-gray-200">
            {shot.primary_beat_ids.map((beatId) => (
              <li key={beatId}>
                <span className="font-mono text-xs text-gray-500">{beatId}</span> {beatTexts[beatId] ?? ""}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-bold text-gray-500 dark:text-gray-400">{t("rc3_video_prompt_label")}</span>
          {edited && (
            <span
              className="rounded bg-blue-100 px-2 py-0.5 text-xs font-bold text-blue-800 dark:bg-blue-900/40 dark:text-blue-300"
              data-testid={`prompt-edited-${shotId}`}
            >
              {t("rc3_video_prompt_badge")}
            </span>
          )}
        </div>
        {edit && editing && currentPrompt !== null ? (
          <ClipPromptEditor
            shotId={shotId}
            prompt={plan.promptSourceKo?.[shotId] ?? currentPrompt}
            edit={edit}
            onClose={() => setEditing(false)}
          />
        ) : currentPrompt !== null ? (
          <Rc3ReadingText
            text={currentPrompt}
            sourceKo={plan.promptSourceKo?.[shotId]}
            kind="video"
            reading={reading}
            showOriginal={showOriginal}
            as="p"
            className="whitespace-pre-wrap rounded bg-gray-50 px-3 py-2 text-sm text-gray-800 dark:bg-gray-800 dark:text-gray-200"
            testId={`prompt-${shotId}`}
          />
        ) : (
          <p className="text-sm text-gray-400">{t("rc3_video_prompt_none")}</p>
        )}
      </div>

      {clip?.providerPrompt && clip.providerPrompt !== currentPrompt && (
        <div className="space-y-1" data-testid={`prompt-sent-${shotId}`}>
          <div className="text-xs font-bold text-gray-500 dark:text-gray-400">{t("rc3_video_prompt_sent_with")}</div>
          <Rc3ReadingText
            text={clip.providerPrompt}
            kind="video"
            reading={reading}
            showOriginal={showOriginal}
            as="p"
            className="whitespace-pre-wrap rounded bg-gray-50 px-3 py-2 text-sm text-gray-800 dark:bg-gray-800 dark:text-gray-200"
          />
        </div>
      )}

      {clip?.imageBinding && clip.sentPrompt && clip.sentPrompt !== clip.providerPrompt && (
        <details className="space-y-1 text-sm" data-testid={`binding-${shotId}`}>
          <summary className="cursor-pointer text-xs font-bold text-gray-500 dark:text-gray-400">
            {t("rc3_video_binding_title")}
          </summary>
          <ul className="list-disc pl-5 text-gray-800 dark:text-gray-200">
            {(clip.imageRoster ?? []).map((r) => (
              <li key={r.n}>
                {interpolate(t("rc3_video_binding_image_n"), { n: String(r.n) })}:{" "}
                {r.role === "start" || r.role === "first_frame"
                  ? t("rc3_video_frame")
                  : (r.name ?? t("rc3_video_binding_unnamed"))}
              </li>
            ))}
          </ul>
          <Rc3ReadingText
            text={clip.sentPrompt}
            kind="video"
            reading={reading}
            showOriginal={showOriginal}
            as="p"
            className="whitespace-pre-wrap rounded bg-gray-50 px-3 py-2 text-gray-800 dark:bg-gray-800 dark:text-gray-200"
            testId={`sent-prompt-${shotId}`}
          />
          {(clip.unboundTags ?? []).length > 0 && (
            <p className="text-xs text-gray-500 dark:text-gray-400" data-testid={`binding-removed-${shotId}`}>
              {interpolate(t("rc3_video_binding_removed"), { tags: (clip.unboundTags ?? []).join(", ") })}
            </p>
          )}
        </details>
      )}

      {edit && !editing && currentPrompt !== null && (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            className="h-auto px-3 py-1 text-sm"
            onClick={() => {
              edit.clearError();
              setEditing(true);
            }}
            disabled={edit.pending}
          >
            {t("rc3_video_prompt_edit")}
          </Button>
          {edited && (
            <Button
              variant="outline"
              className="h-auto px-3 py-1 text-sm"
              onClick={() => edit.reset(shotId)}
              disabled={edit.pending}
            >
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
      {edited && <ClipPromptOriginal plan={plan} shotId={shotId} />}
      {edit && <PromptEditErrors edit={edit} shotId={shotId} />}

      {clip && <DrawList clip={clip} onPick={(videoKey) => onPickDraw(shotId, videoKey)} />}

      <div className="flex flex-wrap items-center gap-3">
        <Button variant="outline" className="h-auto gap-2 px-3 py-1.5 text-sm" onClick={() => onRedo(shotId)} disabled={!canRedo || busy}>
          <RefreshCw className="h-4 w-4" />
          {clip?.videoUrl ? t("rc3_video_regenerate") : t("rc3_video_generate_one")}
        </Button>
        {onRevoice && isRc3RevoiceEnabled() && clip?.status === "done" &&
          // Audit P1.6 (VOX-12): a clip that shipped silent is its own render, with voice identity on.
          (clip.rawVideoKey || (voiceIdentity && clip.dialogueAudio !== "voice" && clip.videoKey)) && (
          <Button
            variant="outline"
            className="h-auto gap-2 px-3 py-1.5 text-sm"
            data-testid={`clip-revoice-${shotId}`}
            onClick={() => onRevoice(shotId)}
            disabled={!canRedo || busy || clip.revoice?.status === "queued" || clip.revoice?.status === "running"}
          >
            {t("rc3_video_revoice")}
          </Button>
        )}
        {clip?.revoice && (
          <span
            className={clip.revoice.status === "failed" ? "text-xs text-red-600 dark:text-red-400" : "text-xs text-gray-500 dark:text-gray-400"}
            data-testid={`clip-revoice-status-${shotId}`}
          >
            {clip.revoice.status === "failed"
              ? interpolate(t("rc3_video_revoice_failed"), { error: clip.revoice.error?.message ?? "" })
              : t(
                  clip.revoice.status === "done"
                    ? "rc3_video_revoice_done"
                    : clip.revoice.status === "running"
                      ? "rc3_video_revoice_running"
                      : "rc3_video_revoice_queued"
                )}
          </span>
        )}
        {submitUrl && (
          <a href={submitUrl} target="_blank" rel="noreferrer" className="text-xs text-blue-600 underline dark:text-blue-400">
            {t("rc3_video_submit_open")}
          </a>
        )}
      </div>
    </li>
  );
}

interface PlanDetailProps {
  projectId: string;
  run: Rc3Run;
  direction: Rc3Direction;
  storyboard: Rc3Storyboard;
  frames: Rc3Frame[];
  plan: Rc3VideoPlan;
  approved: boolean;
}

function PlanDetail({ projectId, run, direction, storyboard, frames, plan, approved }: PlanDetailProps) {
  const { t } = useLanguage();
  // Audit P3.1: the PD directs each lip-synced line when the backend runs voice delivery.
  const voiceDelivery = Boolean(useRc3Config()?.voiceDelivery);
  const [clips, setClips] = useState<Rc3Clip[]>([]);
  const [clipError, setClipError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [playlist, setPlaylist] = useState<Rc3Clip[] | null>(null);
  const [playIndex, setPlayIndex] = useState(0);
  const [confirmingReset, setConfirmingReset] = useState(false);
  const [showOriginal, setShowOriginal] = useState(false);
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
    return subscribeToRc3Clips(projectId, run.id, direction.id, storyboard.id, plan.id, setClips);
  }, [projectId, run.id, direction.id, storyboard.id, plan.id]);

  const handleJobUpdate = useCallback((update: Rc3ClipJobUpdate) => {
    if (update.status === "failed" || update.status === "cancelled") {
      setClipError(`${update.shotId ?? ""}: ${update.error ?? update.status}`);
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
  const anyInFlight = clips.some((clip) => IN_FLIGHT.includes(clip.status));
  // #998 D1, D6: the page mirrors the backend; a queued clip also blocks an edit.
  const editable = isRc3PlanPromptEditable(plan, storyboard, direction, run, clips);
  const canGenerate = plan.status === "ready" && current && approved && !submitting && !anyInFlight;
  const nextShot = shotIds.find((id) => clipByShot.get(id)?.status !== "done") ?? shotIds[0];
  const spent = spentUsd(clips);
  const beatTexts = beatTextById(run.script);
  const dialogueBeats = dialogueBeatIds(run.script);
  const saveDelivery = (jobId: string, tag: string) =>
    saveRc3DialogueDelivery(projectId, run.id, direction.id, storyboard.id, plan.id, jobId, tag);

  // Audit P0.1: when the voice provider is not ready, Generate is refused before anything is
  // paid; the PD may then choose a silent draft, which is recorded on the plan and the cut.
  const [audioBlocked, setAudioBlocked] = useState<string | null>(null);
  const handleGenerate = async (audioMode?: "silent_draft") => {
    if (!nextShot) return;
    setSubmitting(true);
    setClipError(null);
    const response = audioMode
      ? await submitJob(nextShot, true, undefined, { audioMode })
      : await submitJob(nextShot, true);
    setSubmitting(false);
    setAudioBlocked(!response.success && response.code === "AUDIO_PROVIDER_UNAVAILABLE" ? response.error ?? "" : null);
    if (!response.success) setClipError(response.error ?? "");
  };

  // Stop: cancel the clip job(s) in flight. The chain ends with the cancelled job, and the
  // backend marks the shots still queued failed (they restart with Generate). The Seedance task
  // already submitted keeps running on their side; only the next shots are saved.
  const handleStop = async () => {
    setStopping(true);
    setClipError(null);
    const inFlight = clips.filter((clip) => IN_FLIGHT.includes(clip.status) && clip.jobId);
    const results = await Promise.all(inFlight.map((clip) => cancelJob(clip.jobId as string)));
    const failed = results.find((result) => !result.success);
    if (failed) {
      setClipError(`${t("rc3_video_stop_failed")}: ${failed.error ?? ""}`);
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
    const response = await submitJob(shotId, false);
    if (!response.success) setClipError(`${shotId}: ${response.error ?? ""}`);
  };

  // Audio V5: the line again, onto the clip's own render; no Seedance call.
  const handleRevoice = async (shotId: string) => {
    setClipError(null);
    const response = await submitJob(shotId, false, { reason: "re-voiced by the PD" });
    if (!response.success) setClipError(`${shotId}: ${response.error ?? ""}`);
  };

  // Play-in-order: the current clips of the plan, in direction order, in one player (R8).
  const playable = () =>
    shotIds
      .map((id) => {
        const clip = clipByShot.get(id);
        const frame = frames.find((f) => f.shotId === id);
        return clip && clip.status === "done" && clip.videoUrl && frame && isRc3ClipCurrent(clip, frame, storyboard, plan)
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

  return (
    <div className="space-y-4 rounded-lg border border-gray-200 p-4 dark:border-gray-700" data-testid="video-plan-detail">
      <div className="flex flex-wrap items-center gap-3">
        <span className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${STATUS_STYLES[plan.status]}`}>
          {plan.status === "running" && <Loader2 className="mr-1 inline h-3 w-3 animate-spin" />}
          {t(STATUS_KEYS[plan.status])}
        </span>
        {plan.autoStart?.approvedBy && (
          <span className="text-xs text-gray-500 dark:text-gray-400" data-testid="plan-auto-started">
            {interpolate(t("rc3_auto_started_by"), { name: plan.autoStart.approvedBy.name })}
          </span>
        )}
        {!current && (
          <span className="rounded bg-amber-100 px-2 py-0.5 text-xs font-bold text-amber-800 dark:bg-amber-900/40 dark:text-amber-300" data-testid="plan-stale">
            {t("rc3_video_plan_stale")}
          </span>
        )}
        {plan.model && (
          <span className="text-sm text-gray-600 dark:text-gray-400">
            {t("rc3_script_model")}: <span className="font-mono">{plan.model.provider} / {plan.model.model}</span>
          </span>
        )}
      </div>

      <section className="space-y-0.5 text-sm text-gray-700 dark:text-gray-300">
        <div>
          {t("rc3_video_cap")}: <span className="font-mono text-xs">${plan.budgetUsd.toFixed(2)}</span>{" "}
          · {t("rc3_video_spent")}: <span className="font-mono text-xs">${spent.toFixed(2)}</span>
        </div>
        <div>
          {t("rc3_video_aspect")}: <span className="font-mono text-xs">{plan.aspectRatio}</span>
          {plan.frameAspectRatio && <span className="font-mono text-xs"> ({plan.frameAspectRatio})</span>}
        </div>
        {total != null && (
          <div>
            {t("rc3_video_total")}: <span className="font-mono text-xs">{total}s</span>
            {target != null && (
              <span className="text-xs text-gray-500">
                {" "}
                ({t("rc3_video_target")} {target}s)
              </span>
            )}
          </div>
        )}
        {plan.planWarnings?.includes("SPEECH_DOES_NOT_FIT") && (
          <p className="text-xs text-amber-700 dark:text-amber-300" data-testid="plan-speech-too-long">
            {interpolate(t("rc3_video_speech_too_long"), { shots: (plan.speechTooLong ?? []).join(", ") })}
          </p>
        )}
        {plan.planWarnings?.includes("OVER_TARGET") && (
          <p className="text-xs text-amber-700 dark:text-amber-300" data-testid="plan-over-target">
            {interpolate(t("rc3_video_over_target"), { total: total ?? 0, target: target ?? 0 })}
          </p>
        )}
        <DurationPlanPanel duration={plan.duration} />
        <VoiceGatePanel projectId={projectId} runId={run.id} gate={plan.voiceGate} />
        {/* Audit P2.2 (UX-13): names, never raw ids; a child and an adult stay apart. */}
        <DialogueRecordPanel
          record={plan.dialogueRecord}
          names={(id) => labels[id] ?? spellId(id)}
          direction={plan.lineDirection}
          onDirect={
            voiceDelivery && plan.status === "ready"
              ? (lineId, value) =>
                  saveRc3LineDirection(projectId, run.id, direction.id, storyboard.id, plan.id, lineId, value)
              : undefined
          }
        />
      </section>

      {plan.error && (
        <div className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">
          <span className="font-bold">{t("rc3_script_error")}</span>
          {plan.error.stage ? <span className="font-mono text-xs"> ({plan.error.stage})</span> : null}: {plan.error.message}
        </div>
      )}

      {plan.plan &&
        (plan.planChecks.length > 0 ? (
          <section className="space-y-1">
            <h5 className="text-sm font-bold text-red-700 dark:text-red-300">{t("rc3_video_checks")}</h5>
            <ul className="flex flex-wrap gap-2">
              {plan.planChecks.map((code) => (
                <li key={code} className="rounded bg-red-100 px-2 py-0.5 font-mono text-xs text-red-700 dark:bg-red-900/40 dark:text-red-300">
                  {code}
                </li>
              ))}
            </ul>
          </section>
        ) : (
          <p className="text-sm text-green-700 dark:text-green-300">{t("rc3_video_checks_clean")}</p>
        ))}

      {plan.waived.length > 0 && (
        <section className="space-y-1 text-sm text-gray-600 dark:text-gray-400">
          <span className="font-bold">{t("rc3_video_waived")}:</span>{" "}
          {plan.waived.map((code) => (
            <span key={code} className="mr-2 rounded bg-gray-100 px-2 py-0.5 font-mono text-xs dark:bg-gray-800">
              {code}
            </span>
          ))}
          <span className="text-xs">{t("rc3_video_waived_note")}</span>
        </section>
      )}

      <IssueList title={t("rc3_video_issues")} issues={plan.issues} />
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

      {generation && plan.status === "ready" && (
        <div className="flex flex-wrap items-center gap-3">
          <Button className="h-auto gap-2 px-4 py-2 text-sm" onClick={() => handleGenerate()} disabled={!canGenerate}>
            {submitting || anyInFlight ? <Loader2 className="h-4 w-4 animate-spin" /> : <Film className="h-4 w-4" />}
            {submitting || anyInFlight ? t("rc3_video_generating") : t("rc3_video_generate")}
          </Button>
          {anyInFlight && (
            <Button variant="outline" className="h-auto gap-2 px-3 py-2 text-sm" onClick={handleStop} disabled={stopping}>
              <Square className="h-4 w-4" />
              {t("rc3_video_stop")}
            </Button>
          )}
          <Button variant="outline" className="h-auto gap-2 px-3 py-2 text-sm" onClick={handlePlayAll}>
            <Play className="h-4 w-4" />
            {t("rc3_video_play_all")}
          </Button>
          {clipError && <span className="text-sm text-red-600 dark:text-red-400">{clipError}</span>}
          {plan.audioMode === "silent_draft" && (
            <span
              className="rounded bg-amber-100 px-2 py-0.5 text-xs font-bold text-amber-800 dark:bg-amber-900/40 dark:text-amber-200"
              data-testid="plan-silent-draft"
            >
              {t("rc3_video_silent_draft_badge")}
            </span>
          )}
        </div>
      )}

      {audioBlocked !== null && (
        <div
          className="flex flex-wrap items-center gap-3 rounded border border-amber-300 bg-amber-50 p-3 text-sm dark:border-amber-700 dark:bg-amber-950/30"
          data-testid="clip-audio-blocked"
        >
          <span>{t("rc3_video_audio_blocked_hint")}</span>
          <Button
            variant="outline"
            className="h-auto px-3 py-1.5 text-sm"
            onClick={() => handleGenerate("silent_draft")}
            disabled={submitting}
            data-testid="clip-generate-silent-draft"
          >
            {t("rc3_video_generate_silent_draft")}
          </Button>
        </div>
      )}

      {playlist && (
        <section className="space-y-2 rounded border border-gray-200 p-3 dark:border-gray-700" data-testid="video-player">
          {playlist.length === 0 ? (
            <p className="text-sm text-gray-500">{t("rc3_video_play_none")}</p>
          ) : (
            <>
              <div className="flex items-center gap-3 text-sm">
                <span className="font-bold">{t("rc3_video_now_playing")}:</span>
                <span className="font-mono" data-testid="video-now-playing">{playlist[playIndex].shotId}</span>
                <span className="text-xs text-gray-500">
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
                className="max-h-96 w-full rounded bg-black"
                data-testid="video-player-element"
              />
            </>
          )}
          <Button variant="outline" className="h-auto gap-2 px-3 py-1 text-sm" onClick={() => setPlaylist(null)}>
            <X className="h-4 w-4" />
            {t("rc3_video_play_close")}
          </Button>
        </section>
      )}

      {jobs.length > 0 && (
        <section className="space-y-2">
          <h5 className="text-sm font-bold text-gray-700 dark:text-gray-300">{t("rc3_video_shots")}</h5>
          <Rc3ShowOriginalToggle reading={reading} value={showOriginal} onChange={setShowOriginal} />
          {editable && <p className="text-sm text-gray-600 dark:text-gray-400">{t("rc3_video_prompt_intro")}</p>}
          {editable && editApi.conflict && (
            <p className="text-sm font-medium text-amber-700 dark:text-amber-300" role="alert">
              {t("rc3_video_prompt_conflict")}
            </p>
          )}
          <ul className="grid gap-3 md:grid-cols-2">
            {jobs.map((job) => {
              const shotId = job.shot_ids[0];
              return (
                <ShotRow
                  key={shotId}
                  shotId={shotId}
                  jobId={job.job_id}
                  hasDialogue={job.shot_ids.some((id) =>
                    direction.direction?.shots
                      .find((shot) => shot.shot_id === id)
                      ?.primary_beat_ids.some((beatId) => dialogueBeats.has(beatId))
                  )}
                  deliveryTag={plan.dialogueDelivery?.[job.job_id] ?? ""}
                  onSaveDelivery={saveDelivery}
                  lengthSec={job.request_duration_sec}
                  referenceIds={job.reference_ids}
                  clip={clipByShot.get(shotId)}
                  frame={frames.find((f) => f.shotId === shotId)}
                  storyboard={storyboard}
                  direction={direction}
                  plan={plan}
                  beatTexts={beatTexts}
                  canRedo={plan.status === "ready" && current && approved && !submitting}
                  onRedo={handleRedo}
                  onRevoice={handleRevoice}
                  onPickDraw={handlePickDraw}
                  edit={editable ? editApi : null}
                  reading={reading}
                  showOriginal={showOriginal}
                />
              );
            })}
          </ul>
          {editable && plan.edited && (
            <div className="flex flex-wrap items-center gap-2">
              {confirmingReset ? (
                <>
                  <span className="text-sm text-gray-700 dark:text-gray-300">{t("rc3_video_prompt_reset_all_confirm")}</span>
                  <Button
                    className="h-auto px-3 py-1 text-sm"
                    onClick={async () => {
                      const result = await editApi.reset();
                      if (result.success) setConfirmingReset(false);
                    }}
                    disabled={editApi.pending}
                  >
                    {t("rc3_video_prompt_reset_all_yes")}
                  </Button>
                  <Button variant="outline" className="h-auto px-3 py-1 text-sm" onClick={() => setConfirmingReset(false)}>
                    {t("rc3_video_prompt_cancel")}
                  </Button>
                </>
              ) : (
                <Button
                  variant="outline"
                  className="h-auto px-3 py-1 text-sm"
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
        </section>
      )}

      {plan.calls.length > 0 && (
        <section className="space-y-1">
          <h5 className="text-sm font-bold text-gray-700 dark:text-gray-300">{t("rc3_script_calls")}</h5>
          <ul className="space-y-1 text-sm text-gray-600 dark:text-gray-400">
            {plan.calls.map((call) => {
              const url = rc3CallUrl(call.s3Key);
              return (
                <li key={call.s3Key} className="flex flex-wrap items-center gap-3">
                  <span>{t("rc3_video_call")}</span>
                  <span className="font-mono text-xs">{call.promptVersion}</span>
                  <span className="font-mono text-xs">{(call.latencyMs / 1000).toFixed(1)}s</span>
                  {call.usage && <span className="font-mono text-xs">{call.usage.totalTokens} tok</span>}
                  {call.status === "failed" && (
                    <span className="text-xs font-bold text-red-600 dark:text-red-400">{t("rc3_script_call_failed")}</span>
                  )}
                  {url && (
                    <a href={url} target="_blank" rel="noreferrer" className="text-xs text-blue-600 underline dark:text-blue-400">
                      {t("rc3_script_call_open")}
                    </a>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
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
}: VideoSectionProps) {
  const { t } = useLanguage();
  const [plans, setPlans] = useState<Rc3VideoPlan[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [capText, setCapText] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [jobError, setJobError] = useState<string | null>(null);

  useEffect(() => {
    setPlans([]);
    setSelectedId(null);
    return subscribeToRc3VideoPlans(projectId, run.id, direction.id, storyboard.id, setPlans);
  }, [projectId, run.id, direction.id, storyboard.id]);

  const handleJobUpdate = useCallback((update: Rc3VideoRequestJobUpdate) => {
    if (update.status === "failed" || update.status === "cancelled") {
      setJobError(update.error ?? update.status);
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

  const approved = isRc3StoryboardApproved(storyboard, frames);
  if (!approved && plans.length === 0) return null;

  const selected =
    plans.find((plan) => plan.id === selectedId) ??
    plans.find((plan) => plan.id === selectedPlanId) ??
    plans[0] ??
    null;
  const running = selected?.status === "running";
  const cap = Number(capText);
  const capValid = Number.isFinite(cap) && cap > 0;
  const canBuild = approved && capValid && !submitting && !plans.some((plan) => plan.status === "running");

  const handleBuild = async () => {
    setSubmitting(true);
    setSubmitError(null);
    setJobError(null);
    const response = await submitJob(cap);
    setSubmitting(false);
    if (!response.success) {
      setSubmitError(response.error ?? "");
      return;
    }
    if (response.jobId) {
      setSelectedId(response.jobId);
      onSelectPlan?.(response.jobId);
    }
  };

  return (
    <section className="space-y-3 rounded-lg border border-gray-200 p-4 dark:border-gray-700" data-testid="video-section">
      <h4 className="text-base font-bold text-gray-900 dark:text-gray-100">{t("rc3_video_title")}</h4>

      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm text-gray-700 dark:text-gray-300">
          {t("rc3_video_cap_label")}
          <input
            type="number"
            min="0"
            step="0.5"
            value={capText}
            onChange={(event) => setCapText(event.target.value)}
            className="w-28 rounded border border-gray-300 bg-white px-2 py-1 font-mono text-sm dark:border-gray-600 dark:bg-gray-900"
            data-testid="video-cap-input"
          />
        </label>
        <Button className="h-auto gap-2 px-4 py-2 text-sm" onClick={handleBuild} disabled={!canBuild}>
          {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle className="h-4 w-4" />}
          {submitting ? t("rc3_video_building") : t("rc3_video_build")}
        </Button>
        {running && selected && (
          <Button variant="outline" className="h-auto px-3 py-2 text-sm" onClick={() => cancelJob(selected.jobId)}>
            {t("rc3_video_cancel")}
          </Button>
        )}
        {approved && !capValid && capText !== "" && (
          <span className="text-sm text-amber-700 dark:text-amber-300">{t("rc3_video_cap_required")}</span>
        )}
        {submitError && <span className="text-sm text-red-600 dark:text-red-400">{submitError}</span>}
        {jobError && (
          <span className="text-sm text-red-600 dark:text-red-400">
            {t("rc3_script_job_failed")}: {jobError}
          </span>
        )}
      </div>

      {plans.length === 0 ? (
        <p className="text-sm text-gray-500 dark:text-gray-400">{t("rc3_video_none")}</p>
      ) : (
        <>
          <h5 className="text-sm font-bold text-gray-700 dark:text-gray-300">{t("rc3_video_list")}</h5>
          <div className="flex flex-wrap gap-2">
            {plans.map((plan, index) => (
              <Button
                key={plan.id}
                variant={plan.id === selected?.id ? "default" : "outline"}
                className="h-auto px-3 py-1 font-mono text-xs"
                onClick={() => {
                  setSelectedId(plan.id);
                  onSelectPlan?.(plan.id);
                }}
              >
                #{plans.length - index}
              </Button>
            ))}
          </div>
          {selected && (
            <PlanDetail
              key={selected.id}
              projectId={projectId}
              run={run}
              direction={direction}
              storyboard={storyboard}
              frames={frames}
              plan={selected}
              approved={approved}
            />
          )}
        </>
      )}
    </section>
  );
}
