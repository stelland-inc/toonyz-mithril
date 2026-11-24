"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { CheckCircle, Film, Loader2, Play, RefreshCw, Square, X } from "lucide-react";
import { Button } from "@/components/shadcnUI/Button";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import {
  isRc3ClipCurrent,
  isRc3ClipPromptCurrent,
  isRc3FrameApproved,
  isRc3StoryboardApproved,
  isRc3VideoPlanCurrent,
  rc3ShotInputChanged,
  type Rc3ShotInputCause,
  markRc3ClipDraw,
  rc3ChosenDraw,
  rc3CurrentPrompt,
  saveRc3DialogueDelivery,
  subscribeToRc3Clips,
  subscribeToRc3VideoPlans,
} from "../../services/firestore/rc3Runs";
import type {
  Rc3AssetSource,
  Rc3Clip,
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
import { useRc3LiveAssetSources } from "../hooks/useRc3LiveAssetSources";
import type { Rc3SpeakerVoices } from "../hooks/useRc3SpeakerVoices";
import { DeliveryTagEditor, LipsyncBadgeView } from "../../shared/LipsyncControls";
import { Rc3LanguageFlag, Rc3ReadingText, Rc3ShowOriginalToggle } from "./Rc3Reading";
import { rc3SceneTextsForRun, type Rc3SceneTexts } from "@/lib/rc3/sceneText";
import { rc3ClipVoicesCurrent } from "@/lib/rc3/voices";
import { rc3CallUrl } from "../utils/brief";
import { beatTextById, dialogueBeatIds, sheetImageUrl } from "../utils/direction";
import { DialogueFitPanel } from "./DialogueFitPanel";
import { isRc3PlanPromptEditable, lipsyncBadge, promptDiffersFromModel, rc3ClipErrorText } from "../utils/video";
import {
  ClipPromptEditor,
  ClipPromptOriginal,
  PromptEditErrors,
  PromptEditLog,
  type Rc3PromptEditApi,
} from "./ClipPromptEditor";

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

const CLIP_STATUS_KEYS: Record<Rc3ClipStatus, TranslationKey> = {
  queued: "rc3_video_clip_queued",
  submitting: "rc3_video_clip_submitting",
  generating: "rc3_video_clip_generating",
  done: "rc3_video_clip_done",
  failed: "rc3_video_clip_failed",
};

const IN_FLIGHT: Rc3ClipStatus[] = ["submitting", "generating"];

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
  /** #1053 S16: why this shot's last redo was refused (e.g. a spend refusal), shown on the row. */
  redoError: string | null;
  /** #1017 R3: use this draw in the final cut; null returns the shot to its current draw. */
  onPickDraw: (shotId: string, videoKey: string | null) => Promise<void>;
  /** #998: the edit API when the PD may edit prompts (D1, D6), else null. */
  edit: Rc3PromptEditApi | null;
  /** #1010 D8: one reading layer per section; `showOriginal` is the section's toggle. */
  reading: PromptReadingTranslation;
  showOriginal: boolean;
  /** #1027 S6, S7: why the shot's prompt may be out of date (frame, direction, script); render is blocked. */
  inputCauses: Rc3ShotInputCause[];
  /** #1027 S12: the direction's sheet images as they are now; undefined while the docs load. */
  assetSources: Record<string, Rc3AssetSource> | undefined;
  /** #1037 D9: each shot's on-screen texts now; undefined for a run that never had the feature. */
  sceneTexts: Record<string, Rc3SceneTexts> | undefined;
  /** #1033: each speaker's voice now; the voice-changed badge needs it. Null while loading. */
  speakerVoices?: Rc3SpeakerVoices | null;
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
  onRedo,
  redoError,
  onPickDraw,
  edit,
  reading,
  showOriginal,
  inputCauses,
  assetSources,
  sceneTexts,
  speakerVoices,
}: ShotRowProps) {
  const frameTextChanged = inputCauses.length > 0;
  const { t } = useLanguage();
  const [editing, setEditing] = useState(false);
  const shot = direction.direction?.shots.find((s) => s.shot_id === shotId);
  const status: Rc3ClipStatus = clip?.status ?? "queued";
  const busy = IN_FLIGHT.includes(status);
  const currentPrompt = rc3CurrentPrompt(plan, shotId);
  const edited = promptDiffersFromModel(plan, shotId);
  // A clip made from an older prompt gets its own label; the frame label stays for the other
  // reasons (#998 D3). The clip's storyboard digest is not compared (#1026 S6).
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
  const error = rc3ClipErrorText(clip, t);
  const skipped = clip?.skipped ?? [];
  const submitUrl = clip?.submitKey ? rc3CallUrl(clip.submitKey) : null;

  return (
    <li className="space-y-2 rounded border border-gray-200 p-3 dark:border-gray-700" data-testid={`clip-${shotId}`}>
      <div className="flex flex-wrap items-center gap-3">
        <span className="font-mono text-sm font-bold">{shotId}</span>
        <span className="text-xs text-gray-500 dark:text-gray-400">
          {t("rc3_video_length")}: {lengthSec}s
        </span>
        <span className="text-xs text-gray-500 dark:text-gray-400">{t(CLIP_STATUS_KEYS[status])}</span>
        {busy && <Loader2 className="h-3 w-3 animate-spin" />}
        {stale && (
          <span
            className="rounded bg-amber-100 px-2 py-0.5 text-xs font-bold text-amber-800 dark:bg-amber-900/40 dark:text-amber-300"
            data-testid={`clip-stale-${shotId}`}
          >
            {t("rc3_video_clip_stale")}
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
          <span
            className="rounded bg-amber-100 px-2 py-0.5 text-xs font-bold text-amber-800 dark:bg-amber-900/40 dark:text-amber-300"
            data-testid={`clip-older-prompt-${shotId}`}
          >
            {t("rc3_video_prompt_older")}
          </span>
        )}
        {clip?.carriedFrom && (
          <span
            className="rounded-full bg-gray-100 px-2 py-0.5 text-xs font-bold text-gray-700 dark:bg-gray-800 dark:text-gray-300"
            data-testid={`clip-carried-${shotId}`}
          >
            {t("rc3_carried_chip")}
          </span>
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
      {clip?.videoUrl && status === "failed" && error && (
        <div className="text-sm text-red-600 dark:text-red-400">{error}</div>
      )}

      <div className="flex flex-wrap gap-4">
        {frame?.imageUrl && (
          <div>
            <div className="text-xs font-bold text-gray-500 dark:text-gray-400">
              {t("rc3_video_frame")}
              {clip?.imageBinding && (
                <span className="ml-1 font-mono font-normal">
                  ({interpolate(t("rc3_video_binding_image_n"), { n: "1" })})
                </span>
              )}
            </div>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={frame.imageUrl} alt={shotId} loading="lazy" className="h-40 rounded object-contain" />
          </div>
        )}
        <div>
          <div className="text-xs font-bold text-gray-500 dark:text-gray-400">{t("rc3_video_refs")}</div>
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
                {r.role === "start" ? t("rc3_video_frame") : (r.name ?? t("rc3_video_binding_unnamed"))}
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

      {frameTextChanged && (
        <div
          className="space-y-2 rounded border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200"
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
              className="h-auto px-3 py-1 text-sm"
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
        <Button variant="outline" className="h-auto gap-2 px-3 py-1.5 text-sm" onClick={() => onRedo(shotId)} disabled={!canRedo || busy || frameTextChanged}>
          <RefreshCw className="h-4 w-4" />
          {clip?.videoUrl ? t("rc3_video_regenerate") : t("rc3_video_generate_one")}
        </Button>
        {submitUrl && (
          <a href={submitUrl} target="_blank" rel="noreferrer" className="text-xs text-blue-600 underline dark:text-blue-400">
            {t("rc3_video_submit_open")}
          </a>
        )}
        {redoError && (
          <span className="text-sm text-red-600 dark:text-red-400" role="alert" data-testid={`clip-redo-error-${shotId}`}>
            {redoError}
          </span>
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
  onShortenLine?: (beatId: string) => void;
  speakerVoices?: Rc3SpeakerVoices | null;
  onChangeVoice?: (variantId: string) => void;
}

function PlanDetail({
  projectId,
  run,
  direction,
  storyboard,
  frames,
  plan,
  approved,
  onShortenLine,
  speakerVoices,
  onChangeVoice,
}: PlanDetailProps) {
  const { t } = useLanguage();
  const [clips, setClips] = useState<Rc3Clip[]>([]);
  const [clipError, setClipError] = useState<string | null>(null);
  // #1053 S16: a redo refusal shows on its own shot row, not above a list the PD scrolled past.
  const [redoErrors, setRedoErrors] = useState<Record<string, string>>({});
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
  const assetSources = useRc3LiveAssetSources(projectId, direction);
  const sceneTexts = rc3SceneTextsForRun(run, direction.direction);
  const canGenerate = plan.status === "ready" && current && approved && !submitting && !anyInFlight;
  // #1026 S9: shots whose frame text moved wait for the PD; Generate starts at the next other shot.
  const inputCauses = rc3ShotInputChanged(plan, storyboard, direction, run.script);
  const changedShots = new Set(Object.keys(inputCauses).filter((id) => inputCauses[id].length > 0));
  const nextShot =
    shotIds.find((id) => clipByShot.get(id)?.status !== "done" && !changedShots.has(id)) ??
    shotIds.find((id) => !changedShots.has(id));
  // #1027 S16: a done clip that is still current and has no note is kept; the rest are rendered.
  const keptCount = shotIds.filter((id) => {
    const clip = clipByShot.get(id);
    const frame = frames.find((f) => f.shotId === id);
    return Boolean(
      clip?.status === "done" &&
        clip.videoUrl &&
        frame &&
        !changedShots.has(id) &&
        isRc3ClipCurrent(clip, frame, storyboard, plan, {
          assetSources,
          direction: direction.direction,
          script: run.script,
          voices: speakerVoices?.voices,
          picks: speakerVoices?.picks,
          sceneTexts,
        })
    );
  }).length;
  const toRenderCount = shotIds.length - keptCount - shotIds.filter((id) => changedShots.has(id)).length;
  const spent = spentUsd(clips);
  const beatTexts = beatTextById(run.script);
  const dialogueBeats = dialogueBeatIds(run.script);
  const saveDelivery = (jobId: string, tag: string) =>
    saveRc3DialogueDelivery(projectId, run.id, direction.id, storyboard.id, plan.id, jobId, tag);

  const handleGenerate = async () => {
    if (!nextShot) return;
    setSubmitting(true);
    setClipError(null);
    const response = await submitJob(nextShot, true);
    setSubmitting(false);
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
    setRedoErrors((prev) => {
      const next = { ...prev };
      delete next[shotId];
      return next;
    });
    const response = await submitJob(shotId, false);
    if (!response.success) setRedoErrors((prev) => ({ ...prev, [shotId]: response.error ?? "" }));
  };

  // Play-in-order: the current clips of the plan, in direction order, in one player (R8).
  const playable = () =>
    shotIds
      .map((id) => {
        const clip = clipByShot.get(id);
        const frame = frames.find((f) => f.shotId === id);
        return clip &&
          clip.status === "done" &&
          clip.videoUrl &&
          frame &&
          isRc3ClipCurrent(clip, frame, storyboard, plan, {
            assetSources,
            direction: direction.direction,
            script: run.script,
            voices: speakerVoices?.voices,
            picks: speakerVoices?.picks,
            sceneTexts,
          })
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
      </section>

      <DialogueFitPanel
        plan={plan}
        run={run}
        direction={direction}
        onShortenLine={onShortenLine}
        speakerVoices={speakerVoices}
        onChangeVoice={onChangeVoice}
      />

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

      {generation && plan.status === "ready" && (
        <div className="flex flex-wrap items-center gap-3">
          <Button className="h-auto gap-2 px-4 py-2 text-sm" onClick={handleGenerate} disabled={!canGenerate}>
            {submitting || anyInFlight ? <Loader2 className="h-4 w-4 animate-spin" /> : <Film className="h-4 w-4" />}
            {submitting || anyInFlight ? t("rc3_video_generating") : t("rc3_video_generate")}
          </Button>
          {shotIds.length > 0 && (
            <span className="text-sm text-gray-600 dark:text-gray-400" data-testid="render-count">
              {interpolate(t("rc3_video_render_count"), { count: toRenderCount, kept: keptCount })}
            </span>
          )}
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
                  redoError={redoErrors[shotId] ?? null}
                  onPickDraw={handlePickDraw}
                  edit={editable ? editApi : null}
                  reading={reading}
                  showOriginal={showOriginal}
                  inputCauses={inputCauses[shotId] ?? []}
                  assetSources={assetSources}
                  sceneTexts={sceneTexts}
                  speakerVoices={speakerVoices}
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
  /** #1030 R8: open this dialogue beat in the script step's beat editor. */
  onShortenLine?: (beatId: string) => void;
  /** #1033: each speaker's voice now. The clip currency rule and the voice line need it. */
  speakerVoices?: Rc3SpeakerVoices | null;
  /** #1033 D12: open this character's row on the Sheets step. */
  onChangeVoice?: (variantId: string) => void;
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
  onShortenLine,
  speakerVoices,
  onChangeVoice,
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

  const approved = isRc3StoryboardApproved(
    storyboard,
    frames,
    undefined,
    rc3SceneTextsForRun(run, direction.direction)
  );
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
                #{index + 1}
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
              onShortenLine={onShortenLine}
              speakerVoices={speakerVoices}
              onChangeVoice={onChangeVoice}
            />
          )}
        </>
      )}
    </section>
  );
}
