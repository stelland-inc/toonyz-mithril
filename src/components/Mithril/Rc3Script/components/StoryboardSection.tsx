"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { STEP3_CHANGED } from "@/lib/credits/refusal";
import { Rc3Progress } from "./Rc3Progress";
import { AlertCircle, CheckCircle, Clock, Cpu, ExternalLink, ImageIcon, LayoutGrid, Loader2, PencilLine, Play, RefreshCw, ShieldCheck, XCircle } from "lucide-react";
import { cn } from "@/ui";
import { Disclosure, Panel, StatusDot, StatusPill, type StatusTone } from "@/features/studio/Workspace";
import { entityLabels, spellId } from "../utils/entityLabels";
import { shotLabel, shotShortLabel } from "../utils/shotLabels";
import { variantWord } from "./variantWord";
import { Step3DirectionMark, Step3StoryboardMark } from "./Step3PlanningMarks";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { rc3SceneTextsForRun, type Rc3SceneTexts } from "@/lib/rc3/sceneText";
import type { TranslationKey } from "@/lib/i18n";
import {
  isRc3FrameApproved,
  isRc3FrameImageCurrent,
  isRc3StoryboardApproved,
  isRc3StoryboardCurrent,
  markRc3FrameApproved,
  rc3BeatsChanged,
  rc3DirectionChangedShots,
  subscribeToRc3Frames,
  subscribeToRc3Storyboards,
  subscribeToRc3VideoPlans,
} from "../../services/firestore/rc3Runs";
import type {
  Rc3AssetSource,
  Rc3Direction,
  Rc3Frame,
  Rc3FrameStatus,
  Rc3ImageSettings,
  Rc3Issue,
  Rc3Run,
  Rc3Storyboard,
  Rc3StoryboardFrame,
  Rc3StoryboardStatus,
  Rc3VideoPlan,
} from "../../services/firestore/types";
import { usePromptReadingTranslation, type PromptReadingTranslation } from "../../hooks/usePromptReadingTranslation";
import { useRc3StoryboardEdit } from "../hooks/useRc3StoryboardEdit";
import { useRc3StoryboardBinding } from "../hooks/useRc3StoryboardBinding";
import { BackgroundBindingPanel } from "./BackgroundBindingPanel";
import { FactGateTasks, textHeldAtStep5 } from "./FactGateTasks";
import { FactSyncPanel } from "./FactSyncPanel";
import { ContractRemovedLine } from "./ContractRemovedLine";
import { RoomWarningsLine } from "./RoomWarningsLine";
import { useRc3AutoStart } from "../hooks/useRc3AutoStart";
import { useRc3LiveAssetSources } from "../hooks/useRc3LiveAssetSources";
import { completesRc3Storyboard, rc3ApproveLabel, rc3AutoPlanCap, rc3HasCurrentPlan, rc3AutoStartErrorText } from "../utils/autoStart";
import { useRc3FrameRestore } from "../hooks/useRc3FrameRestore";
import { StoryboardFrameHistory, type Rc3FrameRestoreApi } from "./StoryboardFrameHistory";
import { Rc3LanguageFlag, Rc3ReadingText, Rc3ShowOriginalToggle } from "./Rc3Reading";
import { VisualQaLine } from "./VisualQaLine";
import { frameDiffersFromModel, isRc3StoryboardEditable } from "../utils/storyboard";
import {
  StoryboardEditErrors,
  StoryboardEditLog,
  StoryboardFrameEditor,
  StoryboardFrameOriginal,
  type Rc3StoryboardEditApi,
} from "./StoryboardFrameEditor";
import { useRc3FrameOrchestrator, type Rc3FrameJobUpdate } from "../hooks/useRc3FrameOrchestrator";
import {
  useRc3StoryboardOrchestrator,
  type Rc3StoryboardJobUpdate,
} from "../hooks/useRc3StoryboardOrchestrator";
import { rc3CallUrl } from "../utils/brief";
import { beatTextById, laterShotsInScene, sceneNeighbours, sheetImageUrl } from "../utils/direction";
import { useRc3Config } from "@/lib/rc3/useRc3Config";
import { VideoSection } from "./VideoSection";
import { ReviewContinue } from "./ReviewContinue";

const STATUS_KEYS: Record<Rc3StoryboardStatus, TranslationKey> = {
  running: "rc3_storyboard_status_running",
  blocked: "rc3_storyboard_status_blocked",
  review: "rc3_storyboard_status_review",
  failed: "rc3_storyboard_status_failed",
  ready: "rc3_storyboard_status_ready",
};

const STATUS_TONES: Record<Rc3StoryboardStatus, StatusTone> = {
  running: "running",
  blocked: "blocked",
  review: "blocked",
  failed: "failed",
  ready: "ready",
};

const FRAME_STATUS_KEYS: Record<Rc3FrameStatus, TranslationKey> = {
  queued: "rc3_storyboard_frame_status_queued",
  drawing: "rc3_storyboard_frame_status_drawing",
  done: "rc3_storyboard_frame_status_done",
  failed: "rc3_storyboard_frame_status_failed",
};

const STYLE_SOURCE_KEYS: Record<Rc3ImageSettings["stylePromptSource"], TranslationKey> = {
  imageGen: "rc3_storyboard_source_imageGen",
  brief: "rc3_storyboard_source_brief",
};

const ASPECT_SOURCE_KEYS: Record<Rc3ImageSettings["aspectSource"], TranslationKey> = {
  imageGen: "rc3_storyboard_source_imageGen",
  project: "rc3_storyboard_source_project",
  default: "rc3_storyboard_source_default",
};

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

function approvedAtLabel(frame: Rc3Frame): string {
  const at = frame.approval?.approvedAt;
  return at && typeof at.toDate === "function" ? at.toDate().toLocaleString() : "";
}

