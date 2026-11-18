"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { CheckCircle, Loader2, Play } from "lucide-react";
import { Button } from "@/components/shadcnUI/Button";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import {
  isRc3DirectionApproved,
  isRc3DirectionApprovedEarlier,
  isRc3DirectionCurrent,
  isRc3DirectionSheetsCurrent,
  markRc3DirectionApproved,
  rc3BeatsChanged,
  rc3DirectionSheetChanges,
  rc3MissingSheets,
  rc3UnlinkedBackgrounds,
  type Rc3SheetDocsLike,
  subscribeToRc3Directions,
  subscribeToRc3Storyboards,
} from "../../services/firestore/rc3Runs";
import type {
  Rc3Direction,
  Rc3DirectionStatus,
  Rc3Issue,
  Rc3Run,
  Rc3Shot,
  Rc3Storyboard,
} from "../../services/firestore/types";
import { useRc3DirectionEdit } from "../hooks/useRc3DirectionEdit";
import { useRc3SheetDocs } from "../hooks/useRc3SheetDocs";
import {
  DirectionEditErrors,
  DirectionEditLog,
  DirectionOriginal,
  DirectionShotEditor,
  type Rc3DirectionEditApi,
} from "./DirectionShotEditor";
import { useRc3AutoStart } from "../hooks/useRc3AutoStart";
import { rc3ApproveLabel, rc3HasCurrentStoryboard } from "../utils/autoStart";
import { useRc3DirectionOrchestrator, type Rc3DirectionJobUpdate } from "../hooks/useRc3DirectionOrchestrator";
import { rc3CallUrl } from "../utils/brief";
import { StoryboardSection } from "./StoryboardSection";
import { beatTextById, isRc3DirectionEditable, isRc3ShotEdited, sheetChangeLabel, sheetImageUrl } from "../utils/direction";

const STATUS_KEYS: Record<Rc3DirectionStatus, TranslationKey> = {
  running: "rc3_direction_status_running",
  blocked: "rc3_direction_status_blocked",
  review: "rc3_direction_status_review",
  failed: "rc3_direction_status_failed",
  ready: "rc3_direction_status_ready",
};

const STATUS_STYLES: Record<Rc3DirectionStatus, string> = {
  running: "bg-blue-100 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300",
  blocked: "bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300",
  review: "bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300",
  failed: "bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300",
  ready: "bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300",
};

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

function IdList({ title, ids }: { title: string; ids: string[] }) {
  if (ids.length === 0) return null;
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm text-gray-700 dark:text-gray-300">
      <span className="font-medium">{title}</span>
      {ids.map((id) => (
        <span key={id} className="rounded bg-amber-100 px-2 py-0.5 font-mono text-xs text-amber-800 dark:bg-amber-900/40 dark:text-amber-300">
          {id}
        </span>
      ))}
    </div>
  );
}

