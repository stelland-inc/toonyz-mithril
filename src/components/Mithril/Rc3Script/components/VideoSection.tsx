"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { variantWord } from "./variantWord";
import { entityLabels, spellId, type StoryEntity } from "../utils/entityLabels";
import { AlertCircle, CheckCircle, Clock, Cpu, ExternalLink, Film, ImageIcon, Loader2, PencilLine, Play, RefreshCw, ShieldCheck, Square, X, XCircle } from "lucide-react";
import { Input, cn } from "@/ui";
import { Disclosure, Panel, StatusDot, StatusPill, type StatusTone } from "@/features/studio/Workspace";
import { shotLabel, shotShortLabel } from "../utils/shotLabels";
import { Button } from "@/features/studio/StudioButton";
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
import { isRc3PlanPromptEditable, lipsyncBadge, promptDiffersFromModel } from "../utils/video";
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

const STATUS_TONES: Record<Rc3VideoPlanStatus, StatusTone> = {
  running: "running",
  blocked: "blocked",
  review: "blocked",
  failed: "failed",
  ready: "ready",
};

const CLIP_STATUS_KEYS: Record<Rc3ClipStatus, TranslationKey> = {
  queued: "rc3_video_clip_queued",
  submitting: "rc3_video_clip_submitting",
  generating: "rc3_video_clip_generating",
  done: "rc3_video_clip_done",
  failed: "rc3_video_clip_failed",
};