interface FrameCardProps {
  storyboardFrame: Rc3StoryboardFrame;
  frame: Rc3Frame | undefined;
  storyboard: Rc3Storyboard;
  direction: Rc3Direction;
  beatTexts: Record<string, string>;
  approver: { id: string; name: string } | null;
  redrawing: boolean;
  /** #996 D7: the storyboard was made from an older direction; frames can be read, not changed. */
  stale: boolean;
  /** #997: the edit API when the PD may edit frame text (D1, D7), else null. */
  edit: Rc3StoryboardEditApi | null;
  /** #1019: bring an earlier first frame back. */
  restore: Rc3FrameRestoreApi;
  /** #1010 D8: one reading layer per section; `showOriginal` is the section's toggle. */
  reading: PromptReadingTranslation;
  showOriginal: boolean;
  /** `following`: then the later shots of the scene, in order (intent rc3-redraws-run-out-of-order). */
  onRedraw: (shotId: string, following?: boolean) => void;
  /** The shots after this one in its scene. */
  laterShots: string[];
  /** R-1: "redraw from here, in order" only where the server draws frames in order. */
  showFollowing: boolean;
  /** Slice 4: the server compiles requests as a render contract, so a frame can be rewritten from the Direction. */
  canRecompile?: boolean;
  /** R-2: the neighbours being drawn; a redraw waits for them, because it is sent them. */
  heldBy: string[];
  onApprove: (frame: Rc3Frame) => Promise<boolean | void>;
  /** #1023 S9: this approval completes the storyboard and the run has a cap, so it also builds the plan. */
  approveStartsPlan: boolean;
  /** The cap shown on the button when `approveStartsPlan`. */
  planCap: number | null;
  /** Not the open frame: kept mounted, not shown. */
  hidden?: boolean;
  /** The readable name of an entity id (story pack names, variants told apart). */
  nameOf: (id: string) => string;
  /** #1027 S5: the direction shot this frame was written from has changed since. */
  directionChanged: boolean;
  /** #1027 S11: the direction's sheet images as they are now; undefined while the docs load. */
  assetSources: Record<string, Rc3AssetSource> | undefined;
  /** #1037 D9: each shot's on-screen texts now; undefined for a run that never had the feature. */
  sceneTexts: Record<string, Rc3SceneTexts> | undefined;
}

