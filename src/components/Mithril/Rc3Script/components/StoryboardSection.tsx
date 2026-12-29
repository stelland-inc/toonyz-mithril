"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { STEP3_CHANGED } from "@/lib/credits/refusal";
import { Rc3Progress } from "./Rc3Progress";
import { AlertCircle, AlertTriangle, CheckCircle, Clock, Cpu, ExternalLink, ImageIcon, LayoutGrid, Loader2, PencilLine, Play, RefreshCw, ShieldCheck, XCircle } from "lucide-react";
import { cn } from "@/ui";
import { Disclosure, FollowColumn, Panel, ReviewPanel, StatusDot, StatusPill, ToolbarRow, type StatusTone } from "@/features/studio/Workspace";
import { showBelow, useFixReveal } from "@/lib/nav/useFixReveal";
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
import type { ReadState } from "../../services/firestore/liveList";
import { ReadStateBox } from "./ReadStateBox";
import type {
  Rc3AssetSource,
  Rc3Direction,
  Rc3Frame,
  Rc3FrameStatus,
  Rc3ImageSettings,
  Rc3Issue,
  Rc3Run,
  Rc3ShotReasons,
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
import { KeyframeStartPanel } from "./KeyframeStartPanel";
import { useRc3KeyframeStart } from "../hooks/useRc3KeyframeStart";
import { formatSpendLabel } from "@/lib/credits/format";
import { FactSyncPanel } from "./FactSyncPanel";
import { ContractRemovedLine } from "./ContractRemovedLine";
import { APPROVED_POSITIONS, ApprovedPictureHeld, ApprovedPictureLine, approvedPictureError } from "./ApprovedPictureLine";
import { RoomWarningsLine } from "./RoomWarningsLine";
import { FrameReasonsList } from "./FrameReasonsList";
import { useRc3FrameReasons } from "../hooks/useRc3FrameReasons";
import { canAccept, needsLook } from "../utils/frameReasons";
import { useRc3AutoStart } from "../hooks/useRc3AutoStart";
import { useRc3LiveAssetSources } from "../hooks/useRc3LiveAssetSources";
import { completesRc3Storyboard, rc3ApproveLabel, rc3AutoPlanCap, rc3HasCurrentPlan, rc3AutoStartErrorText } from "../utils/autoStart";
import { useRc3FrameRestore } from "../hooks/useRc3FrameRestore";
import { frameApprovalLabels } from "../utils/revision";
import { StoryboardFrameHistory, type Rc3FrameRestoreApi } from "./StoryboardFrameHistory";
import { Rc3LanguageFlag, Rc3ReadingText, Rc3ShowOriginalToggle } from "./Rc3Reading";
import { VisualQaLine } from "./VisualQaLine";
import { VisualFactsLine } from "./VisualFactsLine";
import { QualityReportLine } from "./QualityReportLine";
import { frameDiffersFromModel, isRc3StoryboardEditable, shotMovement } from "../utils/storyboard";
import {
  StoryboardEditErrors,
  StoryboardEditLog,
  StoryboardFrameEditor,
  FrameMovement,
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
import { pageDateTime } from "../utils/pageDate";
import { useRc3Config } from "@/lib/rc3/useRc3Config";
import { useImageModelSetting } from "../../MithrilContext";
import { DrawnWith, IMAGE_MODEL_NAMES } from "./DrawnWith";
import ImageModelField, { SwitchToNanoBanana } from "./ImageModelField";
import { VideoSection } from "./VideoSection";
import { ReviewContinue } from "./ReviewContinue";
import { PromptSources, type Rc3PromptSource } from "./PromptSources";
import { IssueList, TechnicalDetails } from "./DirectionReviewRail";
import { actionFailureText, jobFailureText, saidNotNow } from "@/lib/credits/refusal";

/** The frame's `errorCode` when the picture before it failed its check and the shots after it were not drawn. */
const PREVIOUS_SHOT_WRONG = "previous_shot_wrong";
/** CD-109's stopping findings in plain words, by code. */
const HELD_REASONS: Record<string, TranslationKey> = {
  STEP45_DIRECTION_DOOR_STATE: "rc3_storyboard_held_direction_door",
  STEP45_STORYBOARD_DOOR_STATE: "rc3_storyboard_held_frame_door",
  STEP45_STORYBOARD_SHOT_SIZE: "rc3_storyboard_held_shot_size",
  STEP45_STORYBOARD_CAMERA_ANGLE: "rc3_storyboard_held_camera_angle",
};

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
  project: "rc3_storyboard_source_project",
  imageGen: "rc3_storyboard_source_imageGen",
  brief: "rc3_storyboard_source_brief",
};

const ASPECT_SOURCE_KEYS: Record<Rc3ImageSettings["aspectSource"], TranslationKey> = {
  imageGen: "rc3_storyboard_source_imageGen",
  project: "rc3_storyboard_source_project",
  default: "rc3_storyboard_source_default",
};

// #1120: with the server's reasons on the card, it words these itself (and may have dropped one for this picture).
const REASON_WARNINGS = ["STAGING_NOT_SENT", "BACKGROUND_PEOPLE_CHECK_FAILED", "FAR_SIDE_HAS_NO_PICTURE"];


function approvedAtLabel(frame: Rc3Frame): string {
  const at = frame.approval?.approvedAt;
  return at && typeof at.toDate === "function" ? pageDateTime(at.toDate()) : "";
}

interface FrameCardProps {
  /** Where each part of the shot's next picture comes from (Step 3, Step 4), and what still waits for a yes. */
  sources?: Rc3PromptSource[];
  storyboardFrame: Rc3StoryboardFrame;
  frame: Rc3Frame | undefined;
  storyboard: Rc3Storyboard;
  direction: Rc3Direction;
  beatTexts: Record<string, string>;
  approver: { id: string; name: string } | null;
  redrawing: boolean;
  /** The job this frame was drawn by, when it is known to be gone (the server's readiness). */
  lostJobId?: string;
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
  /** The shots after this one in its scene that "redraw from here" draws: the ones with a picture, or started. */
  laterShots: string[];
  /** What one picture is estimated at; absent until the server says. */
  frameUsd?: number;
  /** #1200: offered when this shot's drawing failed. */
  switchModel?: React.ReactNode;
  /** R-1: "redraw from here, in order" only where the server draws frames in order. */
  showFollowing: boolean;
  /** Slice 4: the server compiles requests as a render contract, so a frame can be rewritten from the Direction. */
  canRecompile?: boolean;
  /** R-2: the neighbours being drawn; a redraw waits for them, because it is sent them. */
  heldBy: string[];
  /** The fact check holds this shot: it cannot be drawn until its reasons (listed above the frames) are settled. */
  onHold?: boolean;
  /** #1120: `changed` when the server found a reason the card had not shown; nothing was approved. */
  onApprove: (frame: Rc3Frame) => Promise<boolean | void | "changed">;
  /** #1120: the server's reasons for this frame's picture; undefined while off or not yet read. */
  shotReasons?: Rc3ShotReasons;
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
  /** Slice 5: accept the shot's current picture as it is against its fact check; resolves to an error or null. */
  onAcceptFacts?: (shotId: string, imageKey: string, reason: string) => Promise<string | null>;
  /** The other frames of this shot's scene, in story order: the quality report compares the people across them. */
  sceneFrames?: { shotId: string; frame: Rc3Frame | undefined }[];
  /** Opens the Direction step, where positions are approved; absent where no stepper hosts this page. */
  onGoToDirection?: () => void;
}

/** Whether a "redraw from here" that reaches this shot draws it (the server's rule, `rc3_keyframe_start.takes`). */
const isRedrawnInOrder = (frame: Rc3Frame | undefined): boolean =>
  (frame?.status === "queued" && frame.waitingFor === "previous_shot") ||
  (Boolean(frame?.imageKey) && frame?.waitingFor !== "facts");

/** A frame being drawn: "drawing", or "queued" for a job. Not when its job is known to be gone (`lostJobId`). */
const isFrameBusy = (frame: Rc3Frame | undefined, lostJobId?: string): boolean =>
  (frame?.status === "drawing" || (frame?.status === "queued" && Boolean(frame.jobId))) &&
  !(lostJobId && frame?.jobId === lostJobId);

function FrameCard({
  sources,
  storyboardFrame,
  frame,
  storyboard,
  direction,
  beatTexts,
  approver,
  redrawing,
  lostJobId,
  stale,
  edit,
  restore,
  reading,
  showOriginal,
  onRedraw,
  laterShots,
  frameUsd,
  switchModel,
  showFollowing,
  canRecompile = false,
  heldBy,
  onHold = false,
  onApprove,
  shotReasons,
  approveStartsPlan,
  planCap,
  hidden = false,
  nameOf,
  directionChanged,
  assetSources,
  sceneTexts,
  onAcceptFacts,
  sceneFrames = [],
  onGoToDirection,
}: FrameCardProps) {
  const { t, language } = useLanguage();
  const [approving, setApproving] = useState(false);
  const [approveError, setApproveError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [reasonsChanged, setReasonsChanged] = useState(false);

  const shotId = storyboardFrame.shot_id;
  const asSent = storyboard.frameWords === "direction"; // the approved words themselves: nothing to translate, nothing else is sent
  const shot = direction.direction?.shots.find((s) => s.shot_id === shotId);
  const status: Rc3FrameStatus = frame?.status ?? "queued";
  const busy = isFrameBusy(frame, lostJobId);
  // Nobody started this shot: it waits for nothing, so it is not "waiting".
  const lost = Boolean(lostJobId) && frame?.jobId === lostJobId && !busy;
  const approvedError = approvedPictureError(frame?.errorCode);
  const statusText = t(
    lost ? "rc3_storyboard_frame_lost"
      : status === "queued" && !busy && !frame?.waitingFor ? "rc3_storyboard_frame_not_started" : FRAME_STATUS_KEYS[status]
  );
  const costOf = (pictures: number) =>
    typeof frameUsd === "number"
      ? interpolate(t("rc3_storyboard_redraw_cost"), { n: pictures, cost: formatSpendLabel(frameUsd * pictures, t("credit_unit")) })
      : "";
  const approved = frame ? isRc3FrameApproved(frame, storyboard, assetSources, sceneTexts) : false;
  // #997 D4: a done image drawn from text that has since changed cannot be approved, only redrawn.
  const olderText = Boolean(frame && frame.status === "done" && frame.imageKey && !isRc3FrameImageCurrent(frame, storyboard, assetSources, sceneTexts));
  const approvedEarlier = Boolean(frame?.approval) && !approved && frame?.status === "done";
  // #1104: "Image {n}" per shot by draw time; null when the draw times can't back a number.
  const imageLabels = frame ? frameApprovalLabels(frame, approved) : null;
  const imageKnown = Boolean(imageLabels && imageLabels.approved !== null && imageLabels.current !== null);
  const edited = frameDiffersFromModel(storyboard, shotId);
  const movement = shotMovement(storyboard, shot);
  const reasons = shotReasons?.reasons ?? [];
  // #1120: approved, but with a reason its approval did not accept, so the video plan will refuse it.
  const lookAgain = approved && needsLook(shotReasons);
  const canApprove = Boolean(
    frame && frame.status === "done" && frame.imageKey && (!approved || lookAgain) && !olderText && approver && !stale &&
      canAccept(reasons)
  );

  const approveSpec = rc3ApproveLabel("frame", { completesStoryboard: approveStartsPlan, lastBudgetUsd: planCap });
  const approveLabel = approveSpec.params
    ? interpolate(t(approveSpec.key), approveSpec.params)
    : t(approveSpec.key);

  const handleApprove = async () => {
    if (!frame) return;
    setApproving(true);
    setApproveError(null);
    setReasonsChanged(false);
    try {
      setReasonsChanged((await onApprove(frame)) === "changed");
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
      data-frame-card={shotId}
      className={cn("min-w-0 overflow-clip rounded-3xl border border-line bg-surface-raised/40 shadow-card", hidden && "hidden")}
      data-testid={`frame-${shotId}`}
    >
      <header className="flex flex-wrap items-center gap-2.5 border-b border-line px-5 py-4">
        <h4 className="text-title-md font-semibold text-ink" title={shotId}>
          {shotLabel(t, shotId)}
        </h4>
        <span className="text-xs text-ink-muted">{statusText}</span>
        <Rc3Progress progress={frame?.progress} busy={busy} testId={`frame-progress-${shotId}`} />
        {status === "queued" && frame?.waitingFor === "previous_shot" && (
          <span className="text-xs text-ink-muted" data-testid={`frame-waiting-${shotId}`}>
            {t("rc3_storyboard_waiting_previous_shot")}
          </span>
        )}
        {onHold && !busy && status !== "done" && (
          <span className="text-xs text-status-draft" data-testid={`frame-on-hold-${shotId}`}>
            {t("rc3_storyboard_waiting_facts")}
          </span>
        )}
        {status === "done" && frame?.previousShot?.shotId && (
          <span className="text-xs text-ink-muted" data-testid={`frame-after-${shotId}`}>
            {interpolate(t("rc3_storyboard_drawn_after"), { shot: shotLabel(t, frame.previousShot.shotId) })}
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
                    : frame.errorCode === STEP3_CHANGED ? t("rc3_job_refused_step3_changed")
                    : approvedError ? t(approvedError)
                    : frame.errorCode === PREVIOUS_SHOT_WRONG ? t("rc4_frame_previous_wrong") : jobFailureText(frame.error, language)}
                </span>
              ) : (
                statusText
              )}
            </div>
          )}
          {frame?.imageUrl && status !== "failed" && <DrawnWith model={frame.imageModel} />}
          {/* Another model draws no picture that was stopped for its approved positions. */}
          {status === "failed" && frame?.factGate?.status !== "hold" && !approvedError && switchModel}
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
          {status === "failed" && frame?.errorCode === APPROVED_POSITIONS && (
            <ApprovedPictureHeld picture={frame.approvedPicture} shotId={shotId} onGoToDirection={onGoToDirection} />
          )}
          {status === "done" && <ApprovedPictureLine picture={frame?.approvedPicture} imageKey={frame?.imageKey} shotId={shotId} />}
          {status === "done" && <ContractRemovedLine contract={frame?.renderContract} shotId={shotId} />}
          {status === "done" && (
            <QualityReportLine frame={frame} scene={sceneFrames} nameOf={nameOf} testId={`frame-quality-${shotId}`} />
          )}
          {status === "done" && <VisualQaLine check={frame?.visualQa} testId={`frame-qa-${shotId}`} />}
          {status === "done" && (
            <VisualFactsLine
              facts={frame?.visualFacts}
              imageKey={frame?.imageKey}
              testId={`frame-facts-${shotId}`}
              onAccept={onAcceptFacts && frame?.imageKey ? (why) => onAcceptFacts(shotId, frame.imageKey as string, why) : undefined}
            />
          )}
          {status === "done" && <RoomWarningsLine trace={frame?.envTrace} testId={`frame-room-${shotId}`} hide={shotReasons ? REASON_WARNINGS : undefined} />}
          {status === "done" && <FrameReasonsList reasons={reasons} testId={`frame-reasons-${shotId}`} />}
          {status === "done" && frame?.redrawnFor && frame.redrawnFor.length > 0 && (
            <p className="text-xs text-ink-muted" data-testid={`frame-redrawn-${shotId}`}>
              {interpolate(t("rc3_storyboard_auto_redrawn"), { fix: frame.redrawnFor.join("; ") })}
            </p>
          )}
        </div>

        <PromptSources sources={sources} shotId={shotId} />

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
                disabled={busy || redrawing || heldBy.length > 0 || onHold}
                data-testid={`frame-redraw-${shotId}`}
              >
                <RefreshCw className="h-4 w-4" />
                {t("rc3_storyboard_redraw")}
                {costOf(1)}
              </Button>
              {showFollowing && laterShots.length > 0 && (
                <Button
                  variant="outline"
                  className="h-auto min-h-10 max-w-full gap-2 whitespace-normal py-2 text-left"
                  onClick={() => onRedraw(shotId, true)}
                  disabled={busy || redrawing || heldBy.length > 0 || onHold}
                  title={interpolate(t("rc3_storyboard_redraw_following_hint"), { shots: laterShots.map((id) => shotLabel(t, id)).join(", ") })}
                  data-testid={`frame-redraw-following-${shotId}`}
                >
                  <RefreshCw className="h-4 w-4" />
                  {interpolate(t("rc3_storyboard_redraw_following"), { last: shotLabel(t, laterShots[laterShots.length - 1]) })}
                  {costOf(1 + laterShots.length)}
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
          {lookAgain ? (
            <p className="flex items-start gap-2 text-sm font-medium text-status-pending" data-testid={`frame-needs-look-${shotId}`}>
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
              <span>{t("rc3_frame_needs_look")}</span>
            </p>
          ) : approved && frame?.approval ? (
            <p className="flex items-start gap-2 text-sm font-medium text-status-completed">
              <CheckCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>
                {imageLabels?.approved != null
                  ? interpolate(t("rc3_image_approved_by"), {
                      n: imageLabels.approved,
                      name: frame.approval.approvedBy.name,
                      time: approvedAtLabel(frame),
                    })
                  : interpolate(t("rc3_storyboard_frame_approved_by"), {
                      name: frame.approval.approvedBy.name,
                      time: approvedAtLabel(frame),
                    })}
              </span>
            </p>
          ) : null}
          {canApprove && (
            <div className="space-y-1">
              <Button className="h-11 w-full gap-2" onClick={handleApprove} disabled={approving}>
                {approving ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle className="h-4 w-4" />}
                {reasons.length > 0 ? t("rc3_frame_approve_anyway") : approveLabel}
              </Button>
              {/* #1023 S9: the plan's cap stays on screen when the label above no longer says it. */}
              {/* Handoff §4.9: an approval starts nothing paid, so no "approve and plan" line here. */}
            </div>
          )}
          {reasonsChanged && (
            <p role="status" className="text-sm font-medium text-status-pending">{t("rc3_frame_reasons_changed")}</p>
          )}
          {approveError && <p className="text-sm text-status-failed">{approveError}</p>}
          {olderText && <p className="text-sm font-medium text-status-draft">{t("rc3_storyboard_edit_older_text")}</p>}
          {approvedEarlier && frame?.approval && imageLabels && imageKnown && !imageLabels.sameImage && (
            <div className="space-y-1 text-sm font-medium text-status-draft" data-testid={`frame-approved-earlier-${shotId}`}>
              <p>
                {interpolate(t("rc3_image_approved_earlier"), {
                  approved: imageLabels.approved as number,
                  name: frame.approval.approvedBy.name,
                  time: approvedAtLabel(frame),
                  current: imageLabels.current as number,
                })}
              </p>
              <p>{t("rc3_image_approve_to_use")}</p>
            </div>
          )}
          {approvedEarlier && frame?.approval && imageKnown && imageLabels?.sameImage && (
            <p className="text-sm text-ink-muted" data-testid={`frame-approved-muted-${shotId}`}>
              {interpolate(t("rc3_image_approved_by"), {
                n: imageLabels.approved as number,
                name: frame.approval.approvedBy.name,
                time: approvedAtLabel(frame),
              })}
            </p>
          )}
          {approvedEarlier && !(imageKnown && (imageLabels?.sameImage ? olderText : true)) && (
            <p className="text-sm font-medium text-status-draft">{t("rc3_storyboard_edit_approved_earlier")}</p>
          )}
        </div>

        {shot && shot.primary_beat_ids.length > 0 && (
          <section>
            <h5 className={sectionTitle}>{t("rc3_storyboard_frame_beats")}</h5>
            <ul className="space-y-2">
              {shot.primary_beat_ids.map((beatId) => (
                <li key={beatId} title={beatId} className="rounded-xl border-l-2 border-brand-strong/50 bg-white/[0.03] px-4 py-2.5 text-sm leading-relaxed text-ink">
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
            movement={movement}
            acting={shot?.acting}
            nameOf={nameOf}
            edit={edit}
            onClose={() => setEditing(false)}
            onGoToDirection={onGoToDirection}
          />
        ) : (
          <dl className="grid gap-3">
            {asSent && <p className="text-[12px] leading-relaxed text-ink-muted">{t("rc4_frame_words_sent")}</p>}
            <div className="rounded-2xl border border-line bg-white/[0.02] px-4 py-3">
              <dt className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_storyboard_frame_start_state")}</dt>
              <dd className="mt-1">
                <Rc3ReadingText
                  text={storyboardFrame.start_state}
                  sourceKo={storyboard.textSourceKo?.[shotId]?.start_state}
                  kind="image"
                  reading={reading}
                  showOriginal={showOriginal || asSent}
                  className="whitespace-pre-line text-sm leading-relaxed text-ink"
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
                  showOriginal={showOriginal || asSent}
                  className="whitespace-pre-line text-sm leading-relaxed text-ink"
                  testId={`visual-instruction-${shotId}`}
                />
              </dd>
            </div>
            {movement && <FrameMovement movement={movement} acting={shot?.acting ?? []} nameOf={nameOf} shotId={shotId} />}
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

        {frame && <StoryboardFrameHistory frame={frame} storyboard={storyboard} stale={stale} restore={restore} approved={approved} />}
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
  /** Writes the storyboard's text although some shots are held; absent while a storyboard cannot be started. */
  onWriteWithHeld?: () => void;
  onGoToDirection?: () => void;
}

function StoryboardDetail({ projectId, run, direction, storyboard, approver, nested = true, onWriteWithHeld, onGoToDirection }: StoryboardDetailProps) {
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
  const { error: autoError, clearError: clearAutoError } = useRc3AutoStart({ projectId });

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
    asTyped: storyboard.frameWords === "direction",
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
      const moved = approvedPictureError(update.error);
      setFrameError(`${update.shotId ? shotLabel(t, update.shotId) : ""}: ${held ? t("rc3_fact_frame_held") : moved ? t(moved) : jobFailureText(update.error ?? update.status)}`);
    }
  }, [t]);

  const { submitJob, acceptFacts, pendingCompletedUpdates, clearPendingUpdates } = useRc3FrameOrchestrator({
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
    if (!response.success && !saidNotNow(response.error)) setFrameError(`${shotLabel(t, shotId)}: ${actionFailureText(response.error)}`);
  };

  // #1120: what keeps each frame from the video plan, read from the server.
  const warn = Boolean(config?.keyframeWarn);
  const reasonsApi = useRc3FrameReasons(projectId, run.id, direction.id, storyboard.id, frames, warn);
  const [useAnywayState, setUseAnywayState] = useState<"busy" | "changed" | "failed" | null>(null);

  /** Approve through the server, sending the codes on screen as what was seen. */
  const approveThroughServer = async (list: Rc3Frame[]): Promise<"approved" | "changed"> => {
    const response = await fetch("/api/rc3-approvals/frames", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        projectId,
        runId: run.id,
        directionId: direction.id,
        storyboardId: storyboard.id,
        approverName: approver?.name ?? "",
        frames: list.map((f) => ({
          shotId: f.shotId,
          imageKey: f.imageKey,
          seen: [...new Set((reasonsApi.of(f)?.reasons ?? []).map((r) => r.code))],
        })),
      }),
    });
    const data = await response.json().catch(() => null);
    const imageOf = (shotId: string) => list.find((f) => f.shotId === shotId)?.imageKey ?? null;
    if (!response.ok) {
      if (data?.code !== "reasons_changed" || !Array.isArray(data.frames)) throw new Error(data?.error ?? "approve failed");
      reasonsApi.update(
        (data.frames as Rc3ShotReasons[]).map((f) => ({ shotId: f.shotId, imageKey: imageOf(f.shotId), reasons: f.reasons }))
      );
      return "changed";
    }
    reasonsApi.update(list.map((f) => ({ shotId: f.shotId, imageKey: f.imageKey, reasons: [] })));
    return "approved";
  };

  const stale = !isRc3StoryboardCurrent(storyboard, direction);

  // #1026 S10: a plan that still fits the storyboard covers a re-approval, so nothing new starts.
  const planCap = rc3HasCurrentPlan(plans, storyboard) ? null : rc3AutoPlanCap(run.lastBudgetUsd);

  // #1120: with reasons on, a plan is started only when every other frame is known to have none left, so the page never
  // starts one the server will refuse.
  const startsPlanFor = (shotId: string) =>
    planCap !== null &&
    !stale &&
    completesRc3Storyboard(storyboard, frames, shotId, assetSources, sceneTexts) &&
    (!warn ||
      (storyboard.storyboard?.frames ?? []).every((f) => {
        if (f.shot_id === shotId) return true;
        const known = reasonsApi.of(frames.find((x) => x.shotId === f.shot_id));
        return known !== undefined && !needsLook(known);
      }));

  const handleApprove = async (frame: Rc3Frame) => {
    if (!approver || !frame.imageKey || !storyboard.storyboardDigest) return false;
    clearAutoError();
    if (warn) {
      if ((await approveThroughServer([frame])) === "changed") return "changed" as const;
    } else {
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
    }
    // Handoff §4.9: approving only saves the decision; the video plan starts from the Video step.
    return true;
  };

  const beatTexts = beatTextById(run.script);
  const showGrid = storyboard.status === "ready" && storyboard.checkErrors.length === 0 && storyboard.storyboard !== null;
  const { imageModel, saveImageModel } = useImageModelSetting();
  // Starting the keyframes: read again when a shot's state, the text, the direction or the picture model (its price) changed.
  const keyframes = useRc3KeyframeStart({
    projectId,
    runId: run.id,
    directionId: direction.id,
    storyboardId: storyboard.id,
    enabled: showGrid && !stale,
    refresh: `${storyboard.storyboardDigest ?? ""}|${frames
      .map((f) => `${f.shotId}:${f.status}:${f.jobId ?? ""}:${f.imageKey ?? ""}`)
      .join(",")}|${imageModel ?? ""}`,
  });
  const lostJobOf = (shotId: string) => keyframes.readiness?.shots.find((shot) => shot.shotId === shotId)?.lostJobId;
  const onHold = (shotId: string): boolean =>
    keyframes.readiness
      ? keyframes.readiness.shots.some((shot) => shot.shotId === shotId && shot.state === "held")
      : frames.some((f) => f.shotId === shotId && f.status === "queued" && f.waitingFor === "facts");
  // #1120: the approved frames the video plan would still refuse.
  const lookFrames = warn && showGrid && !stale
    ? frames.filter((f) => isRc3FrameApproved(f, storyboard, assetSources, sceneTexts) && needsLook(reasonsApi.of(f)))
    : [];
  const allApproved =
    showGrid && !stale && lookFrames.length === 0 && isRc3StoryboardApproved(storyboard, frames, assetSources, sceneTexts);
  const settings = storyboard.imageSettings;
  const drawnWith = imageModel ?? config?.imageModels?.default;

  // Audit P2.2 (UX-13): names, never raw ids; a child and an adult stay apart.
  const entities = ((run.storyPack as { entities?: Array<{ entity_id: string; display_name?: string }> } | null)?.entities) ?? [];
  const labels = entityLabels(entities, (token) => variantWord(t, token));
  const nameOf = (id: string) => labels[id] ?? spellId(id);

  // What each frame needs from the PD, for the grid badges and the counts (display only).
  const boardFrames = storyboard.storyboard?.frames ?? [];
  const frameOf = (shotId: string) => frames.find((f) => f.shotId === shotId);
  // The other shots of a shot's scene, in direction order (the quality report's continuity check).
  const sceneShots = (shotId: string): string[] => {
    const shots = direction.direction?.shots ?? [];
    const scene = shots.find((s) => s.shot_id === shotId)?.scene_id;
    return scene ? shots.filter((s) => s.scene_id === scene && s.shot_id !== shotId).map((s) => s.shot_id) : [];
  };
  // R-2: with neighbour redraws, a frame that has an image waits while a scene neighbour is being drawn (the
  // backend's own lock, mirrored so the button says why instead of failing).
  const heldBy = (shotId: string): string[] => {
    if (!config?.neighbourRedraw || !frameOf(shotId)?.imageKey) return [];
    return sceneNeighbours(direction, shotId).filter((id) => isFrameBusy(frameOf(id), lostJobOf(id)));
  };
  type FrameState = "approved" | "review" | "failed" | "busy" | "waiting";
  const frameState = (shotId: string): FrameState => {
    const frame = frameOf(shotId);
    if (!frame) return "waiting";
    if (frame.status === "failed") return "failed";
    if (isFrameBusy(frame, lostJobOf(shotId))) return "busy";
    // Judged as the card judges it: a frame drawn from an older sheet or text is not approved (#1027 S11, #1037 D9).
    if (frame.status === "done")
      return isRc3FrameApproved(frame, storyboard, assetSources, sceneTexts) && !lookFrames.includes(frame)
        ? "approved"
        : "review";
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

  const acceptable = lookFrames.filter((f) => canAccept(reasonsApi.of(f)?.reasons ?? []));
  const useFramesAnyway = async () => {
    setUseAnywayState("busy");
    try {
      setUseAnywayState((await approveThroughServer(acceptable)) === "changed" ? "changed" : null);
    } catch (error) {
      console.error("Failed to approve RC3 frames:", error);
      setUseAnywayState("failed");
    }
  };
  // "2 pictures failed" and the like, clicked anywhere in the studio, open the first such frame here.
  const frameFor = (id: string) => {
    const at = (state: FrameState) => boardFrames.find((f) => frameState(f.shot_id) === state)?.shot_id;
    if (id === "frame:failed") return at("failed");
    if (id === "frame:changed") return boardFrames.find((f) => frameState(f.shot_id) === "review" && frameOf(f.shot_id)?.approval)?.shot_id ?? at("review");
    if (id === "frame:open") return at("review") ?? firstOpen?.shot_id;
    return undefined;
  };
  useFixReveal((id) => {
    if (!id.startsWith("frame:")) return;
    const shotId = frameFor(id);
    if (!shotId) return false;
    setOpenShotId(shotId);
  });
  const showFrame = (shotId: string) => {
    setOpenShotId(shotId);
    setTimeout(() => document.querySelector(`[data-frame-card="${shotId}"]`)?.scrollIntoView?.({ block: "nearest", behavior: "smooth" }), 0);
  };

  // The review panel only when it has something to say; a clean storyboard gets one line in the summary.
  // Fact authority: the fact check's tasks replace its raw codes in the checks list (the codes stay in the task's fold).
  // With the keyframes' readiness on screen, its held shots (as they are now) are listed there, not the stored ones here.
  const factGate = storyboard.factGate && keyframes.readiness
    ? { ...storyboard.factGate, tasks: (storyboard.factGate.tasks ?? []).filter((task) => task.level !== "hold") }
    : storyboard.factGate;
  const factTasks = factGate?.tasks ?? [];
  // Held before its text was written, with some shots passing: the person may have the text written for those.
  const heldShots = new Set(storyboard.factGate?.held ?? []);
  const passingShots = storyboard.status === "review" && !storyboard.storyboard && !stale && heldShots.size > 0
    ? (direction.direction?.shots ?? []).filter((shot) => !heldShots.has(shot.shot_id)).length
    : 0;
  // A camera choice only Step 4 can make reopens the direction; the server starts nothing before it is approved again.
  const acceptedErrors = new Set(direction.approval?.override?.codes ?? []);
  const step4First = (direction.checkErrors ?? []).some((code) => code.startsWith("FACT:") && !acceptedErrors.has(code));
  const shownCheckErrors = factTasks.length > 0 ? storyboard.checkErrors.filter((code) => !code.startsWith("FACT_")) : storyboard.checkErrors;
  // CD-109: which shots stop it and why; warnings never do.
  const heldFindings = [...(storyboard.consistency?.before ?? []), ...(storyboard.consistency?.after ?? [])].filter(
    (finding) => finding.level === "error"
  );
  // Notes alone never stop the work: they fold to one line, so the frames are what the page opens on.
  const reviewIsQuiet =
    !autoError && factTasks.length === 0 && !storyboard.error && shownCheckErrors.length === 0 && storyboard.status !== "review" && !stale && !frameError;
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
      <ReviewPanel
        title={t("rc3_ws_checks")}
        icon={ShieldCheck}
        quiet={reviewIsQuiet}
        aside={
          reviewIsQuiet && storyboard.issues.length > 0 ? (
            <span className="text-[12px] font-medium text-status-draft">{interpolate(t("rc3_review_notes_count"), { n: storyboard.issues.length })}</span>
          ) : undefined
        }
      >
        <div className="space-y-4">
          {autoError && (
            <div role="alert" className="text-sm text-status-failed">
              {rc3AutoStartErrorText(autoError, t, { stage: t("rc3_step_pick_video_plan"), step: t("rc3_step_pick_video_plan") })}
            </div>
          )}
          {storyboard.error && (
            <div className="rounded-xl border border-status-failed/30 bg-status-failed/10 px-3 py-2.5 text-sm text-status-failed">
              <span className="font-semibold" title={[storyboard.error.stage, storyboard.error.message].filter(Boolean).join(": ")}>{t("rc3_script_error")}</span>{": "}
              {storyboard.errorCode === STEP3_CHANGED ? t("rc3_job_refused_step3_changed") : jobFailureText(storyboard.error.message)}
            </div>
          )}
          <FactGateTasks gate={factGate} onOpenShot={showGrid ? setOpenShotId : undefined} />
          {passingShots > 0 && step4First && (
            <p className="text-sm text-ink-muted" data-testid="storyboard-partial-step4">{t("rc3_storyboard_partial_step4")}</p>
          )}
          {passingShots > 0 && !step4First && typeof config?.storyboardUsd === "number" && (
            <div className="space-y-2 rounded-2xl border border-line bg-white/[0.03] p-4" data-testid="storyboard-partial">
              <p className="text-sm text-ink-muted">
                {interpolate(t("rc3_storyboard_partial_hint"), { held: String(heldShots.size) })}
              </p>
              <Button variant="outline" className="gap-2" onClick={onWriteWithHeld} disabled={!onWriteWithHeld} data-testid="storyboard-partial-run">
                <Play className="h-4 w-4" />
                {interpolate(t("rc3_storyboard_partial_run"), {
                  n: String(passingShots),
                  cost: formatSpendLabel(config.storyboardUsd, t("credit_unit")),
                })}
              </Button>
            </div>
          )}
          {(storyboard.storyboard || shownCheckErrors.length > 0) &&
            (shownCheckErrors.length > 0 ? (
              <section className="space-y-2">
                <h5 className="text-xs font-semibold uppercase tracking-[0.08em] text-status-failed">{t("rc3_storyboard_check_errors")}</h5>
                <div className="rounded-xl border border-status-failed/25 bg-status-failed/10 px-3.5 py-2.5 text-sm leading-relaxed text-ink">
                  {heldFindings.length > 0 && (
                    <ul className="mb-2 space-y-1.5" data-testid="storyboard-held-findings">
                      {heldFindings.map((finding) => (
                        <li key={`${finding.shot_id}:${finding.code}`}>
                          <span className="font-semibold">{shotLabel(t, finding.shot_id)}</span>
                          {": "}
                          {t(HELD_REASONS[finding.code] ?? "rc3_storyboard_held_other")}
                        </li>
                      ))}
                    </ul>
                  )}
                  {/* Stopped before its text was written: what differs is in Direction, so making it again changes nothing. */}
                  <p>
                    {storyboard.storyboard || heldFindings.length === 0
                      ? interpolate(t("rc3_storyboard_check_errors_plain"), { n: shownCheckErrors.length })
                      : t("rc3_storyboard_held_before_text")}
                  </p>
                  <TechnicalDetails label={t("rc3_state_review_details")}>{shownCheckErrors.join(" · ")}</TechnicalDetails>
                </div>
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
          <IssueList title={t("rc3_storyboard_issues")} issues={storyboard.issues} onOpenShot={showGrid ? showFrame : undefined} />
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
      </ReviewPanel>
      )}

      {showGrid && !stale && config?.imageModels && (
        <ImageModelField saved={imageModel} models={config.imageModels} onSave={saveImageModel} />
      )}
      {showGrid && !stale && <KeyframeStartPanel api={keyframes} onOpenShot={showFrame} />}

      {showGrid && storyboard.storyboard && (
        <section className="space-y-4">
          {editable && editApi.conflict && (
            <div role="alert" className="rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-3 text-sm text-status-draft">
              {t("rc3_storyboard_edit_conflict")}
            </div>
          )}
          {lookFrames.length > 0 && (
            <div
              role="status"
              className="flex flex-wrap items-center gap-2.5 rounded-2xl border border-status-pending/30 bg-status-pending/10 px-4 py-3 text-sm text-status-pending"
              data-testid="frames-need-look"
            >
              <AlertTriangle className="size-4 shrink-0" aria-hidden />
              <span className="mr-auto font-medium">
                {interpolate(t("rc3_frames_need_look_banner"), { n: String(lookFrames.length) })}
              </span>
              <Button variant="outline" size="sm" onClick={() => showFrame(lookFrames[0].shotId)}>
                {t("rc3_storyboard_state_review")}
              </Button>
              <Button size="sm" onClick={useFramesAnyway} disabled={!approver || acceptable.length === 0 || useAnywayState === "busy"}>
                {useAnywayState === "busy" && <Loader2 className="h-4 w-4 animate-spin" />}
                {t("rc3_frames_use_anyway")}
              </Button>
              {useAnywayState === "changed" && <p className="basis-full">{t("rc3_frame_reasons_changed")}</p>}
              {useAnywayState === "failed" && <p className="basis-full text-status-failed">{t("rc3_storyboard_approve_failed")}</p>}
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
              {editable && <p className="px-2 pb-3 text-[13px] leading-relaxed text-ink-subtle">{t("rc3_storyboard_edit_intro")}</p>}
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
                        onClick={() => {
                          setOpenShotId(shotId);
                          showBelow("frame:open");
                        }}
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
            <FollowColumn from="xl" data-fix-also="frame:open frame:changed frame:failed">
              <ul className="min-w-0">
              {boardFrames.map((storyboardFrame) => (
                <FrameCard
                  key={storyboardFrame.shot_id}
                  onGoToDirection={onGoToDirection}
                  storyboardFrame={storyboardFrame}
                  frame={frameOf(storyboardFrame.shot_id)}
                  storyboard={storyboard}
                  direction={direction}
                  beatTexts={beatTexts}
                  approver={approver}
                  redrawing={submittingShot === storyboardFrame.shot_id}
                  lostJobId={lostJobOf(storyboardFrame.shot_id)}
                  stale={stale}
                  edit={editable ? editApi : null}
                  restore={restoreApi}
                  reading={reading}
                  showOriginal={showOriginal}
                  onRedraw={handleRedraw}
                  laterShots={laterShotsInScene(direction, storyboardFrame.shot_id).filter((id) => isRedrawnInOrder(frameOf(id)))}
                  frameUsd={imageModel ? config?.imageModels?.frameUsd[imageModel] : config?.frameUsd}
                  switchModel={<SwitchToNanoBanana current={drawnWith} onSave={saveImageModel} />}
                  showFollowing={Boolean(config?.sequentialKeyframes)}
                  canRecompile={Boolean(config?.renderContract)}
                  heldBy={heldBy(storyboardFrame.shot_id)}
                  onHold={onHold(storyboardFrame.shot_id)}
                  sources={keyframes.readiness?.shots.find((shot) => shot.shotId === storyboardFrame.shot_id)?.sources}
                  onApprove={handleApprove}
                  shotReasons={reasonsApi.of(frameOf(storyboardFrame.shot_id))}
                  approveStartsPlan={startsPlanFor(storyboardFrame.shot_id)}
                  planCap={planCap}
                  hidden={storyboardFrame.shot_id !== activeShotId}
                  nameOf={nameOf}
                  directionChanged={directionChangedShots.has(storyboardFrame.shot_id)}
                  assetSources={assetSources}
                  sceneTexts={sceneTexts}
                  onAcceptFacts={acceptFacts}
                  sceneFrames={sceneShots(storyboardFrame.shot_id).map((id) => ({ shotId: id, frame: frameOf(id) }))}
                />
              ))}
            </ul>
            </FollowColumn>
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
              {drawnWith && (
                <div>
                  {t("rc3_image_model")}: <span className="font-mono">{IMAGE_MODEL_NAMES[drawnWith]}</span>
                </div>
              )}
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
  /** Opens the Direction step; absent where no stepper hosts this section. */
  onGoToDirection?: () => void;
}

/**
 * RC3 Storyboard (#982): runs 05 on an approved direction, lists the storyboards of the
 * direction and shows the selected one's first frames per shot. Making a storyboard writes text only;
 * the PD starts its keyframes in their own panel, redraws single shots and approves each one here. Approvals are written by this page,
 * never by the backend.
 */
export function StoryboardSection({ projectId, run, direction, approver, nested = true, onGoToDirection }: StoryboardSectionProps) {
  const { t } = useLanguage();
  // Merge of integration/rc4-redesign (owner decision 2026-11-24): frames carry over only with #1027 on.
  const config = useRc3Config();
  const perShotCurrency = Boolean(config?.perShotCurrency);
  const [storyboards, setStoryboards] = useState<Rc3Storyboard[]>([]);
  // Whether `storyboards` is the answer: before it, an empty list is not "none", and making one could pay twice.
  const [readState, setReadState] = useState<ReadState>("loading");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [jobError, setJobError] = useState<string | null>(null);

  useEffect(() => {
    setStoryboards([]);
    setReadState("loading");
    setSelectedId(null);
    return subscribeToRc3Storyboards(
      projectId,
      run.id,
      direction.id,
      (read, answered) => {
        setStoryboards(read);
        if (answered !== false) setReadState("ready");
      },
      () => setReadState("error")
    );
  }, [projectId, run.id, direction.id]);

  const handleJobUpdate = useCallback((update: Rc3StoryboardJobUpdate) => {
    if (update.status === "failed" || update.status === "cancelled") {
      setJobError(jobFailureText(update.error ?? update.status));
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
    readState === "ready" &&
    !submitting &&
    !storyboards.some((storyboard) => storyboard.status === "running") &&
    beatNoteShots.length === 0;

  const handleRun = async (continueWithHeld = false) => {
    setSubmitting(true);
    setSubmitError(null);
    setJobError(null);
    const response = continueWithHeld ? await submitJob({ continueWithHeld: true }) : await submitJob();
    setSubmitting(false);
    if (!response.success) {
      setSubmitError(saidNotNow(response.error) ? null : response.error ?? "");
      return;
    }
    if (response.jobId) setSelectedId(response.jobId);
  };

  return (
    <section className="space-y-5" data-testid="storyboard-section">
      <ToolbarRow>
        <div className="flex min-w-0 flex-wrap items-center gap-2.5">
          <h4 className="text-small font-medium text-ink-muted">{t("rc3_storyboard_title")}</h4>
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
          <Button variant={storyboards.length === 0 ? "default" : "outline"} className="gap-2" data-fix-id="storyboard-run" onClick={() => handleRun()} disabled={!canRun}>
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
            {submitting ? t("rc3_storyboard_running") : t("rc3_storyboard_run")}
          </Button>
        </div>
      </ToolbarRow>

      {/* What "Make the storyboard" does and does not do, before it is pressed. */}
      {/* With one already made, making another is optional: said to the button's reader, and by the yes it asks for. */}
      <p className={storyboards.length > 0 ? "sr-only" : "px-1 text-sm text-ink-muted"} data-testid="storyboard-text-only">
        {typeof config?.storyboardUsd === "number"
          ? interpolate(t("rc3_storyboard_text_only_cost"), { cost: formatSpendLabel(config.storyboardUsd, t("credit_unit")) })
          : t("rc3_storyboard_text_only")}
      </p>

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

      {(storyboards.length === 0 || readState === "error") && <ReadStateBox state={readState} loadingKey="rc3_storyboard_loading" />}
      {storyboards.length === 0 ? (
        readState === "ready" && (
          <div className="flex min-h-[14rem] flex-col items-center justify-center gap-3 rounded-3xl border border-dashed border-line-strong bg-white/[0.015] px-6 py-10 text-center">
            <span aria-hidden className="flex size-12 items-center justify-center rounded-2xl bg-brand/15 text-brand-strong [&_svg]:size-5">
              <LayoutGrid />
            </span>
            <p className="max-w-sm text-sm text-ink-muted">{t("rc3_storyboard_none")}</p>
          </div>
        )
      ) : running ? (
        <div
          role="status"
          className="flex min-h-[14rem] flex-col items-center justify-center gap-3 rounded-2xl border border-dashed border-line-strong bg-white/[0.015] text-center"
          data-testid="storyboard-waiting"
        >
          <Loader2 aria-hidden className="size-8 animate-spin text-brand-strong motion-reduce:animate-none" />
          <p className="text-sm text-ink-muted">{t("rc3_storyboard_running")}</p>
          <p className="text-xs text-ink-subtle">{t("rc3_wait_can_leave")}</p>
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
            onGoToDirection={onGoToDirection}
            onWriteWithHeld={canRun ? () => void handleRun(true) : undefined}
          />
        )
      )}
    </section>
  );
}
