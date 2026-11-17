"use client";

import { useCallback, useEffect, useState } from "react";
import { Rc3Progress } from "./Rc3Progress";
import { CheckCircle, Loader2, Play, RefreshCw } from "lucide-react";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import {
  isRc3FrameApproved,
  isRc3FrameImageCurrent,
  isRc3StoryboardApproved,
  isRc3StoryboardCurrent,
  markRc3FrameApproved,
  subscribeToRc3Frames,
  subscribeToRc3Storyboards,
  subscribeToRc3VideoPlans,
} from "../../services/firestore/rc3Runs";
import type {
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
import { useRc3AutoStart } from "../hooks/useRc3AutoStart";
import { completesRc3Storyboard, rc3ApproveLabel, rc3AutoPlanCap } from "../utils/autoStart";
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
import { beatTextById, laterShotsInScene, sheetImageUrl } from "../utils/direction";
import { VideoSection } from "./VideoSection";
import { ReviewContinue } from "./ReviewContinue";

const STATUS_KEYS: Record<Rc3StoryboardStatus, TranslationKey> = {
  running: "rc3_storyboard_status_running",
  blocked: "rc3_storyboard_status_blocked",
  review: "rc3_storyboard_status_review",
  failed: "rc3_storyboard_status_failed",
  ready: "rc3_storyboard_status_ready",
};

const STATUS_STYLES: Record<Rc3StoryboardStatus, string> = {
  running: "bg-brand/15 text-brand-strong",
  blocked: "bg-status-draft/15 text-status-draft",
  review: "bg-status-draft/15 text-status-draft",
  failed: "bg-status-failed/15 text-status-failed",
  ready: "bg-status-completed/15 text-status-completed",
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
    <section className="space-y-1">
      <h5 className="text-sm font-bold text-status-draft">{title}</h5>
      <ul className="space-y-1 text-sm text-ink-muted">
        {issues.map((issue, index) => (
          <li key={`${issue.code}-${index}`} className="rounded border px-3 py-2 border-status-draft/30 bg-status-draft/10">
            <span className="font-mono text-xs font-bold">{issue.code}</span>{" "}
            <span className="font-mono text-xs text-ink-subtle">{issue.path}</span>{" "}
            <span className="font-mono text-xs text-ink-subtle">{issue.repair_owner}</span>
            <div>{issue.message}</div>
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
  onApprove: (frame: Rc3Frame) => Promise<boolean | void>;
  /** #1023 S9: this approval completes the storyboard and the run has a cap, so it also builds the plan. */
  approveStartsPlan: boolean;
  /** The cap shown on the button when `approveStartsPlan`. */
  planCap: number | null;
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
  onApprove,
  approveStartsPlan,
  planCap,
}: FrameCardProps) {
  const { t } = useLanguage();
  const [approving, setApproving] = useState(false);
  const [approveError, setApproveError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);

  const shotId = storyboardFrame.shot_id;
  const shot = direction.direction?.shots.find((s) => s.shot_id === shotId);
  const status: Rc3FrameStatus = frame?.status ?? "queued";
  const busy = status === "drawing" || (status === "queued" && Boolean(frame?.jobId));
  const approved = frame ? isRc3FrameApproved(frame, storyboard) : false;
  // #997 D4: a done image drawn from text that has since changed cannot be approved, only redrawn.
  const olderText = Boolean(frame && frame.status === "done" && frame.imageKey && !isRc3FrameImageCurrent(frame, storyboard));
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

  return (
    <li className="space-y-2 rounded border p-3 border-line" data-testid={`frame-${shotId}`}>
      <div className="flex flex-wrap items-center gap-3">
        <span className="font-mono text-sm font-bold">{shotId}</span>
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
        {busy && <Loader2 className="h-3 w-3 animate-spin" />}
        <Rc3LanguageFlag check={frame?.providerTextCheck} testId={`lang-flag-${shotId}`} />
        {edited && (
          <span className="rounded-full px-2 py-0.5 text-xs font-bold bg-brand/15 text-brand-strong">
            {t("rc3_storyboard_edit_badge")}
          </span>
        )}
      </div>

      {frame?.imageUrl && status !== "failed" ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={frame.imageUrl} alt={shotId} loading="lazy" className="max-h-80 w-full rounded object-contain" />
      ) : (
        <div className="flex h-24 items-center justify-center rounded px-3 text-sm bg-surface-overlay text-ink-muted">
          {status === "failed" && frame?.error ? (
            <span className="text-status-failed">{frame.error}</span>
          ) : (
            t(FRAME_STATUS_KEYS[status])
          )}
        </div>
      )}
      {frame?.imageUrl && status === "failed" && frame.error && (
        <div className="text-sm text-status-failed">{frame.error}</div>
      )}
      {status === "done" && <VisualQaLine check={frame?.visualQa} testId={`frame-qa-${shotId}`} />}
      {status === "done" && frame?.redrawnFor && frame.redrawnFor.length > 0 && (
        <p className="text-xs text-ink-muted" data-testid={`frame-redrawn-${shotId}`}>
          {interpolate(t("rc3_storyboard_auto_redrawn"), { fix: frame.redrawnFor.join("; ") })}
        </p>
      )}

      {frame && <StoryboardFrameHistory frame={frame} storyboard={storyboard} stale={stale} restore={restore} />}

      {shot && shot.primary_beat_ids.length > 0 && (
        <div>
          <div className="text-xs font-bold text-ink-muted">{t("rc3_storyboard_frame_beats")}</div>
          <ul className="space-y-0.5 text-sm text-ink">
            {shot.primary_beat_ids.map((beatId) => (
              <li key={beatId}>
                <span className="font-mono text-xs text-ink-subtle">{beatId}</span> {beatTexts[beatId] ?? ""}
              </li>
            ))}
          </ul>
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
        <dl className="space-y-2">
          <div>
            <dt className="text-xs font-bold text-ink-muted">{t("rc3_storyboard_frame_start_state")}</dt>
            <dd>
              <Rc3ReadingText
                text={storyboardFrame.start_state}
                sourceKo={storyboard.textSourceKo?.[shotId]?.start_state}
                kind="image"
                reading={reading}
                showOriginal={showOriginal}
                className="text-sm text-ink"
                testId={`start-state-${shotId}`}
              />
            </dd>
          </div>
          <div>
            <dt className="text-xs font-bold text-ink-muted">{t("rc3_storyboard_frame_instruction")}</dt>
            <dd>
              <Rc3ReadingText
                text={storyboardFrame.visual_instruction}
                sourceKo={storyboard.textSourceKo?.[shotId]?.visual_instruction}
                kind="image"
                reading={reading}
                showOriginal={showOriginal}
                className="text-sm text-ink"
                testId={`visual-instruction-${shotId}`}
              />
            </dd>
          </div>
        </dl>
      )}

      <div>
        <div className="text-xs font-bold text-ink-muted">{t("rc3_storyboard_frame_sheets")}</div>
        {storyboardFrame.asset_ids.length === 0 ? (
          <div className="text-sm text-ink-subtle">{t("rc3_storyboard_frame_no_sheets")}</div>
        ) : (
          <ul className="flex flex-wrap gap-3">
            {storyboardFrame.asset_ids.map((assetId) => {
              const source = direction.assetSources[assetId];
              const url = sheetImageUrl(source?.imageRef);
              return (
                <li key={assetId} className="flex items-center gap-2 text-sm text-ink">
                  {url && (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={url} alt={source?.name ?? assetId} loading="lazy" className="h-24 w-24 rounded object-cover" />
                  )}
                  <span>{source?.name ?? assetId}</span>
                  <span className="font-mono text-xs text-ink-subtle">{assetId}</span>
                </li>
              );
            })}
          </ul>
        )}
        {frame && frame.missing.length > 0 && (
          <ul className="mt-1 flex flex-wrap gap-2">
            {frame.missing.map((id) => (
              <li key={id} className="rounded px-2 py-0.5 font-mono text-xs bg-status-draft/15 text-status-draft">
                {interpolate(t("rc3_storyboard_frame_no_sheet"), { id })}
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-3">
        {!stale && (
          <Button
            variant="outline"
            className="h-auto gap-2 px-3 py-1.5 text-sm"
            onClick={() => onRedraw(shotId)}
            disabled={busy || redrawing}
          >
            <RefreshCw className="h-4 w-4" />
            {t("rc3_storyboard_redraw")}
          </Button>
        )}
        {!stale && laterShots.length > 0 && (
          <Button
            variant="outline"
            className="h-auto gap-2 px-3 py-1.5 text-sm"
            onClick={() => onRedraw(shotId, true)}
            disabled={busy || redrawing}
            title={interpolate(t("rc3_storyboard_redraw_following_hint"), { shots: laterShots.join(", ") })}
            data-testid={`frame-redraw-following-${shotId}`}
          >
            <RefreshCw className="h-4 w-4" />
            {interpolate(t("rc3_storyboard_redraw_following"), { last: laterShots[laterShots.length - 1] })}
          </Button>
        )}
        {approved && frame?.approval ? (
          <span className="inline-flex items-center gap-2 text-sm font-medium text-status-completed">
            <CheckCircle className="h-4 w-4" />
            {interpolate(t("rc3_storyboard_frame_approved_by"), {
              name: frame.approval.approvedBy.name,
              time: approvedAtLabel(frame),
            })}
          </span>
        ) : (
          canApprove && (
            <Button className="h-auto gap-2 px-3 py-1.5 text-sm" onClick={handleApprove} disabled={approving}>
              {approving ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle className="h-4 w-4" />}
              {approveLabel}
            </Button>
          )
        )}
        {approveError && <span className="text-sm text-status-failed">{approveError}</span>}
      </div>

      {olderText && (
        <p className="text-sm font-medium text-status-draft">{t("rc3_storyboard_edit_older_text")}</p>
      )}
      {approvedEarlier && (
        <p className="text-sm font-medium text-status-draft">{t("rc3_storyboard_edit_approved_earlier")}</p>
      )}

      {edit && !editing && (
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            className="h-auto px-2 py-0.5 text-xs"
            onClick={() => {
              edit.clearError();
              setEditing(true);
            }}
            disabled={edit.pending}
          >
            {t("rc3_storyboard_edit_button")}
          </Button>
          {edited && (
            <Button
              variant="outline"
              className="h-auto px-2 py-0.5 text-xs"
              onClick={() => edit.reset(shotId)}
              disabled={edit.pending}
            >
              {t("rc3_storyboard_edit_reset_frame")}
            </Button>
          )}
        </div>
      )}

      {edited && <StoryboardFrameOriginal storyboard={storyboard} shotId={shotId} />}
      {edit && <StoryboardEditErrors edit={edit} shotId={shotId} />}
    </li>
  );
}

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
  const [frames, setFrames] = useState<Rc3Frame[]>([]);
  const [submittingShot, setSubmittingShot] = useState<string | null>(null);
  const [frameError, setFrameError] = useState<string | null>(null);
  const [plans, setPlans] = useState<Rc3VideoPlan[]>([]);
  const [confirmingReset, setConfirmingReset] = useState(false);
  const [showOriginal, setShowOriginal] = useState(false);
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
  const restoreApi = useRc3FrameRestore({
    projectId,
    runId: run.id,
    directionId: direction.id,
    storyboardId: storyboard.id,
  });
  const editable = isRc3StoryboardEditable(storyboard, direction, run, plans);

  const handleJobUpdate = useCallback((update: Rc3FrameJobUpdate) => {
    if (update.status === "failed" || update.status === "cancelled") {
      setFrameError(`${update.shotId ?? ""}: ${update.error ?? update.status}`);
    }
  }, []);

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

  const planCap = rc3AutoPlanCap(run.lastBudgetUsd);

  const handleApprove = async (frame: Rc3Frame) => {
    if (!approver || !frame.imageKey || !storyboard.storyboardDigest) return false;
    clearAutoError();
    // Decide from the frames on screen plus this one, before the write lands (#1023 S7).
    const startsPlan = planCap !== null && !stale && completesRc3Storyboard(storyboard, frames, frame.shotId);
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
  const allApproved = showGrid && !stale && isRc3StoryboardApproved(storyboard, frames);
  const settings = storyboard.imageSettings;

  return (
    <div className="space-y-4 rounded-lg border p-4 border-line">
      <div className="flex flex-wrap items-center gap-3">
        <span className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${STATUS_STYLES[storyboard.status]}`}>
          {storyboard.status === "running" && <Loader2 className="mr-1 inline h-3 w-3 animate-spin" />}
          {t(STATUS_KEYS[storyboard.status])}
        </span>
        {storyboard.model && (
          <span className="text-sm text-ink-muted">
            {t("rc3_script_model")}: <span className="font-mono">{storyboard.model.provider} / {storyboard.model.model}</span>
          </span>
        )}
        {stale && (
          <span className="rounded-full px-2.5 py-0.5 text-xs font-bold bg-status-draft/15 text-status-draft">
            {t("rc3_direction_edit_storyboard_stale")}
          </span>
        )}
        {allApproved && (
          <span className="inline-flex items-center gap-2 text-sm font-bold text-status-completed">
            <CheckCircle className="h-4 w-4" />
            {t("rc3_storyboard_approved")}
          </span>
        )}
        {storyboard.autoStart?.approvedBy && (
          <span className="text-xs text-ink-muted">
            {interpolate(t("rc3_auto_started_by"), { name: storyboard.autoStart.approvedBy.name })}
          </span>
        )}
      </div>
      {autoError && (
        <div role="alert" className="text-sm text-status-failed">
          {interpolate(t("rc3_auto_start_failed"), {
            stage: t("rc3_step_pick_video_plan"),
            code: autoError.message || autoError.code,
            step: t("rc3_step_pick_video_plan"),
          })}
        </div>
      )}

      {settings && (
        <section className="space-y-0.5 text-sm text-ink-muted">
          <h5 className="font-bold">{t("rc3_storyboard_image_settings")}</h5>
          <div>
            {t("rc3_storyboard_style")}: <span className="font-mono text-xs">{settings.stylePrompt}</span>{" "}
            <span className="text-xs text-ink-subtle">({t(STYLE_SOURCE_KEYS[settings.stylePromptSource])})</span>
          </div>
          <div>
            {t("rc3_storyboard_aspect")}: <span className="font-mono text-xs">{settings.aspectRatio}</span>{" "}
            <span className="text-xs text-ink-subtle">({t(ASPECT_SOURCE_KEYS[settings.aspectSource])})</span>
          </div>
        </section>
      )}

      {storyboard.error && (
        <div className="rounded border px-3 py-2 text-sm border-status-failed/30 bg-status-failed/10 text-status-failed">
          <span className="font-bold">{t("rc3_script_error")}</span>
          {storyboard.error.stage ? <span className="font-mono text-xs"> ({storyboard.error.stage})</span> : null}: {storyboard.error.message}
        </div>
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

      {storyboard.storyboard &&
        (storyboard.checkErrors.length > 0 ? (
          <section className="space-y-1">
            <h5 className="text-sm font-bold text-status-failed">{t("rc3_storyboard_check_errors")}</h5>
            <ul className="flex flex-wrap gap-2">
              {storyboard.checkErrors.map((code) => (
                <li key={code} className="rounded px-2 py-0.5 font-mono text-xs bg-status-failed/15 text-status-failed">
                  {code}
                </li>
              ))}
            </ul>
          </section>
        ) : (
          <p className="text-sm text-status-completed">{t("rc3_storyboard_check_clean")}</p>
        ))}

      {stale && (
        <p role="note" className="rounded border px-3 py-2 text-sm border-status-draft/30 bg-status-draft/10 text-status-draft">
          {t("rc3_direction_edit_storyboard_stale_note")}
        </p>
      )}

      {frameError && <p className="text-sm text-status-failed">{frameError}</p>}

      {showGrid && storyboard.storyboard && (
        <section className="space-y-2">
          <h5 className="text-sm font-bold text-ink-muted">{t("rc3_storyboard_frames")}</h5>
          <Rc3ShowOriginalToggle reading={reading} value={showOriginal} onChange={setShowOriginal} />
          {editable && <p className="text-sm text-ink-muted">{t("rc3_storyboard_edit_intro")}</p>}
          {editable && editApi.conflict && (
            <div role="alert" className="rounded border px-3 py-2 text-sm border-status-draft/30 bg-status-draft/10 text-status-draft">
              {t("rc3_storyboard_edit_conflict")}
            </div>
          )}
          <ul className="grid gap-3 md:grid-cols-2">
            {storyboard.storyboard.frames.map((storyboardFrame) => (
              <FrameCard
                key={storyboardFrame.shot_id}
                storyboardFrame={storyboardFrame}
                frame={frames.find((f) => f.shotId === storyboardFrame.shot_id)}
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
                onApprove={handleApprove}
                approveStartsPlan={
                  planCap !== null && !stale && completesRc3Storyboard(storyboard, frames, storyboardFrame.shot_id)
                }
                planCap={planCap}
              />
            ))}
          </ul>

          {editable && storyboard.edited && (
            <div className="flex flex-wrap items-center gap-2">
              {confirmingReset ? (
                <>
                  <span className="text-sm text-ink-muted">{t("rc3_storyboard_edit_reset_all_confirm")}</span>
                  <Button
                    className="h-auto px-3 py-1 text-sm"
                    onClick={async () => {
                      const result = await editApi.reset();
                      if (result.success) setConfirmingReset(false);
                    }}
                    disabled={editApi.pending}
                  >
                    {t("rc3_storyboard_edit_reset_all_yes")}
                  </Button>
                  <Button variant="outline" className="h-auto px-3 py-1 text-sm" onClick={() => setConfirmingReset(false)}>
                    {t("rc3_storyboard_edit_cancel")}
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
                  {t("rc3_storyboard_edit_reset_all")}
                </Button>
              )}
              <StoryboardEditErrors edit={editApi} shotId={null} />
            </div>
          )}

          {(storyboard.edits?.length ?? 0) > 0 && <StoryboardEditLog edits={storyboard.edits ?? []} />}
        </section>
      )}

      {nested && showGrid && !stale && (
        <VideoSection
          projectId={projectId}
          run={run}
          direction={direction}
          storyboard={storyboard}
          frames={frames}
        />
      )}

      {storyboard.calls.length > 0 && (
        <section className="space-y-1">
          <h5 className="text-sm font-bold text-ink-muted">{t("rc3_script_calls")}</h5>
          <ul className="space-y-1 text-sm text-ink-muted">
            {storyboard.calls.map((call) => {
              const url = rc3CallUrl(call.s3Key);
              return (
                <li key={call.s3Key} className="flex flex-wrap items-center gap-3">
                  <span>{t("rc3_storyboard_call")}</span>
                  <span className="font-mono text-xs">{call.promptVersion}</span>
                  <span className="font-mono text-xs">{(call.latencyMs / 1000).toFixed(1)}s</span>
                  {call.usage && <span className="font-mono text-xs">{call.usage.totalTokens} tok</span>}
                  {call.status === "failed" && (
                    <span className="text-xs font-bold text-status-failed">{t("rc3_script_call_failed")}</span>
                  )}
                  {url && (
                    <a href={url} target="_blank" rel="noreferrer" className="text-xs underline text-brand-strong">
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
  const canRun = !submitting && !storyboards.some((storyboard) => storyboard.status === "running");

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
    <section className="space-y-3 rounded-lg border p-4 border-line" data-testid="storyboard-section">
      <h4 className="text-base font-bold text-ink">{t("rc3_storyboard_title")}</h4>

      <div className="flex flex-wrap items-center gap-3">
        <Button className="h-auto gap-2 px-4 py-2 text-sm" onClick={handleRun} disabled={!canRun}>
          {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
          {submitting ? t("rc3_storyboard_running") : t("rc3_storyboard_run")}
        </Button>
        {running && selected && (
          <Button variant="outline" className="h-auto px-3 py-2 text-sm" onClick={() => cancelJob(selected.jobId)}>
            {t("rc3_storyboard_cancel")}
          </Button>
        )}
        {submitError && <span className="text-sm text-status-failed">{submitError}</span>}
        {jobError && (
          <span className="text-sm text-status-failed">
            {t("rc3_script_job_failed")}: {jobError}
          </span>
        )}
      </div>

      {storyboards.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("rc3_storyboard_none")}</p>
      ) : (
        <>
          <h5 className="text-sm font-bold text-ink-muted">{t("rc3_storyboard_list")}</h5>
          <div className="flex flex-wrap gap-2">
            {storyboards.map((storyboard, index) => (
              <Button
                key={storyboard.id}
                variant={storyboard.id === selected?.id ? "default" : "outline"}
                className="h-auto px-3 py-1 font-mono text-xs"
                onClick={() => setSelectedId(storyboard.id)}
              >
                #{storyboards.length - index}
              </Button>
            ))}
          </div>
          {selected && (
            <StoryboardDetail
              key={selected.id}
              projectId={projectId}
              run={run}
              direction={direction}
              storyboard={selected}
              approver={approver}
              nested={nested}
            />
          )}
        </>
      )}
    </section>
  );
}