function FrameCard({
  storyboardFrame,
  frame,
  storyboard,
  direction,
  beatTexts,
  approver,
  redrawing,
  stale,
  edit,
  restore,
  reading,
  showOriginal,
  onRedraw,
  laterShots,
  showFollowing,
  canRecompile = false,
  heldBy,
  onApprove,
  approveStartsPlan,
  planCap,
  hidden = false,
  nameOf,
  directionChanged,
  assetSources,
  sceneTexts,
}: FrameCardProps) {
  const { t } = useLanguage();
  const [approving, setApproving] = useState(false);
  const [approveError, setApproveError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);

  const shotId = storyboardFrame.shot_id;
  const shot = direction.direction?.shots.find((s) => s.shot_id === shotId);
  const status: Rc3FrameStatus = frame?.status ?? "queued";
  const busy = status === "drawing" || (status === "queued" && Boolean(frame?.jobId));
  const approved = frame ? isRc3FrameApproved(frame, storyboard, assetSources, sceneTexts) : false;
  // #997 D4: a done image drawn from text that has since changed cannot be approved, only redrawn.
  const olderText = Boolean(frame && frame.status === "done" && frame.imageKey && !isRc3FrameImageCurrent(frame, storyboard, assetSources, sceneTexts));
  const approvedEarlier = Boolean(frame?.approval) && !approved && frame?.status === "done";
  const edited = frameDiffersFromModel(storyboard, shotId);
  const canApprove = Boolean(
    frame && frame.status === "done" && frame.imageKey && !approved && !olderText && approver && !stale
  );

  const approveSpec = rc3ApproveLabel("frame", { completesStoryboard: approveStartsPlan, lastBudgetUsd: planCap });
  const approveLabel = approveSpec.params
    ? interpolate(t(approveSpec.key), approveSpec.params)
    : t(approveSpec.key);

  const handleApprove = async () => {
    if (!frame) return;
    setApproving(true);
    setApproveError(null);
    try {
      await onApprove(frame);
    } catch (error) {
      console.error("Failed to approve RC3 frame:", error);
      setApproveError(t("rc3_storyboard_approve_failed"));
    } finally {
      setApproving(false);
    }
  };

  // A sheet's name is sometimes the id itself; then the story's own name is shown instead.
  const readable = (value: string) =>
    /^[A-Z][A-Z0-9_]*(:[A-Z0-9_]+)?$/.test(value) ? nameOf(value.replace(/^[A-Z]+:/, "")) : value;
  const sectionTitle = "mb-2 text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle";

  return (
    <li
      className={cn("min-w-0 overflow-clip rounded-3xl border border-line bg-surface-raised/40 shadow-card", hidden && "hidden")}
      data-testid={`frame-${shotId}`}
    >
      <header className="flex flex-wrap items-center gap-2.5 border-b border-line px-5 py-4">
        <h4 className="text-title-md font-semibold text-ink" title={shotId}>
          {shotLabel(t, shotId)}
        </h4>
        <span className="text-xs text-ink-muted">{t(FRAME_STATUS_KEYS[status])}</span>
        <Rc3Progress progress={frame?.progress} busy={busy} testId={`frame-progress-${shotId}`} />
        {status === "queued" && frame?.waitingFor === "previous_shot" && (
          <span className="text-xs text-ink-muted" data-testid={`frame-waiting-${shotId}`}>
            {t("rc3_storyboard_waiting_previous_shot")}
          </span>
        )}
        {status === "done" && frame?.previousShot?.shotId && (
          <span className="text-xs text-ink-muted" data-testid={`frame-after-${shotId}`}>
            {interpolate(t("rc3_storyboard_drawn_after"), { shot: frame.previousShot.shotId })}
          </span>
        )}
        {busy && <Loader2 className="h-3 w-3 animate-spin text-brand-strong" />}
        <Rc3LanguageFlag check={frame?.providerTextCheck} testId={`lang-flag-${shotId}`} />
        {edited && (
          <span className="rounded-full px-2 py-0.5 text-xs font-bold bg-brand/15 text-brand-strong">
            {t("rc3_storyboard_edit_badge")}
          </span>
        )}
        {frame?.carriedFrom && (
          <span
            className="rounded-full bg-white/[0.06] px-2 py-0.5 text-xs font-bold text-ink-muted"
            data-testid={`frame-carried-${shotId}`}
          >
            {t("rc3_carried_chip")}
          </span>
        )}
      </header>

      <div className="space-y-5 p-5">
        <div className="space-y-2">
          {frame?.imageUrl && status !== "failed" ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={frame.imageUrl} alt={shotId} loading="lazy" className="aspect-video w-full rounded-2xl border border-line bg-black object-contain" />
          ) : (
            <div className="flex aspect-video items-center justify-center rounded-2xl border border-dashed border-line-strong bg-black/40 px-4 text-center text-sm text-ink-muted">
              {status === "failed" && frame?.error ? (
                <span className="text-status-failed">
                  {frame.factGate?.status === "hold"
                    ? t("rc3_fact_frame_held")
                    : frame.errorCode === STEP3_CHANGED ? t("rc3_job_refused_step3_changed") : frame.error}
                </span>
              ) : (
                t(FRAME_STATUS_KEYS[status])
              )}
            </div>
          )}
          {frame?.imageUrl && status === "failed" && frame.error && frame.factGate?.status !== "hold" && (
            <div className="text-sm text-status-failed">
              {frame.errorCode === STEP3_CHANGED ? t("rc3_job_refused_step3_changed") : frame.error}
            </div>
          )}
          {/* Fact authority (review M6): what a held keyframe waits for, in plain words; the codes in the fold. */}
          {status === "failed" && frame?.factGate?.status === "hold" && <FactGateTasks gate={frame.factGate} />}
          {status === "failed" && edit && !editing && canRecompile && textHeldAtStep5(frame?.factGate) && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => edit.recompile(shotId)}
              disabled={edit.pending}
              data-testid={`frame-recompile-held-${shotId}`}
            >
              {t("rc3_storyboard_recompile")}
            </Button>
          )}
          {status === "done" && <ContractRemovedLine contract={frame?.renderContract} shotId={shotId} />}
          {status === "done" && <VisualQaLine check={frame?.visualQa} testId={`frame-qa-${shotId}`} />}
          {status === "done" && <RoomWarningsLine trace={frame?.envTrace} testId={`frame-room-${shotId}`} />}
          {status === "done" && frame?.redrawnFor && frame.redrawnFor.length > 0 && (
            <p className="text-xs text-ink-muted" data-testid={`frame-redrawn-${shotId}`}>
              {interpolate(t("rc3_storyboard_auto_redrawn"), { fix: frame.redrawnFor.join("; ") })}
            </p>
          )}
        </div>

        {/* The redraws, then the decision */}
        <div className="space-y-2.5">
          {directionChanged && !stale && (
            <div
              className="space-y-2 rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-3 text-sm text-status-draft"
              data-testid={`direction-changed-${shotId}`}
            >
              <p>{t("rc3_storyboard_direction_changed")}</p>
              {edit && !editing && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => edit.keep(shotId)}
                  disabled={edit.pending}
                  data-testid={`frame-keep-${shotId}`}
                >
                  {t("rc3_storyboard_keep")}
                </Button>
              )}
              {edit && !editing && canRecompile && (
                <Button
                  variant="outline"
                  size="sm"
                  className="ml-2"
                  onClick={() => edit.recompile(shotId)}
                  disabled={edit.pending}
                  data-testid={`frame-recompile-${shotId}`}
                >
                  {t("rc3_storyboard_recompile")}
                </Button>
              )}
            </div>
          )}
          {!stale && !directionChanged && (
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="outline"
                className="gap-2"
                onClick={() => onRedraw(shotId)}
                disabled={busy || redrawing || heldBy.length > 0}
                data-testid={`frame-redraw-${shotId}`}
              >
                <RefreshCw className="h-4 w-4" />
                {t("rc3_storyboard_redraw")}
              </Button>
              {showFollowing && laterShots.length > 0 && (
                <Button
                  variant="outline"
                  className="gap-2"
                  onClick={() => onRedraw(shotId, true)}
                  disabled={busy || redrawing || heldBy.length > 0}
                  title={interpolate(t("rc3_storyboard_redraw_following_hint"), { shots: laterShots.join(", ") })}
                  data-testid={`frame-redraw-following-${shotId}`}
                >
                  <RefreshCw className="h-4 w-4" />
                  {interpolate(t("rc3_storyboard_redraw_following"), { last: laterShots[laterShots.length - 1] })}
                </Button>
              )}
              {heldBy.length > 0 && (
                // R-2: a redraw is sent the shots next to it, so it waits while one of them is being drawn.
                <p role="status" className="basis-full text-xs text-ink-muted" data-testid={`frame-held-${shotId}`}>
                  {interpolate(t("rc3_storyboard_redraw_waits_for_neighbour"), {
                    shots: heldBy.map((id) => shotLabel(t, id)).join(", "),
                  })}
                </p>
              )}
            </div>
          )}
          {approved && frame?.approval ? (
            <p className="flex items-start gap-2 text-sm font-medium text-status-completed">
              <CheckCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>
                {interpolate(t("rc3_storyboard_frame_approved_by"), {
                  name: frame.approval.approvedBy.name,
                  time: approvedAtLabel(frame),
                })}
              </span>
            </p>
          ) : (
            canApprove && (
              <Button className="h-11 w-full gap-2" onClick={handleApprove} disabled={approving}>
                {approving ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle className="h-4 w-4" />}
                {approveLabel}
              </Button>
            )
          )}
          {approveError && <p className="text-sm text-status-failed">{approveError}</p>}
          {olderText && <p className="text-sm font-medium text-status-draft">{t("rc3_storyboard_edit_older_text")}</p>}
          {approvedEarlier && (
            <p className="text-sm font-medium text-status-draft">{t("rc3_storyboard_edit_approved_earlier")}</p>
          )}
        </div>

        {shot && shot.primary_beat_ids.length > 0 && (
          <section>
            <h5 className={sectionTitle}>{t("rc3_storyboard_frame_beats")}</h5>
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
        {frame?.sceneTextRefs && frame.sceneTextRefs.length > 0 && (
          <section>
            <h5 className={sectionTitle}>{t("rc3_scene_text_card")}</h5>
            <ul className="flex flex-wrap gap-3" data-testid={`frame-scene-text-${shotId}`}>
              {frame.sceneTextRefs.map((card) => {
                const url = sheetImageUrl(card.imageRef);
                return (
                  <li key={`${card.itemId}:${card.imageRef}`} className="flex items-center gap-2 text-sm text-ink">
                    {url && (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img src={url} alt={t("rc3_scene_text_card")} loading="lazy" className="h-24 w-32 rounded-xl border border-line object-cover" />
                    )}
                    <span>{card.text}</span>
                  </li>
                );
              })}
            </ul>
          </section>
        )}
        {frame?.sceneTextNoRoom && (
          <div className="text-xs text-status-draft" data-testid={`frame-scene-text-no-room-${shotId}`}>
            {t("rc3_scene_text_no_room")}
          </div>
        )}

        {edit && editing ? (
          <StoryboardFrameEditor
            frame={storyboardFrame}
            sourceKo={storyboard.textSourceKo?.[shotId]}
            edit={edit}
            onClose={() => setEditing(false)}
          />
        ) : (
          <dl className="grid gap-3">
            <div className="rounded-2xl border border-line bg-white/[0.02] px-4 py-3">
              <dt className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_storyboard_frame_start_state")}</dt>
              <dd className="mt-1">
                <Rc3ReadingText
                  text={storyboardFrame.start_state}
                  sourceKo={storyboard.textSourceKo?.[shotId]?.start_state}
                  kind="image"
                  reading={reading}
                  showOriginal={showOriginal}
                  className="text-sm leading-relaxed text-ink"
                  testId={`start-state-${shotId}`}
                />
              </dd>
            </div>
            <div className="rounded-2xl border border-line bg-white/[0.02] px-4 py-3">
              <dt className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_storyboard_frame_instruction")}</dt>
              <dd className="mt-1">
                <Rc3ReadingText
                  text={storyboardFrame.visual_instruction}
                  sourceKo={storyboard.textSourceKo?.[shotId]?.visual_instruction}
                  kind="image"
                  reading={reading}
                  showOriginal={showOriginal}
                  className="text-sm leading-relaxed text-ink"
                  testId={`visual-instruction-${shotId}`}
                />
              </dd>
            </div>
          </dl>
        )}

        {edit && !editing && (
          <div className="flex flex-wrap gap-2">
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
              {t("rc3_storyboard_edit_button")}
            </Button>
            {edited && (
              <Button variant="outline" size="sm" onClick={() => edit.reset(shotId)} disabled={edit.pending}>
                {t("rc3_storyboard_edit_reset_frame")}
              </Button>
            )}
          </div>
        )}

        <section>
          <h5 className={sectionTitle}>{t("rc3_storyboard_frame_sheets")}</h5>
          {storyboardFrame.asset_ids.length === 0 ? (
            <div className="text-sm text-ink-subtle">{t("rc3_storyboard_frame_no_sheets")}</div>
          ) : (
            <ul className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
              {storyboardFrame.asset_ids.map((assetId) => {
                const source = direction.assetSources[assetId];
                const url = sheetImageUrl(source?.imageRef);
                return (
                  <li key={assetId} className="overflow-hidden rounded-2xl border border-line bg-black/30">
                    <div className="flex aspect-[4/3] items-center justify-center bg-black/40">
                      {url && (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img src={url} alt={source?.name ?? assetId} loading="lazy" className="h-full w-full object-cover" />
                      )}
                    </div>
                    <div className="space-y-0.5 px-3 py-2">
                      <div className="text-xs font-medium text-ink">{readable(source?.name ?? assetId)}</div>
                      <div className="truncate font-mono text-[10px] text-ink-subtle">{assetId}</div>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
          {frame && frame.missing.length > 0 && (
            <ul className="mt-2 flex flex-wrap gap-1.5">
              {frame.missing.map((id) => (
                <li key={id} className="rounded-lg border border-status-draft/25 bg-status-draft/[0.08] px-2 py-1 font-mono text-xs text-status-draft">
                  {interpolate(t("rc3_storyboard_frame_no_sheet"), { id })}
                </li>
              ))}
            </ul>
          )}
        </section>

        {frame && <StoryboardFrameHistory frame={frame} storyboard={storyboard} stale={stale} restore={restore} />}
        {edited && <StoryboardFrameOriginal storyboard={storyboard} shotId={shotId} />}
        {edit && <StoryboardEditErrors edit={edit} shotId={shotId} />}
      </div>
    </li>
  );
}

/** Slice 6: the outputs the storyboard page lists (the clips and finished videos are listed with the video plan). */
const STORYBOARD_SYNC_LAYERS = ["direction", "frame", "keyframe"] as const;

interface StoryboardDetailProps {
  projectId: string;
  run: Rc3Run;
  direction: Rc3Direction;
  storyboard: Rc3Storyboard;
  approver: { id: string; name: string } | null;
  /** #991 D5: false when a stepper step hosts this section alone, so it renders no child section. */
  nested?: boolean;
}

function StoryboardDetail({ projectId, run, direction, storyboard, approver, nested = true }: StoryboardDetailProps) {
  const { t } = useLanguage();
  // R-1, R-2: whether frames are drawn in order, and whether a redraw is sent its neighbours.
  const config = useRc3Config();
  const [frames, setFrames] = useState<Rc3Frame[]>([]);
  const [submittingShot, setSubmittingShot] = useState<string | null>(null);
  const [frameError, setFrameError] = useState<string | null>(null);
  const [plans, setPlans] = useState<Rc3VideoPlan[]>([]);
  const [confirmingReset, setConfirmingReset] = useState(false);
  const [showOriginal, setShowOriginal] = useState(false);
  // The frame open beside the grid; the first one still waiting for the PD until they pick.
  const [openShotId, setOpenShotId] = useState<string | null>(null);
  const reading = usePromptReadingTranslation(projectId);
  const { start: startAuto, error: autoError, clearError: clearAutoError } = useRc3AutoStart({ projectId });

  useEffect(() => {
    setFrames([]);
    return subscribeToRc3Frames(projectId, run.id, direction.id, storyboard.id, setFrames);
  }, [projectId, run.id, direction.id, storyboard.id]);

  // #997 D7: a running video plan blocks frame edits, so the page needs to see the plans.
  useEffect(() => {
    setPlans([]);
    return subscribeToRc3VideoPlans(projectId, run.id, direction.id, storyboard.id, setPlans);
  }, [projectId, run.id, direction.id, storyboard.id]);

  const editApi = useRc3StoryboardEdit({
    projectId,
    runId: run.id,
    directionId: direction.id,
    storyboardId: storyboard.id,
    baseDigest: storyboard.storyboardDigest,
  });
  // R0.3: shots whose frame does not use its scene's background, each with its explicit repair.
  const bindingApi = useRc3StoryboardBinding({
    projectId,
    runId: run.id,
    directionId: direction.id,
    storyboardId: storyboard.id,
    baseDigest: storyboard.storyboardDigest,
  });
  const restoreApi = useRc3FrameRestore({
    projectId,
    runId: run.id,
    directionId: direction.id,
    storyboardId: storyboard.id,
  });
  const editable = isRc3StoryboardEditable(storyboard, direction, run, plans);
  const assetSources = useRc3LiveAssetSources(projectId, direction);
  const sceneTexts = rc3SceneTextsForRun(run, direction.direction);
  // #1027 S5: frames whose own direction shot changed since they were written.
  const directionChangedShots = new Set(rc3DirectionChangedShots(direction, storyboard));

  const handleJobUpdate = useCallback((update: Rc3FrameJobUpdate) => {
    if (update.status === "failed" || update.status === "cancelled") {
      // Fact authority (review M6): a fact hold is named in plain words (its tasks show on the shot's card).
      const held = String(update.error ?? "").startsWith("FACT_GATE_HOLD");
      setFrameError(`${update.shotId ? shotLabel(t, update.shotId) : ""}: ${held ? t("rc3_fact_frame_held") : (update.error ?? update.status)}`);
    }
  }, [t]);

  const { submitJob, pendingCompletedUpdates, clearPendingUpdates } = useRc3FrameOrchestrator({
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

  const handleRedraw = async (shotId: string, following = false) => {
    setSubmittingShot(shotId);
    setFrameError(null);
    const response = following ? await submitJob(shotId, { redrawFollowing: true }) : await submitJob(shotId);
    setSubmittingShot(null);
    if (!response.success) setFrameError(`${shotId}: ${response.error ?? ""}`);
  };

  // #1026 S10: a plan that still fits the storyboard covers a re-approval, so nothing new starts.
  const planCap = rc3HasCurrentPlan(plans, storyboard) ? null : rc3AutoPlanCap(run.lastBudgetUsd);

  const handleApprove = async (frame: Rc3Frame) => {
    if (!approver || !frame.imageKey || !storyboard.storyboardDigest) return false;
    clearAutoError();
    // Decide from the frames on screen plus this one, before the write lands (#1023 S7).
    const startsPlan = planCap !== null && !stale && completesRc3Storyboard(storyboard, frames, frame.shotId, assetSources, sceneTexts);
    await markRc3FrameApproved(
      projectId,
      run.id,
      direction.id,
      storyboard.id,
      frame.shotId,
      frame.imageKey,
      storyboard.storyboardDigest,
      approver
    );
    // The approval is saved; starting the plan is best effort and never undoes it (#1023 R3, R7).
    if (startsPlan) {
      await startAuto("plan", { runId: run.id, directionId: direction.id, storyboardId: storyboard.id }, planCap);
    }
    return true;
  };

  const beatTexts = beatTextById(run.script);
  const showGrid = storyboard.status === "ready" && storyboard.checkErrors.length === 0 && storyboard.storyboard !== null;
  const stale = !isRc3StoryboardCurrent(storyboard, direction);
  const allApproved = showGrid && !stale && isRc3StoryboardApproved(storyboard, frames, assetSources, sceneTexts);
  const settings = storyboard.imageSettings;

  // Audit P2.2 (UX-13): names, never raw ids; a child and an adult stay apart.
  const entities = ((run.storyPack as { entities?: Array<{ entity_id: string; display_name?: string }> } | null)?.entities) ?? [];
  const labels = entityLabels(entities, (token) => variantWord(t, token));
  const nameOf = (id: string) => labels[id] ?? spellId(id);

  // What each frame needs from the PD, for the grid badges and the counts (display only).
  const boardFrames = storyboard.storyboard?.frames ?? [];
  const frameOf = (shotId: string) => frames.find((f) => f.shotId === shotId);
  // R-2: with neighbour redraws, a frame that has an image waits while a scene neighbour is being drawn (the
  // backend's own lock, mirrored so the button says why instead of failing).
  const heldBy = (shotId: string): string[] => {
    if (!config?.neighbourRedraw || !frameOf(shotId)?.imageKey) return [];
    return sceneNeighbours(direction, shotId).filter((id) => {
      const neighbour = frameOf(id);
      return neighbour?.status === "drawing" || (neighbour?.status === "queued" && Boolean(neighbour.jobId));
    });
  };
  type FrameState = "approved" | "review" | "failed" | "busy" | "waiting";
  const frameState = (shotId: string): FrameState => {
    const frame = frameOf(shotId);
    if (!frame) return "waiting";
    if (frame.status === "failed") return "failed";
    if (frame.status === "drawing" || (frame.status === "queued" && frame.jobId)) return "busy";
    // Judged as the card judges it: a frame drawn from an older sheet or text is not approved (#1027 S11, #1037 D9).
    if (frame.status === "done") return isRc3FrameApproved(frame, storyboard, assetSources, sceneTexts) ? "approved" : "review";
    return "waiting";
  };
  const counts = boardFrames.reduce(
    (acc, f) => {
      acc[frameState(f.shot_id)] += 1;
      return acc;
    },
    { approved: 0, review: 0, failed: 0, busy: 0, waiting: 0 } as Record<FrameState, number>
  );
  const firstOpen = boardFrames.find((f) => frameState(f.shot_id) !== "approved") ?? boardFrames[0];
  const activeShotId =
    openShotId && boardFrames.some((f) => f.shot_id === openShotId) ? openShotId : (firstOpen?.shot_id ?? null);
  const STATE_BADGE: Record<FrameState, { icon: typeof CheckCircle; className: string; tone: StatusTone }> = {
    approved: { icon: CheckCircle, className: "bg-status-completed text-white", tone: "ready" },
    review: { icon: AlertCircle, className: "bg-status-draft text-canvas", tone: "blocked" },
    failed: { icon: XCircle, className: "bg-status-failed text-white", tone: "failed" },
    busy: { icon: Loader2, className: "bg-brand text-white", tone: "running" },
    waiting: { icon: Clock, className: "bg-surface-overlay text-ink-muted", tone: "neutral" },
  };
  const stateText = (state: FrameState) =>
    t(
      state === "approved"
        ? "rc3_storyboard_state_approved"
        : state === "review"
          ? "rc3_storyboard_state_review"
          : state === "failed"
            ? "rc3_storyboard_state_failed"
            : state === "busy"
              ? "rc3_storyboard_state_drawing"
              : "rc3_storyboard_state_waiting"
    );

  // The review panel only when it has something to say; a clean storyboard gets one line in the summary.
  // Fact authority: the fact check's tasks replace its raw codes in the checks list (the codes stay in the task's fold).
  const factTasks = storyboard.factGate?.tasks ?? [];
  const shownCheckErrors = factTasks.length > 0 ? storyboard.checkErrors.filter((code) => !code.startsWith("FACT_")) : storyboard.checkErrors;
  const reviewHasContent = Boolean(
    autoError ||
      factTasks.length > 0 ||
      storyboard.error ||
      storyboard.issues.length > 0 ||
      storyboard.checkErrors.length > 0 ||
      storyboard.reviewOverride ||
      storyboard.status === "review" ||
      stale ||
      frameError
  );

  return (
    <div className="space-y-5">
      {/* Where the storyboard stands */}
      <div className="flex flex-wrap items-center gap-2.5 rounded-3xl border border-line bg-surface-raised/30 px-5 py-3.5 shadow-card">
        <StatusPill tone={STATUS_TONES[storyboard.status]}>{t(STATUS_KEYS[storyboard.status])}</StatusPill>
        {stale && (
          <span className="rounded-full px-2.5 py-1 text-xs font-semibold bg-status-draft/15 text-status-draft">
            {t("rc3_direction_edit_storyboard_stale")}
          </span>
        )}
        {allApproved && (
          <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-status-completed">
            <CheckCircle className="h-4 w-4" />
            {t("rc3_storyboard_approved")}
          </span>
        )}
        {showGrid && (
          <span className="flex flex-wrap items-center gap-1.5">
            <span className="rounded-full border border-line bg-white/[0.04] px-2.5 py-1 text-xs font-medium tabular-nums text-ink-muted">
              {interpolate(t("rc3_storyboard_count_total"), { n: String(boardFrames.length) })}
            </span>
            {(["approved", "review", "failed", "busy"] as const).map((state) =>
              counts[state] > 0 ? (
                <span key={state} className="inline-flex items-center gap-1.5 rounded-full border border-line bg-white/[0.04] px-2.5 py-1 text-xs font-medium tabular-nums text-ink-muted">
                  <StatusDot tone={STATE_BADGE[state].tone} className="animate-none" />
                  {interpolate(t(`rc3_storyboard_count_${state}` as TranslationKey), { n: String(counts[state]) })}
                </span>
              ) : null
            )}
          </span>
        )}
        {!reviewHasContent && storyboard.storyboard && (
          <span className="inline-flex items-center gap-1.5 text-xs font-medium text-status-completed">
            <CheckCircle className="size-3.5" aria-hidden />
            {t("rc3_storyboard_check_clean")}
          </span>
        )}
        {storyboard.autoStart?.approvedBy && (
          <span className="text-xs text-ink-muted">
            {interpolate(t("rc3_auto_started_by"), { name: storyboard.autoStart.approvedBy.name })}
          </span>
        )}
        {showGrid && (
          <span className="ml-auto">
            <Rc3ShowOriginalToggle reading={reading} value={showOriginal} onChange={setShowOriginal} />
          </span>
        )}
      </div>

      {/* E-04c (AC-R4): made from other approved character details than its direction; only while the switch is on. */}
      <Step3StoryboardMark step3Planning={storyboard.step3Planning} nameOf={nameOf} />

      {/* Slice 6: what here was made from approved details that changed since; only while the switch is on. */}
      <FactSyncPanel
        enabled={Boolean(config?.factSync)}
        projectId={projectId}
        runId={run.id}
        directionId={direction.id}
        storyboardId={storyboard.id}
        layers={STORYBOARD_SYNC_LAYERS}
        refresh={`${storyboard.storyboardDigest ?? ""}|${frames.map((frame) => `${frame.shotId}:${frame.imageKey ?? ""}`).join(",")}`}
        onResync={editApi.resync}
        testId="storyboard-fact-sync"
      />

      {/* Review: problems, notes and the way past a review */}
      {reviewHasContent && (
      <Panel title={t("rc3_ws_checks")} icon={ShieldCheck}>
        <div className="space-y-4">
          {autoError && (
            <div role="alert" className="text-sm text-status-failed">
              {rc3AutoStartErrorText(autoError, t, { stage: t("rc3_step_pick_video_plan"), step: t("rc3_step_pick_video_plan") })}
            </div>
          )}
          {storyboard.error && (
            <div className="rounded-xl border border-status-failed/30 bg-status-failed/10 px-3 py-2.5 text-sm text-status-failed">
              <span className="font-semibold">{t("rc3_script_error")}</span>
              {storyboard.error.stage ? <span className="font-mono text-xs"> ({storyboard.error.stage})</span> : null}:{" "}
              {storyboard.errorCode === STEP3_CHANGED ? t("rc3_job_refused_step3_changed") : storyboard.error.message}
            </div>
          )}
          <FactGateTasks gate={storyboard.factGate} onOpenShot={showGrid ? setOpenShotId : undefined} />
          {storyboard.storyboard &&
            (shownCheckErrors.length > 0 ? (
              <section className="space-y-2">
                <h5 className="text-xs font-semibold uppercase tracking-[0.08em] text-status-failed">{t("rc3_storyboard_check_errors")}</h5>
                <ul className="flex flex-wrap gap-1.5">
                  {shownCheckErrors.map((code) => (
                    <li key={code} className="rounded-lg border border-status-failed/25 bg-status-failed/10 px-2 py-1 font-mono text-xs text-status-failed">
                      {code}
                    </li>
                  ))}
                </ul>
              </section>
            ) : (
              <p className="flex items-center gap-2 text-sm font-medium text-status-completed">
                <CheckCircle className="size-4 shrink-0" aria-hidden />
                {t("rc3_storyboard_check_clean")}
              </p>
            ))}
          {storyboard.storyboard && (
            <BackgroundBindingPanel
              details={storyboard.checkDetails ?? []}
              exceptions={storyboard.bindingExceptions ?? {}}
              pendingShotId={bindingApi.pendingShotId}
              errorCode={bindingApi.errorCode}
              onRepair={(shotId, action, reason) => bindingApi.bind(shotId, action, reason)}
            />
          )}
          <IssueList title={t("rc3_storyboard_issues")} issues={storyboard.issues} />
          <ReviewContinue
            kind="storyboard"
            status={storyboard.status}
            checkErrorCount={storyboard.checkErrors.length}
            hasResult={Boolean(storyboard.storyboard)}
            override={storyboard.reviewOverride}
            projectId={projectId}
            runId={run.id}
            directionId={direction.id}
            storyboardId={storyboard.id}
            testId="storyboard-review"
          />
          {stale && (
            <p role="note" className="rounded-xl border border-status-draft/25 bg-status-draft/[0.08] px-3 py-2.5 text-sm text-status-draft">
              {t("rc3_direction_edit_storyboard_stale_note")}
            </p>
          )}
          {frameError && <p className="text-sm text-status-failed">{frameError}</p>}
        </div>
      </Panel>
      )}

      {showGrid && storyboard.storyboard && (
        <section className="space-y-4">
          {editable && <p className="px-1 text-sm text-ink-muted">{t("rc3_storyboard_edit_intro")}</p>}
          {editable && editApi.conflict && (
            <div role="alert" className="rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-3 text-sm text-status-draft">
              {t("rc3_storyboard_edit_conflict")}
            </div>
          )}
          <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_30rem]">
            {/* Every first frame, at a glance */}
            <nav aria-label={t("rc3_storyboard_frames")} className="rounded-3xl border border-line bg-surface-raised/30 p-3 shadow-card">
              <h3 className="flex items-center justify-between px-2 pb-3 pt-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-ink-subtle">
                <span className="inline-flex items-center gap-2">
                  <LayoutGrid aria-hidden className="size-3.5 text-brand-strong" />
                  {t("rc3_storyboard_frames")}
                </span>
              </h3>
              <ul className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 2xl:grid-cols-4">
                {boardFrames.map((storyboardFrame) => {
                  const shotId = storyboardFrame.shot_id;
                  const frame = frameOf(shotId);
                  const state = frameState(shotId);
                  const badge = STATE_BADGE[state];
                  const BadgeIcon = badge.icon;
                  const active = shotId === activeShotId;
                  return (
                    <li key={shotId}>
                      <button
                        type="button"
                        aria-pressed={active}
                        aria-label={`${shotLabel(t, shotId)}, ${stateText(state)}`}
                        title={shotId}
                        onClick={() => setOpenShotId(shotId)}
                        className={cn(
                          "group relative block aspect-video w-full overflow-hidden rounded-2xl border bg-black/50 outline-none transition-[border-color,box-shadow] duration-200 focus-visible:ring-2 focus-visible:ring-brand-strong/60",
                          active ? "border-brand-strong shadow-[0_0_0_2px_rgb(var(--m-brand-strong)/0.45)]" : "border-line hover:border-white/25"
                        )}
                      >
                        {frame?.imageUrl && frame.status !== "failed" ? (
                          // eslint-disable-next-line @next/next/no-img-element
                          <img src={frame.imageUrl} alt="" loading="lazy" className="h-full w-full object-cover transition-transform duration-500 group-hover:scale-[1.03]" />
                        ) : (
                          <span className="flex h-full items-center justify-center text-ink-subtle">
                            <ImageIcon aria-hidden className="size-6" strokeWidth={1.5} />
                          </span>
                        )}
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

            {/* The open frame. Every frame stays mounted (as before); only the open one is shown. */}
            <ul className="min-w-0 xl:sticky xl:top-[var(--ws-sticky-top,0px)] xl:max-h-[calc(100vh-16rem)] xl:overflow-y-auto xl:overscroll-contain xl:rounded-3xl [scrollbar-color:rgb(255_255_255/0.15)_transparent] [scrollbar-width:thin]">
              {boardFrames.map((storyboardFrame) => (
                <FrameCard
                  key={storyboardFrame.shot_id}
                  storyboardFrame={storyboardFrame}
                  frame={frameOf(storyboardFrame.shot_id)}
                  storyboard={storyboard}
                  direction={direction}
                  beatTexts={beatTexts}
                  approver={approver}
                  redrawing={submittingShot === storyboardFrame.shot_id}
                  stale={stale}
                  edit={editable ? editApi : null}
                  restore={restoreApi}
                  reading={reading}
                  showOriginal={showOriginal}
                  onRedraw={handleRedraw}
                  laterShots={laterShotsInScene(direction, storyboardFrame.shot_id)}
                  showFollowing={Boolean(config?.sequentialKeyframes)}
                  canRecompile={Boolean(config?.renderContract)}
                  heldBy={heldBy(storyboardFrame.shot_id)}
                  onApprove={handleApprove}
                  approveStartsPlan={
                    planCap !== null && !stale && completesRc3Storyboard(storyboard, frames, storyboardFrame.shot_id, assetSources, sceneTexts)
                  }
                  planCap={planCap}
                  hidden={storyboardFrame.shot_id !== activeShotId}
                  nameOf={nameOf}
                  directionChanged={directionChangedShots.has(storyboardFrame.shot_id)}
                  assetSources={assetSources}
                  sceneTexts={sceneTexts}
                />
              ))}
            </ul>
          </div>

          {((editable && storyboard.edited) || (storyboard.edits?.length ?? 0) > 0) && (
            <Panel title={t("rc3_direction_edits_title")} icon={PencilLine}>
              <div className="space-y-3">
                {editable && storyboard.edited && (
                  <div className="flex flex-wrap items-center gap-2">
                    {confirmingReset ? (
                      <>
                        <span className="text-sm text-ink-muted">{t("rc3_storyboard_edit_reset_all_confirm")}</span>
                        <Button
                          size="sm"
                          onClick={async () => {
                            const result = await editApi.reset();
                            if (result.success) setConfirmingReset(false);
                          }}
                          disabled={editApi.pending}
                        >
                          {t("rc3_storyboard_edit_reset_all_yes")}
                        </Button>
                        <Button variant="outline" size="sm" onClick={() => setConfirmingReset(false)}>
                          {t("rc3_storyboard_edit_cancel")}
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
                        {t("rc3_storyboard_edit_reset_all")}
                      </Button>
                    )}
                    <StoryboardEditErrors edit={editApi} shotId={null} />
                  </div>
                )}
                {(storyboard.edits?.length ?? 0) > 0 && <StoryboardEditLog edits={storyboard.edits ?? []} />}
              </div>
            </Panel>
          )}
        </section>
      )}

      {nested && showGrid && !stale && (
        <VideoSection projectId={projectId} run={run} direction={direction} storyboard={storyboard} frames={frames}
          approver={approver} />
      )}

      {(storyboard.calls.length > 0 || storyboard.model || settings) && (
        <Disclosure title={t("rc3_script_calls")} icon={Cpu}>
          {storyboard.model && (
            <p className="border-b border-line px-5 py-3 text-xs text-ink-subtle">
              {t("rc3_script_model")}: <span className="font-mono text-ink-muted">{storyboard.model.provider} / {storyboard.model.model}</span>
            </p>
          )}
          {settings && (
            <section className="space-y-1 border-b border-line px-5 py-3 text-xs text-ink-muted">
              <h5 className="font-semibold text-ink">{t("rc3_storyboard_image_settings")}</h5>
              <div>
                {t("rc3_storyboard_style")}: <span className="font-mono">{settings.stylePrompt}</span>{" "}
                <span className="text-ink-subtle">({t(STYLE_SOURCE_KEYS[settings.stylePromptSource])})</span>
              </div>
              <div>
                {t("rc3_storyboard_aspect")}: <span className="font-mono">{settings.aspectRatio}</span>{" "}
                <span className="text-ink-subtle">({t(ASPECT_SOURCE_KEYS[settings.aspectSource])})</span>
              </div>
            </section>
          )}
          <ul className="divide-y divide-line text-sm text-ink-muted">
            {storyboard.calls.map((call) => {
              const url = rc3CallUrl(call.s3Key);
              return (
                <li key={call.s3Key} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-3">
                  <span className="text-ink">{t("rc3_storyboard_call")}</span>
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

interface StoryboardSectionProps {
  projectId: string;
  run: Rc3Run;
  /** A direction the PD approved; the parent shows this section only then. */
  direction: Rc3Direction;
  /** The session user, written as the approver; null disables approving. */
  approver: { id: string; name: string } | null;
  /** #991 D5: false when a stepper step hosts this section alone, so it renders no child section. */
  nested?: boolean;
}

/**
 * RC3 Storyboard (#982): runs 05 on an approved direction, lists the storyboards of the
 * direction and shows the selected one's first frames per shot. The backend draws the frames;
 * the PD redraws single shots and approves each one here. Approvals are written by this page,
 * never by the backend.
 */
export function StoryboardSection({ projectId, run, direction, approver, nested = true }: StoryboardSectionProps) {
  const { t } = useLanguage();
  // Merge of integration/rc4-redesign (owner decision 2026-11-24): frames carry over only with #1027 on.
  const perShotCurrency = Boolean(useRc3Config()?.perShotCurrency);
  const [storyboards, setStoryboards] = useState<Rc3Storyboard[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [jobError, setJobError] = useState<string | null>(null);

  useEffect(() => {
    setStoryboards([]);
    setSelectedId(null);
    return subscribeToRc3Storyboards(projectId, run.id, direction.id, setStoryboards);
  }, [projectId, run.id, direction.id]);

  const handleJobUpdate = useCallback((update: Rc3StoryboardJobUpdate) => {
    if (update.status === "failed" || update.status === "cancelled") {
      setJobError(update.error ?? update.status);
    }
  }, []);

  const { submitJob, cancelJob, pendingCompletedUpdates, clearPendingUpdates } = useRc3StoryboardOrchestrator({
    projectId,
    runId: run.id,
    directionId: direction.id,
    onJobUpdate: handleJobUpdate,
  });

  // Jobs that finished while this page was closed: apply once, then clear.
  useEffect(() => {
    if (pendingCompletedUpdates.length === 0) return;
    pendingCompletedUpdates.forEach(handleJobUpdate);
    clearPendingUpdates();
  }, [pendingCompletedUpdates, handleJobUpdate, clearPendingUpdates]);

  const selected = storyboards.find((storyboard) => storyboard.id === selectedId) ?? storyboards[0] ?? null;
  const running = selected?.status === "running";
  // E-04c (E04B-D3): the direction's mark names people in the story's words, as the storyboard below does.
  const labels = useMemo(() => {
    const entities = ((run.storyPack as { entities?: Array<{ entity_id: string; display_name?: string }> } | null)?.entities) ?? [];
    return entityLabels(entities, (token) => variantWord(t, token));
  }, [run.storyPack, t]);
  const nameOf = (id: string) => labels[id] ?? spellId(id);
  // #1027 S8: a shot that shows a beat note blocks the storyboard run (the audit put S3 above 30%).
  const beatNoteShots = rc3BeatsChanged(direction, run.script);
  const canRun =
    !submitting && !storyboards.some((storyboard) => storyboard.status === "running") && beatNoteShots.length === 0;

  const handleRun = async () => {
    setSubmitting(true);
    setSubmitError(null);
    setJobError(null);
    const response = await submitJob();
    setSubmitting(false);
    if (!response.success) {
      setSubmitError(response.error ?? "");
      return;
    }
    if (response.jobId) setSelectedId(response.jobId);
  };

  return (
    <section className="space-y-5" data-testid="storyboard-section">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-3xl border border-line bg-surface-raised/30 px-5 py-3.5 shadow-card">
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          <h4 className="text-small font-semibold text-ink">{t("rc3_storyboard_title")}</h4>
          {storyboards.length > 0 && (
            <div role="group" aria-label={t("rc3_storyboard_list")} className="flex flex-wrap gap-1.5">
              {storyboards.map((storyboard, index) => {
                const active = storyboard.id === selected?.id;
                return (
                  <button
                    key={storyboard.id}
                    type="button"
                    aria-pressed={active}
                    onClick={() => setSelectedId(storyboard.id)}
                    className={cn(
                      "inline-flex h-8 items-center gap-1.5 rounded-full border px-3 font-mono text-xs outline-none transition-colors focus-visible:ring-2 focus-visible:ring-brand-strong/60",
                      active ? "border-transparent bg-brand text-white" : "border-line-strong bg-white/[0.03] text-ink-muted hover:text-ink"
                    )}
                  >
                    <StatusDot tone={STATUS_TONES[storyboard.status]} className={active ? "bg-white" : undefined} />
                    #{storyboards.length - index}
                  </button>
                );
              })}
            </div>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {submitError && <span className="text-sm text-status-failed">{submitError}</span>}
          {jobError && (
            <span className="text-sm text-status-failed">
              {t("rc3_script_job_failed")}: {jobError}
            </span>
          )}
          {running && selected && (
            <Button variant="outline" onClick={() => cancelJob(selected.jobId)}>
              {t("rc3_storyboard_cancel")}
            </Button>
          )}
          <Button variant={storyboards.length === 0 ? "default" : "outline"} className="gap-2" onClick={handleRun} disabled={!canRun}>
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
            {submitting ? t("rc3_storyboard_running") : t("rc3_storyboard_run")}
          </Button>
        </div>
      </div>

      {/* E-04c (E04B-D3): the direction this storyboard draws from was started past the character approval check. */}
      <Step3DirectionMark step3Gate={direction.step3Gate} nameOf={nameOf} />

      {beatNoteShots.length > 0 && (
        <p className="text-sm font-medium text-amber-700 dark:text-amber-300" data-testid="storyboard-beats-block">
          {interpolate(t("rc3_storyboard_beats_block"), { shots: beatNoteShots.join(", ") })}
        </p>
      )}
      {perShotCurrency && storyboards.length > 0 && canRun && (
        <p className="text-sm text-gray-500 dark:text-gray-400" data-testid="storyboard-carry-line">
          {t("rc3_storyboard_carry_line")}
        </p>
      )}

      {storyboards.length === 0 ? (
        <div className="flex min-h-[14rem] flex-col items-center justify-center gap-3 rounded-3xl border border-dashed border-line-strong bg-white/[0.015] px-6 py-10 text-center">
          <span aria-hidden className="flex size-12 items-center justify-center rounded-2xl bg-brand/15 text-brand-strong [&_svg]:size-5">
            <LayoutGrid />
          </span>
          <p className="max-w-sm text-sm text-ink-muted">{t("rc3_storyboard_none")}</p>
        </div>
      ) : (
        selected && (
          <StoryboardDetail
            key={selected.id}
            projectId={projectId}
            run={run}
            direction={direction}
            storyboard={selected}
            approver={approver}
            nested={nested}
          />
        )
      )}
    </section>
  );
}