function ShotCard({
  shot,
  direction,
  beatTexts,
  edit,
  beatsChanged,
}: {
  shot: Rc3Shot;
  direction: Rc3Direction;
  beatTexts: Record<string, string>;
  /** #1027 S3: the script beats this shot was written from have changed since. */
  beatsChanged: boolean;
  /** Null when the direction cannot be edited (#996 D1): the card is read-only. */
  edit: Rc3DirectionEditApi | null;
}) {
  const { t } = useLanguage();
  const [editing, setEditing] = useState(false);
  const edited = isRc3ShotEdited(direction, shot.shot_id);
  const field = (labelKey: TranslationKey, value: string) => (
    <div>
      <dt className="text-xs font-bold text-gray-500 dark:text-gray-400">{t(labelKey)}</dt>
      <dd className="text-sm text-gray-800 dark:text-gray-200">{value}</dd>
    </div>
  );

  return (
    <li className="space-y-2 rounded border border-gray-200 p-3 dark:border-gray-700" data-testid={`shot-${shot.shot_id}`}>
      <div className="flex flex-wrap items-center gap-3">
        <span className="font-mono text-sm font-bold">{shot.shot_id}</span>
        <span className="text-xs text-gray-500 dark:text-gray-400">
          {t("rc3_direction_shot_scene")}: <span className="font-mono">{shot.scene_id}</span>
        </span>
        {edited && (
          <span className="rounded-full bg-blue-100 px-2 py-0.5 text-xs font-bold text-blue-700 dark:bg-blue-900/40 dark:text-blue-300">
            {t("rc3_direction_edit_badge")}
          </span>
        )}
      </div>

      <div>
        <div className="text-xs font-bold text-gray-500 dark:text-gray-400">{t("rc3_direction_shot_beats")}</div>
        {shot.primary_beat_ids.length === 0 ? (
          <div className="text-sm text-gray-400">—</div>
        ) : (
          <ul className="space-y-0.5 text-sm text-gray-800 dark:text-gray-200">
            {shot.primary_beat_ids.map((beatId) => (
              <li key={beatId}>
                <span className="font-mono text-xs text-gray-500">{beatId}</span> {beatTexts[beatId] ?? ""}
              </li>
            ))}
          </ul>
        )}
      </div>

      {edit && editing ? (
        <DirectionShotEditor shot={shot} direction={direction} edit={edit} onClose={() => setEditing(false)} />
      ) : (
        <>
          <dl className="grid gap-2 sm:grid-cols-2">
            {field("rc3_direction_shot_purpose", shot.purpose)}
            {field("rc3_direction_shot_states", `${shot.entry_state} → ${shot.exit_state}`)}
            {field("rc3_direction_shot_camera", shot.camera_movement)}
            {field("rc3_direction_shot_focus", shot.focus)}
            {field("rc3_direction_shot_composition", shot.composition)}
            {field("rc3_direction_shot_audio", shot.audio_intent)}
          </dl>

          {shot.acting.length > 0 && (
            <div>
              <div className="text-xs font-bold text-gray-500 dark:text-gray-400">{t("rc3_direction_shot_acting")}</div>
              <ul className="text-sm text-gray-800 dark:text-gray-200">
                {shot.acting.map((acting) => (
                  <li key={`${acting.actor_ref}-${acting.beat_id}`}>
                    <span className="font-mono text-xs text-gray-500">
                      {acting.actor_ref} · {acting.beat_id}
                    </span>{" "}
                    {acting.instruction}
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div>
            <div className="text-xs font-bold text-gray-500 dark:text-gray-400">{t("rc3_direction_shot_assets")}</div>
            {shot.asset_ids.length === 0 ? (
              <div className="text-sm text-gray-400">{t("rc3_direction_shot_no_assets")}</div>
            ) : (
              <ul className="flex flex-wrap gap-3">
                {shot.asset_ids.map((assetId) => {
                  const source = direction.assetSources[assetId];
                  const url = sheetImageUrl(source?.imageRef);
                  return (
                    <li key={assetId} className="flex items-center gap-2 text-sm text-gray-800 dark:text-gray-200">
                      {url && (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img src={url} alt={source?.name ?? assetId} loading="lazy" className="h-24 w-24 rounded object-cover" />
                      )}
                      <span>{source?.name ?? assetId}</span>
                      <span className="font-mono text-xs text-gray-500">{assetId}</span>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </>
      )}

      {beatsChanged && (
        <div
          className="space-y-2 rounded border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200"
          data-testid={`beats-changed-${shot.shot_id}`}
        >
          <p>{t("rc3_direction_beats_changed")}</p>
          {edit && !editing && (
            <Button
              variant="outline"
              className="h-auto px-2 py-0.5 text-xs"
              onClick={() => edit.keep(shot.shot_id)}
              disabled={edit.pending}
              data-testid={`direction-keep-${shot.shot_id}`}
            >
              {t("rc3_direction_keep")}
            </Button>
          )}
        </div>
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
            {t("rc3_direction_edit_button")}
          </Button>
          {edited && (
            <Button
              variant="outline"
              className="h-auto px-2 py-0.5 text-xs"
              onClick={() => edit.reset(shot.shot_id)}
              disabled={edit.pending}
            >
              {t("rc3_direction_edit_reset_shot")}
            </Button>
          )}
        </div>
      )}

      {edited && <DirectionOriginal direction={direction} shotId={shot.shot_id} />}
      {edit && <DirectionEditErrors edit={edit} shotId={shot.shot_id} />}
    </li>
  );
}

function approvedAtLabel(direction: Rc3Direction): string {
  const at = direction.approval?.approvedAt;
  return at && typeof at.toDate === "function" ? at.toDate().toLocaleString() : "";
}

interface DirectionDetailProps {
  projectId: string;
  direction: Rc3Direction;
  run: Rc3Run;
  approver: { id: string; name: string } | null;
  /** Resolves `false` when nothing was saved (no approver or digest), so nothing is started. */
  onApprove: (direction: Rc3Direction) => Promise<boolean | void>;
  /** #1000: live prop and background docs; the direction is stale once a sheet it pinned changes. */
  sheetDocs: Rc3SheetDocsLike;
  /** #991 D5: false when a stepper step hosts this section alone, so it renders no child section. */
  nested?: boolean;
}

function DirectionDetail({ projectId, direction, run, approver, onApprove, sheetDocs, nested = true }: DirectionDetailProps) {
  const { t } = useLanguage();
  const [approving, setApproving] = useState(false);
  const [approveError, setApproveError] = useState<string | null>(null);
  const [storyboards, setStoryboards] = useState<Rc3Storyboard[]>([]);
  const [confirmingReset, setConfirmingReset] = useState(false);
  const { start: startAuto, error: autoError, clearError: clearAutoError } = useRc3AutoStart({ projectId });

  useEffect(() => {
    setStoryboards([]);
    return subscribeToRc3Storyboards(projectId, run.id, direction.id, setStoryboards);
  }, [projectId, run.id, direction.id]);

  const editApi = useRc3DirectionEdit({
    projectId,
    runId: run.id,
    directionId: direction.id,
    baseDigest: direction.directionDigest,
  });
  const editable = isRc3DirectionEditable(direction, run, storyboards, sheetDocs);

  const approved = isRc3DirectionApproved(direction);
  const approvedEarlier = isRc3DirectionApprovedEarlier(direction);
  // #995 D5: a direction made on an older script digest is stale: it can be read, not used.
  const scriptCurrent = isRc3DirectionCurrent(direction, run);
  // #1000 D10: the same treatment when a sheet the direction used was redrawn or re-described.
  const changedSheets = sheetDocs.loaded
    ? rc3DirectionSheetChanges(direction, sheetDocs.props, sheetDocs.backgrounds)
    : [];
  const current = scriptCurrent && changedSheets.length === 0;
  const canApprove = direction.status === "ready" && direction.direction !== null && !approved && current;
  const beatTexts = beatTextById(run.script);
  // #1027 S3: shots whose own beats changed since the direction was written (a note, not stale).
  const changedBeats = new Set(rc3BeatsChanged(direction, run.script));
  const approveLabel = rc3ApproveLabel("direction", {
    hasCurrentStoryboard: rc3HasCurrentStoryboard(storyboards, direction),
  });

  const handleApprove = async () => {
    setApproving(true);
    setApproveError(null);
    clearAutoError();
    try {
      const saved = await onApprove(direction);
      // The approval is saved; starting the storyboard is best effort and never undoes it (#1023 R2, R7).
      if (saved !== false) await startAuto("storyboard", { runId: run.id, directionId: direction.id });
    } catch (error) {
      console.error("Failed to approve RC3 direction:", error);
      setApproveError(t("rc3_direction_approve_failed"));
    } finally {
      setApproving(false);
    }
  };

  const hasMissing = direction.missing.characters.length > 0 || direction.missing.locations.length > 0 ||
    (direction.missing.items ?? []).length > 0;

  return (
    <div className="space-y-4 rounded-lg border border-gray-200 p-4 dark:border-gray-700">
      <div className="flex flex-wrap items-center gap-3">
        <span className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${STATUS_STYLES[direction.status]}`}>
          {direction.status === "running" && <Loader2 className="mr-1 inline h-3 w-3 animate-spin" />}
          {t(STATUS_KEYS[direction.status])}
        </span>
        {direction.model && (
          <span className="text-sm text-gray-600 dark:text-gray-400">
            {t("rc3_script_model")}: <span className="font-mono">{direction.model.provider} / {direction.model.model}</span>
          </span>
        )}
        {!scriptCurrent && (
          <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-bold text-amber-700 dark:bg-amber-900/40 dark:text-amber-300">
            {t("rc3_script_edit_direction_stale")}
          </span>
        )}
        {changedSheets.length > 0 && (
          <span
            role="status"
            className="rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-bold text-amber-700 dark:bg-amber-900/40 dark:text-amber-300"
          >
            {interpolate(t("rc3_direction_sheets_changed"), {
              labels: changedSheets.map((id) => sheetChangeLabel(id, direction.assetSources)).join(", "),
            })}
          </span>
        )}
      </div>

      {direction.error && (
        <div className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">
          <span className="font-bold">{t("rc3_script_error")}</span>
          {direction.error.stage ? <span className="font-mono text-xs"> ({direction.error.stage})</span> : null}: {direction.error.message}
        </div>
      )}

      <IssueList title={t("rc3_direction_issues")} issues={direction.issues} />

      {hasMissing && (
        <section className="space-y-1">
          <h5 className="text-sm font-bold text-gray-700 dark:text-gray-300">{t("rc3_direction_missing")}</h5>
          <IdList title={t("rc3_direction_missing_characters")} ids={direction.missing.characters} />
          <IdList title={t("rc3_direction_missing_locations")} ids={direction.missing.locations} />
          <IdList title={t("rc3_direction_missing_items")} ids={direction.missing.items ?? []} />
        </section>
      )}
      <IdList title={t("rc3_direction_unused")} ids={direction.unused.map((bg) => bg.name || bg.docId)} />
      <IdList title={t("rc3_direction_unlinked")} ids={direction.unlinked.map((bg) => bg.name || bg.docId)} />

      {direction.direction && (
        <>
          {direction.checkErrors.length > 0 ? (
            <section className="space-y-1">
              <h5 className="text-sm font-bold text-red-700 dark:text-red-300">{t("rc3_direction_check_errors")}</h5>
              <ul className="flex flex-wrap gap-2">
                {direction.checkErrors.map((code) => (
                  <li key={code} className="rounded bg-red-100 px-2 py-0.5 font-mono text-xs text-red-700 dark:bg-red-900/40 dark:text-red-300">
                    {code}
                  </li>
                ))}
              </ul>
            </section>
          ) : (
            <p className="text-sm text-green-700 dark:text-green-300">{t("rc3_direction_check_clean")}</p>
          )}

          <section className="space-y-2">
            <h5 className="text-sm font-bold text-gray-700 dark:text-gray-300">{t("rc3_direction_shots")}</h5>
            {editable && <p className="text-sm text-gray-600 dark:text-gray-400">{t("rc3_direction_edit_intro")}</p>}
            {editable && editApi.conflict && (
              <div role="alert" className="rounded border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200">
                {t("rc3_direction_edit_conflict")}
              </div>
            )}
            <ul className="space-y-3">
              {direction.direction.shots.map((shot) => (
                <ShotCard key={shot.shot_id} shot={shot} direction={direction} beatTexts={beatTexts} edit={editable ? editApi : null} beatsChanged={changedBeats.has(shot.shot_id)} />
              ))}
            </ul>
          </section>

          {editable && direction.edited && (
            <div className="flex flex-wrap items-center gap-2">
              {confirmingReset ? (
                <>
                  <span className="text-sm text-gray-700 dark:text-gray-300">{t("rc3_direction_edit_reset_all_confirm")}</span>
                  <Button
                    className="h-auto px-3 py-1 text-sm"
                    onClick={async () => {
                      const result = await editApi.reset();
                      if (result.success) setConfirmingReset(false);
                    }}
                    disabled={editApi.pending}
                  >
                    {t("rc3_direction_edit_reset_all_yes")}
                  </Button>
                  <Button variant="outline" className="h-auto px-3 py-1 text-sm" onClick={() => setConfirmingReset(false)}>
                    {t("rc3_direction_edit_cancel")}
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
                  {t("rc3_direction_edit_reset_all")}
                </Button>
              )}
              <DirectionEditErrors edit={editApi} shotId={null} />
            </div>
          )}

          {(direction.edits?.length ?? 0) > 0 && <DirectionEditLog edits={direction.edits ?? []} />}

          {direction.autoStart?.approvedBy && (
            <p className="text-xs text-gray-500 dark:text-gray-400">
              {interpolate(t("rc3_auto_started_by"), { name: direction.autoStart.approvedBy.name })}
            </p>
          )}

          <div className="flex flex-wrap items-center gap-3">
            {approvedEarlier && (
              <span className="text-sm font-medium text-amber-700 dark:text-amber-300">
                {t("rc3_direction_edit_approve_again")}
              </span>
            )}
            {approved && direction.approval ? (
              <span className="inline-flex items-center gap-2 text-sm font-medium text-green-700 dark:text-green-300">
                <CheckCircle className="h-4 w-4" />
                {interpolate(t("rc3_direction_approved_by"), {
                  name: direction.approval.approvedBy.name,
                  time: approvedAtLabel(direction),
                })}
              </span>
            ) : (
              canApprove && (
                <Button className="h-auto gap-2 px-4 py-1.5 text-sm" onClick={handleApprove} disabled={approving}>
                  {approving ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle className="h-4 w-4" />}
                  {t(approveLabel.key)}
                </Button>
              )
            )}
            {approveError && <span className="text-sm text-red-600 dark:text-red-400">{approveError}</span>}
            {autoError && (
              <span role="alert" className="text-sm text-red-600 dark:text-red-400">
                {interpolate(t("rc3_auto_start_failed"), {
                  stage: t("rc3_storyboard_step_title"),
                  code: autoError.code,
                  step: t("rc3_step_pick_storyboard"),
                })}
              </span>
            )}
          </div>
        </>
      )}

      {nested && approved && current && <StoryboardSection projectId={projectId} run={run} direction={direction} approver={approver} />}

      {direction.calls.length > 0 && (
        <section className="space-y-1">
          <h5 className="text-sm font-bold text-gray-700 dark:text-gray-300">{t("rc3_script_calls")}</h5>
          <ul className="space-y-1 text-sm text-gray-600 dark:text-gray-400">
            {direction.calls.map((call) => {
              const url = rc3CallUrl(call.s3Key);
              return (
                <li key={call.s3Key} className="flex flex-wrap items-center gap-3">
                  <span>{t("rc3_direction_call")}</span>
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

interface DirectionSectionProps {
  projectId: string;
  /** A run whose script the PD approved; the parent shows this section only then. */
  run: Rc3Run;
  /** The session user, written as the approver; null disables approving. */
  approver: { id: string; name: string } | null;
  /** #991 D5: false when a stepper step hosts this section alone, so it renders no child section. */
  nested?: boolean;
  /** Opens the Sheets step; the readiness block (#1025 R7) shows its link only when given. */
  onGoToSheets?: () => void;
}

/**
 * RC3 Direction (#981): runs 03 on an approved script, lists the directions of the run and
 * shows the selected one's shots with the sheets the server linked. The PD approves a `ready`
 * direction here; the approval is written by this page, never by the backend.
 */
export function DirectionSection({ projectId, run, approver, nested = true, onGoToSheets }: DirectionSectionProps) {
  const { t } = useLanguage();
  const [directions, setDirections] = useState<Rc3Direction[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [jobError, setJobError] = useState<string | null>(null);

  useEffect(() => {
    setDirections([]);
    setSelectedId(null);
    return subscribeToRc3Directions(projectId, run.id, setDirections);
  }, [projectId, run.id]);

  const handleJobUpdate = useCallback((update: Rc3DirectionJobUpdate) => {
    if (update.status === "failed" || update.status === "cancelled") {
      setJobError(update.error ?? update.status);
    }
  }, []);

  const { submitJob, cancelJob, pendingCompletedUpdates, clearPendingUpdates } = useRc3DirectionOrchestrator({
    projectId,
    runId: run.id,
    onJobUpdate: handleJobUpdate,
  });

  // Jobs that finished while this page was closed: apply once, then clear.
  useEffect(() => {
    if (pendingCompletedUpdates.length === 0) return;
    pendingCompletedUpdates.forEach(handleJobUpdate);
    clearPendingUpdates();
  }, [pendingCompletedUpdates, handleJobUpdate, clearPendingUpdates]);

  const sheetDocs = useRc3SheetDocs(projectId);

  // What an automatic start would wait for (#1025 R7): shown while no direction is on this script.
  const readiness = useMemo(() => {
    if (!sheetDocs.loaded || directions.some((direction) => isRc3DirectionCurrent(direction, run))) return null;
    const missing = rc3MissingSheets(run.script, sheetDocs.props, sheetDocs.backgrounds);
    if (missing.characters.length === 0 && missing.locations.length === 0) return null;
    const unlinked = rc3UnlinkedBackgrounds(sheetDocs.backgrounds).map((bg) => bg.name || bg.id);
    return { ...missing, unlinked };
  }, [sheetDocs, directions, run]);

  const selected = directions.find((direction) => direction.id === selectedId) ?? directions[0] ?? null;
  const running = selected?.status === "running";
  const canRun = !submitting && !directions.some((direction) => direction.status === "running");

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

  const handleApprove = async (direction: Rc3Direction) => {
    if (!approver || !direction.directionDigest) return false;
    await markRc3DirectionApproved(projectId, run.id, direction.id, direction.directionDigest, approver);
    return true;
  };

  return (
    <section className="space-y-3 rounded-lg border border-gray-200 p-4 dark:border-gray-700">
      <h4 className="text-base font-bold text-gray-900 dark:text-gray-100">{t("rc3_direction_title")}</h4>

      <div className="flex flex-wrap items-center gap-3">
        <Button className="h-auto gap-2 px-4 py-2 text-sm" onClick={handleRun} disabled={!canRun}>
          {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
          {submitting ? t("rc3_direction_running") : t("rc3_direction_run")}
        </Button>
        {running && selected && (
          <Button variant="outline" className="h-auto px-3 py-2 text-sm" onClick={() => cancelJob(selected.jobId)}>
            {t("rc3_direction_cancel")}
          </Button>
        )}
        {submitError && <span className="text-sm text-red-600 dark:text-red-400">{submitError}</span>}
        {jobError && (
          <span className="text-sm text-red-600 dark:text-red-400">
            {t("rc3_script_job_failed")}: {jobError}
          </span>
        )}
      </div>

      {readiness && (
        <section className="space-y-1 rounded border border-amber-200 bg-amber-50 px-3 py-2 dark:border-amber-900 dark:bg-amber-950/30">
          <h5 className="text-sm font-bold text-amber-800 dark:text-amber-300">{t("rc3_direction_sheets_needed")}</h5>
          <IdList title={t("rc3_direction_missing_characters")} ids={readiness.characters} />
          <IdList title={t("rc3_direction_missing_locations")} ids={readiness.locations} />
          <IdList title={t("rc3_direction_link_backgrounds")} ids={readiness.unlinked} />
          {onGoToSheets && (
            <Button variant="outline" className="h-auto px-3 py-1 text-sm" onClick={onGoToSheets}>
              {t("rc3_direction_go_to_sheets")}
            </Button>
          )}
        </section>
      )}

      {directions.length === 0 ? (
        <p className="text-sm text-gray-500 dark:text-gray-400">{t("rc3_direction_none")}</p>
      ) : (
        <>
          <h5 className="text-sm font-bold text-gray-700 dark:text-gray-300">{t("rc3_direction_list")}</h5>
          <div className="flex flex-wrap gap-2">
            {directions.map((direction, index) => (
              <Button
                key={direction.id}
                variant={direction.id === selected?.id ? "default" : "outline"}
                className="h-auto px-3 py-1 font-mono text-xs"
                onClick={() => setSelectedId(direction.id)}
              >
                #{index + 1}
                {!isRc3DirectionCurrent(direction, run) && (
                  <span className="ml-1 text-amber-600 dark:text-amber-400" title={t("rc3_script_edit_direction_stale")}>
                    ⚠
                  </span>
                )}
                {isRc3DirectionCurrent(direction, run) && !isRc3DirectionSheetsCurrent(direction, sheetDocs) && (
                  <span className="ml-1 text-amber-600 dark:text-amber-400" title={t("rc3_direction_sheets_changed_short")}>
                    ⚠
                  </span>
                )}
              </Button>
            ))}
          </div>
          {selected && (
            <DirectionDetail
              key={selected.id}
              projectId={projectId}
              direction={selected}
              run={run}
              approver={approver}
              onApprove={handleApprove}
              sheetDocs={sheetDocs}
              nested={nested}
            />
          )}
        </>
      )}
    </section>
  );
}