const IN_FLIGHT: Rc3ClipStatus[] = ["submitting", "generating"];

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
    <section className="space-y-2">
      <h5 className="text-xs font-semibold uppercase tracking-[0.08em] text-status-draft">{title}</h5>
      <ul className="space-y-2 text-sm text-ink-muted">
        {issues.map((issue, index) => (
          <li key={`${issue.code}-${index}`} className="rounded-xl border border-status-draft/25 bg-status-draft/[0.07] px-3 py-2.5">
            <span className="font-mono text-xs font-semibold text-status-draft">{issue.code}</span>{" "}
            <span className="font-mono text-xs text-ink-subtle">{issue.path}</span>{" "}
            <span className="font-mono text-xs text-ink-subtle">{issue.repair_owner}</span>
            <div className="mt-1 leading-relaxed text-ink">{issue.message}</div>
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
  frame: Rc3Frame | undefined;
  storyboard: Rc3Storyboard;
  direction: Rc3Direction;
  plan: Rc3VideoPlan;
  beatTexts: Record<string, string>;
  canRedo: boolean;
  onRedo: (shotId: string) => void;
  /** #1017 R3: use this draw in the final cut; null returns the shot to its current draw. */
  onPickDraw: (shotId: string, videoKey: string | null) => Promise<void>;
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
  onPickDraw,
  edit,
  reading,
  showOriginal,
  hidden = false,
  nameOf,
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
  const error = clipErrorText(clip);
  const skipped = clip?.skipped ?? [];
  const submitUrl = clip?.submitKey ? rc3CallUrl(clip.submitKey) : null;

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
        <span className="text-xs text-ink-muted">{t(CLIP_STATUS_KEYS[status])}</span>
        {busy && <Loader2 className="h-3 w-3 animate-spin text-brand-strong" />}
        {stale && (
          <span className="rounded-full px-2 py-0.5 text-xs font-semibold bg-status-draft/15 text-status-draft" data-testid={`clip-stale-${shotId}`}>
            {t("rc3_video_clip_stale")}
          </span>
        )}
        {voiceChanged && (
          <span className="rounded-full px-2 py-0.5 text-xs font-semibold bg-status-draft/15 text-status-draft" data-testid={`clip-voice-changed-${shotId}`}>
            {t("rc3_video_clip_voice_changed")}
          </span>
        )}
        {olderPrompt && (
          <span className="rounded-full px-2 py-0.5 text-xs font-semibold bg-status-draft/15 text-status-draft" data-testid={`clip-older-prompt-${shotId}`}>
            {t("rc3_video_prompt_older")}
          </span>
        )}
        {clip?.carriedFrom && (
          <span className="rounded-full px-2 py-0.5 text-xs font-semibold bg-surface-overlay text-ink-muted" data-testid={`clip-carried-${shotId}`}>
            {t("rc3_carried_chip")}
          </span>
        )}
        <Rc3LanguageFlag check={clip?.providerTextCheck} testId={`lang-flag-${shotId}`} />
        {clip?.sceneTextCheck?.ok === false && (
          <span className="rounded-full px-2 py-0.5 text-xs font-semibold bg-status-draft/15 text-status-draft" data-testid={`clip-scene-text-${shotId}`}>
            {t("rc3_scene_text_mismatch")}
            <span className="ml-1 font-normal" data-testid={`clip-scene-text-expected-${shotId}`}>
              {t("rc3_scene_text_expected")}: {clip.sceneTextCheck.expected.map((line) => `'${line}'`).join(" ")}
            </span>
          </span>
        )}
        {clip?.sceneTextNoRoom && (
          <span className="rounded-full px-2 py-0.5 text-xs font-semibold bg-status-draft/15 text-status-draft" data-testid={`clip-scene-text-no-room-${shotId}`}>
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
              {status === "failed" && error ? <span className="text-status-failed">{error}</span> : t(CLIP_STATUS_KEYS[status])}
            </div>
          )}
          {clip?.videoUrl && status === "failed" && error && <div className="text-sm text-status-failed">{error}</div>}
        </div>

        {/* Make it again */}
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" className="gap-2" onClick={() => onRedo(shotId)} disabled={!canRedo || busy || frameTextChanged}>
            <RefreshCw className="h-4 w-4" />
            {clip?.videoUrl ? t("rc3_video_regenerate") : t("rc3_video_generate_one")}
          </Button>
          {submitUrl && (
            <a href={submitUrl} target="_blank" rel="noreferrer" className="ml-auto inline-flex items-center gap-1 text-xs text-brand-strong underline-offset-4 hover:underline">
              {t("rc3_video_submit_open")}
              <ExternalLink className="size-3" aria-hidden />
            </a>
          )}
        </div>

        {/* What the clip was made from */}
        <div className="grid gap-4 sm:grid-cols-2">
          {frame?.imageUrl && (
            <div>
              <div className={sectionTitle}>
                {t("rc3_video_frame")}
                {clip?.imageBinding && (
                  <span className="ml-1 font-mono font-normal normal-case tracking-normal">
                    ({interpolate(t("rc3_video_binding_image_n"), { n: "1" })})
                  </span>
                )}
              </div>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={frame.imageUrl} alt={shotId} loading="lazy" className="aspect-video w-full rounded-xl border border-line bg-black object-contain" />
            </div>
          )}
          <div className="sm:col-span-2">
            <div className={sectionTitle}>{t("rc3_video_refs")}</div>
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
            <div
              className="space-y-2 rounded-xl border border-status-draft/30 bg-status-draft/10 px-3 py-2.5 text-sm text-status-draft"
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
          {edited && <ClipPromptOriginal plan={plan} shotId={shotId} />}
          {edit && <PromptEditErrors edit={edit} shotId={shotId} />}
        </section>

        {clip && <DrawList clip={clip} onPick={(videoKey) => onPickDraw(shotId, videoKey)} />}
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
  const clipCurrent = (clip: Rc3Clip, frame: Rc3Frame) =>
    isRc3ClipCurrent(clip, frame, storyboard, plan, {
      assetSources,
      direction: direction.direction,
      script: run.script,
      voices: speakerVoices?.voices,
      picks: speakerVoices?.picks,
      sceneTexts,
    });
  // #1027 S16: a done clip that is still current and has no note is kept; the rest are rendered.
  const keptCount = shotIds.filter((id) => {
    const clip = clipByShot.get(id);
    const frame = frames.find((f) => f.shotId === id);
    return Boolean(clip?.status === "done" && clip.videoUrl && frame && !changedShots.has(id) && clipCurrent(clip, frame));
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
    const response = await submitJob(shotId, false);
    if (!response.success) setClipError(`${shotId}: ${response.error ?? ""}`);
  };

  // Play-in-order: the current clips of the plan, in direction order, in one player (R8).
  const playable = () =>
    shotIds
      .map((id) => {
        const clip = clipByShot.get(id);
        const frame = frames.find((f) => f.shotId === id);
        return clip && clip.status === "done" && clip.videoUrl && frame && clipCurrent(clip, frame) ? clip : null;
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
  type ClipState = "done" | "review" | "failed" | "busy" | "waiting";
  const clipState = (shotId: string): ClipState => {
    const clip = clipByShot.get(shotId);
    if (!clip) return "waiting";
    if (IN_FLIGHT.includes(clip.status)) return "busy";
    if (clip.status === "failed") return "failed";
    if (clip.status !== "done") return "waiting";
    const frame = frames.find((f) => f.shotId === shotId);
    const stale = Boolean(
      clip.videoUrl &&
        frame &&
        !(isRc3FrameApproved(frame, storyboard, assetSources, sceneTexts) && clip.frameImageKey === frame.imageKey)
    );
    const olderPrompt = Boolean(clip.videoUrl && !isRc3ClipPromptCurrent(clip, plan));
    const voiceChanged = Boolean(
      clip.videoUrl && speakerVoices && !rc3ClipVoicesCurrent(clip, speakerVoices.voices, speakerVoices.picks)
    );
    return stale || olderPrompt || voiceChanged || changedShots.has(shotId) ? "review" : "done";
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
  const spentShare = plan.budgetUsd > 0 ? Math.min(1, spent / plan.budgetUsd) : 0;
  const metaLabel = "text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle";

  return (
    <div className="space-y-5" data-testid="video-plan-detail">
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
              {clipError && <span className="text-sm text-status-failed">{clipError}</span>}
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
              {shotIds.length > 0 && (
                <span className="text-sm text-ink-muted" data-testid="render-count">
                  {interpolate(t("rc3_video_render_count"), { count: toRenderCount, kept: keptCount })}
                </span>
              )}
              <Button className="gap-2" onClick={handleGenerate} disabled={!canGenerate}>
                {submitting || anyInFlight ? <Loader2 className="h-4 w-4 animate-spin" /> : <Film className="h-4 w-4" />}
                {submitting || anyInFlight ? t("rc3_video_generating") : t("rc3_video_generate")}
              </Button>
            </div>
          )}
        </div>

        <div className="grid gap-4 sm:grid-cols-3">
          <div className="space-y-2">
            <div className={metaLabel}>{t("rc3_video_cost")}</div>
            <div className="text-sm text-ink-muted">
              {t("rc3_video_cap")}: <span className="font-mono text-xs text-ink">${plan.budgetUsd.toFixed(2)}</span>{" "}
              · {t("rc3_video_spent")}: <span className="font-mono text-xs text-ink">${spent.toFixed(2)}</span>
            </div>
            <div aria-hidden className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.06]">
              <div
                className={cn("h-full rounded-full", spentShare >= 0.9 ? "bg-status-draft" : "bg-brand-gradient")}
                style={{ width: `${Math.round(spentShare * 100)}%` }}
              />
            </div>
          </div>
          <div className="space-y-2">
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
          <div className="space-y-2">
            <div className={metaLabel}>{t("rc3_video_aspect")}</div>
            <div className="text-sm text-ink-muted">
              <span className="font-mono text-xs text-ink">{plan.aspectRatio}</span>
              {plan.frameAspectRatio && <span className="font-mono text-xs"> ({plan.frameAspectRatio})</span>}
            </div>
          </div>
        </div>
      </section>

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

      {/* Review: problems, warnings, waivers and the way past a review */}
      <Panel title={t("rc3_ws_checks")} icon={ShieldCheck}>
        <div className="space-y-4">
          {plan.error && (
            <div className="rounded-xl border border-status-failed/30 bg-status-failed/10 px-3 py-2.5 text-sm text-status-failed">
              <span className="font-semibold">{t("rc3_script_error")}</span>
              {plan.error.stage ? <span className="font-mono text-xs"> ({plan.error.stage})</span> : null}: {plan.error.message}
            </div>
          )}
          {plan.plan &&
            (plan.planChecks.length > 0 ? (
              <section className="space-y-2">
                <h5 className="text-xs font-semibold uppercase tracking-[0.08em] text-status-failed">{t("rc3_video_checks")}</h5>
                <ul className="flex flex-wrap gap-1.5">
                  {plan.planChecks.map((code) => (
                    <li key={code} className="rounded-lg border border-status-failed/25 bg-status-failed/10 px-2 py-1 font-mono text-xs text-status-failed">
                      {code}
                    </li>
                  ))}
                </ul>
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
              {plan.waived.map((code) => (
                <span key={code} className="mr-2 rounded-lg px-2 py-0.5 font-mono text-xs bg-surface-overlay">
                  {code}
                </span>
              ))}
              <span className="text-xs">{t("rc3_video_waived_note")}</span>
            </section>
          )}
          <IssueList title={t("rc3_video_issues")} issues={plan.issues} />
        </div>
      </Panel>

      {/* Do the lines fit their shots, and who speaks them (#1030, #1033) */}
      <DialogueFitPanel
        plan={plan}
        run={run}
        direction={direction}
        onShortenLine={onShortenLine}
        speakerVoices={speakerVoices}
        onChangeVoice={onChangeVoice}
      />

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
                        onClick={() => setOpenShotId(shotId)}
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
            <ul className="min-w-0 xl:sticky xl:top-[var(--ws-sticky-top,0px)] xl:max-h-[calc(100vh-16rem)] xl:overflow-y-auto xl:overscroll-contain xl:rounded-3xl [scrollbar-color:rgb(255_255_255/0.15)_transparent] [scrollbar-width:thin]">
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
                    onPickDraw={handlePickDraw}
                    edit={editable ? editApi : null}
                    reading={reading}
                    showOriginal={showOriginal}
                    hidden={shotId !== activeShotId}
                    nameOf={nameOf}
                    inputCauses={inputCauses[shotId] ?? []}
                    assetSources={assetSources}
                    sceneTexts={sceneTexts}
                    speakerVoices={speakerVoices}
                  />
                );
              })}
            </ul>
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
    <section className="space-y-5" data-testid="video-section">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-3xl border border-line bg-surface-raised/30 px-5 py-3.5 shadow-card">
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          <h4 className="text-small font-semibold text-ink">{t("rc3_video_title")}</h4>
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
                    #{index + 1}
                  </button>
                );
              })}
            </div>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {approved && !capValid && capText !== "" && (
            <span className="text-sm text-status-draft">{t("rc3_video_cap_required")}</span>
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
      </div>

      {plans.length === 0 ? (
        <div className="flex min-h-[14rem] flex-col items-center justify-center gap-3 rounded-3xl border border-dashed border-line-strong bg-white/[0.015] px-6 py-10 text-center">
          <span aria-hidden className="flex size-12 items-center justify-center rounded-2xl bg-brand/15 text-brand-strong [&_svg]:size-5">
            <Film />
          </span>
          <p className="max-w-sm text-sm text-ink-muted">{t("rc3_video_none")}</p>
        </div>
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
            onShortenLine={onShortenLine}
            speakerVoices={speakerVoices}
            onChangeVoice={onChangeVoice}
          />
        )
      )}
    </section>
  );
}
