"use client";

import { useEffect, useMemo, useState, type ReactNode } from "react";
import { BadgeCheck, BookOpen, CheckCircle, ChevronRight, Cpu, ExternalLink, Loader2, ShieldCheck } from "lucide-react";
import { Disclosure, DocumentView, Panel, SegmentTabs, StatusPill } from "@/features/studio/Workspace";
import { cn } from "@/ui";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import {
  isRc3ScriptApproved,
  isRc3ScriptApprovedEarlier,
  Rc3ApprovalError,
  rc3MissingSheets,
  saveRc3SceneText,
  subscribeToRc3Directions,
} from "../../services/firestore/rc3Runs";
import { ApproveAnyway } from "./ApproveAnyway";
import { BlockedRunPanel } from "./BlockedRunPanel";
import { FailedRunPanel } from "./FailedRunPanel";
import { FidelityContractPanel } from "./FidelityContractPanel";
import { Rc3Progress } from "./Rc3Progress";
import { useRc3Config } from "@/lib/rc3/useRc3Config";
import type { IdConverterEntity, Rc3Call, Rc3Direction, Rc3Issue, Rc3Run } from "../../services/firestore/types";
import { rc3CallUrl } from "../utils/brief";
import { approvalLabels, docVersions } from "../utils/revision";
import { glossaryGaps } from "../utils/sheets";
import type { OutdatedReason, SourceMatch } from "../utils/sourceVersion";
import { useRc3AutoStart } from "../hooks/useRc3AutoStart";
import { requestFix } from "@/lib/nav/fixTarget";
import { useRc3SheetDocs } from "../hooks/useRc3SheetDocs";
import { rc3ApproveLabel, rc3HasCurrentDirection, rc3AutoStartErrorText } from "../utils/autoStart";
import { GlossaryGaps } from "./GlossaryGaps";
import { SemanticReview } from "./SemanticReview";
import { SourceChecks, visibleSourceChecks } from "./SourceChecks";
import { StoryPlanSummary, showsStoryPlanPanel } from "./StoryPlanSummary";
import { CheckActionButtons, ReviewList, ReviewSummary, checkCardActions, checkTitleKey, useLocationLabel, type CheckCardActions } from "./ReviewPanel";
import { everyErrorAllowsReason, reasonCanApprove } from "../utils/scriptRepairs";
import { blockingItems, buildReviewItems, reviewCounts } from "../utils/reviewItems";
import { blockedReason } from "../utils/blockedRun";
import { runDisplay, runErrorStage, runErrorText } from "../utils/runDisplay";
import { DirectionSection } from "./DirectionSection";
import { DurationAdviceNote } from "./DurationAdviceNote";
import { ScriptBeatEditor } from "./ScriptBeatEditor";
import { SceneTextPanel, sceneTextOptions } from "./SceneTextPanel";
import { NextBlockedNote } from "../../StudioChrome";
import { scenesOf } from "../utils/screenplay";

const CALL_STAGE_KEYS: Record<Rc3Call["stage"], TranslationKey> = {
  rc3_story_understanding: "rc3_script_call_story",
  rc3_adaptation_script: "rc3_script_call_script",
};

function IssueList({ title, issues }: { title: string; issues: Rc3Issue[] }) {
  if (issues.length === 0) return null;
  return (
    <section className="space-y-2">
      <h4 className="text-xs font-semibold uppercase tracking-[0.08em] text-status-draft">{title}</h4>
      <ul className="space-y-2 text-sm text-ink-muted">
        {issues.map((issue, index) => (
          <li key={`${issue.code}-${index}`} className="rounded-xl border border-status-draft/25 bg-status-draft/[0.07] px-3 py-2.5">
            <span className="font-mono text-xs font-semibold text-status-draft">{issue.code}</span>{" "}
            <span className="font-mono text-xs text-ink-subtle">{issue.path}</span>
            <div className="mt-1 leading-relaxed text-ink">{issue.message}</div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function approvedAtLabel(run: Rc3Run): string {
  const at = run.approval?.approvedAt;
  return at && typeof at.toDate === "function" ? at.toDate().toLocaleString() : "";
}

interface RunDetailProps {
  run: Rc3Run;
  /** #1100: the runs of this run's part, newest first, as the run list shows them; the pill's look comes from it. */
  partRuns: Rc3Run[];
  onApprove: (run: Rc3Run, reason?: string) => Promise<void>;
  /** Needed for the Direction section (#981), which shows once the script is approved. */
  projectId?: string | null;
  /** The session user, written as the direction approver. */
  approver?: { id: string; name: string } | null;
  /** #991 D5: false when a stepper step hosts this section alone, so it renders no child section. */
  nested?: boolean;
  /** The project glossary (#1013). `null` or empty: nothing to compare, so no gap list. */
  glossary?: IdConverterEntity[] | null;
  /** Audit RC3-03: whether the run was written from the applied story. An outdated run cannot be approved, so no
   *  paid Direction starts from it; the backend refuses it too. */
  sourceMatch?: SourceMatch;
  /** UX follow-up (21 Nov): why the run is outdated, so a glossary-only change is named as such. */
  outdatedReason?: OutdatedReason;
  /**
   * Step 2 UX: `workspace` (the Script step) renders the document and the checks as two cells of the page's workspace
   * grid (`[grid-area:center]`, `[grid-area:right]`), each bounded to the screen with its own scroll, and an actionable
   * Review panel. `stacked` (default) is the layout as before.
   */
  layout?: "stacked" | "workspace";
  /** Workspace only: shown at the top of the document cell (the "written from an earlier story" notice). */
  banner?: ReactNode;
  /** #1030 R8: open the beat editor on this beat ("Shorten the line" from the video step). */
  focusBeatId?: string | null;
  onFocusDone?: () => void;
  /** #1070, workspace only: the Next button under the approval, and why it is off. */
  onNext?: () => void;
  nextBlockedReason?: string | null;
  /**
   * #1091: the toolbar's "Write script" action, offered on checks only a new script clears (workspace), and #1093 on a
   * blocked run's panel (both layouts).
   */
  onRunAgain?: () => void;
  /** #1091, #1093: off exactly when the toolbar's button is. */
  runAgainDisabled?: boolean;
}

export function RunDetail({
  run,
  partRuns,
  onApprove,
  projectId = null,
  approver = null,
  nested = true,
  glossary = null,
  sourceMatch,
  outdatedReason,
  layout = "stacked",
  banner,
  focusBeatId = null,
  onFocusDone,
  onNext,
  nextBlockedReason = null,
  onRunAgain,
  runAgainDisabled = false,
}: RunDetailProps) {
  const { t } = useLanguage();
  // #1070: the workspace reads and edits on one tab (`review`); the stacked layout keeps `screenplay` and `edit`.
  const editView = layout === "workspace" ? "review" : "edit";
  // #1030 R8: a beat to shorten opens the lines straight away.
  const [view, setView] = useState<"story" | "screenplay" | "edit" | "review">(focusBeatId ? editView : "story");
  useEffect(() => {
    if (focusBeatId) setView(editView);
  }, [focusBeatId, editView]);
  const [approving, setApproving] = useState(false);
  const [approveError, setApproveError] = useState<string | null>(null);
  // Audit P0.3: the server asked for a reason to approve over check errors that allow it.
  const [needsReason, setNeedsReason] = useState(false);
  // #1091 D4: a check card's "Approve with a reason" brings the reason box into view and focuses it.
  const [reasonFocus, setReasonFocus] = useState(0);
  // Audit P1.1: the fidelity contract, where the server runs it.
  const config = useRc3Config();
  // Approval saved but Direction waits for sheets (#1025 R6): count of what is missing.
  const [waitingCount, setWaitingCount] = useState<number | null>(null);
  // Step 2 UX: the line a Review action asked for (opened in "Edit lines").
  const [focus, setFocus] = useState<{ beatId: string; nonce: number } | null>(null);
  const locationLabel = useLocationLabel();

  const { error: autoError, clearError: clearAutoError } = useRc3AutoStart({ projectId });

  const sheetDocs = useRc3SheetDocs(projectId);
  // #1027 S17: a direction that still fits the script covers a re-approval, so the label is plain.
  const [directions, setDirections] = useState<Rc3Direction[]>([]);
  useEffect(() => {
    setDirections([]);
    if (!projectId) return;
    return subscribeToRc3Directions(projectId, run.id, setDirections);
  }, [projectId, run.id]);
  // The same test the backend applies; empty while the sheet docs load, so the label fails open.
  const missingCount = useMemo(() => {
    if (!sheetDocs.loaded) return 0;
    const missing = rc3MissingSheets(run.script, sheetDocs.props, sheetDocs.backgrounds);
    return missing.characters.length + missing.locations.length;
  }, [sheetDocs, run.script]);

  const approved = isRc3ScriptApproved(run);
  const approvedEarlier = isRc3ScriptApprovedEarlier(run);
  // Editing needs a ready run (#995 D8); a run that left ready also drops the tab.
  const canEdit = run.status === "ready" && Boolean(projectId) && run.script !== null;
  const activeView = view === "review" || (view === "edit" && !canEdit) ? "story" : view;
  // Production overhaul 12-18: an optional length suggestion; read again after an edit (the script's digest).
  const durationNote =
    projectId && run.status === "ready" && run.script ? (
      <DurationAdviceNote projectId={projectId} runId={run.id} refreshKey={run.views?.scriptDigest ?? null} testId="script-duration-advice" />
    ) : null;
  const outdated = sourceMatch === "outdated";
  const canApprove = run.status === "ready" && run.views !== null && !approved && !outdated;
  const gaps = useMemo(
    () =>
      run.script
        ? glossaryGaps({ script: run.script, storyPack: run.storyPack, glossary, sourceItemRefs: run.sourceItemRefs })
        : [],
    [run.script, run.storyPack, run.sourceItemRefs, glossary]
  );

  const sceneTextChoices = useMemo(
    () => sceneTextOptions({ script: run.script, sourceItemRefs: run.sourceItemRefs, sceneText: run.sceneText }),
    [run.script, run.sourceItemRefs, run.sceneText]
  );

  const approveSpec = rc3ApproveLabel("script", { missingCount, hasCurrentDirection: rc3HasCurrentDirection(directions, run) });
  const approveLabel = approveSpec.params ? interpolate(t(approveSpec.key), approveSpec.params) : t(approveSpec.key);

  const handleApprove = async (reason?: string) => {
    setApproving(true);
    setApproveError(null);
    clearAutoError();
    setWaitingCount(null);
    try {
      if (reason) await onApprove(run, reason);
      else await onApprove(run);
      setNeedsReason(false);
      // Handoff §4.9: approving only saves the decision. Direction is started from its own step,
      // with its own cost confirmation; nothing paid starts here.
      // The next step still needs these sheets: say so now, so the way forward is clear.
      if (typeof missingCount === "number" && missingCount > 0) setWaitingCount(missingCount);
    } catch (error) {
      console.error("Failed to approve RC3 script:", error);
      if (error instanceof Rc3ApprovalError) {
        // Audit N4: the server refuses a script of an earlier story or glossary; say so in the producer's language.
        setApproveError(
          error.code === "script_source_outdated"
            ? t("rc3_script_outdated_no_approve")
            : error.code === "script_glossary_outdated"
              ? t("rc3_script_outdated_glossary_no_approve")
              : // #1091 D11: errors no reason can clear; say so in the producer's language.
                error.code === "check_errors"
                ? t("rc3_script_approve_refused_check_errors")
                : error.message
        );
        setNeedsReason(error.code === "override_reason_required");
      } else {
        setApproveError(t("rc3_script_approve_failed"));
      }
    } finally {
      setApproving(false);
    }
  };

  const views = canEdit ? (["story", "screenplay", "edit"] as const) : (["story", "screenplay"] as const);
  const viewLabel = (tab: "story" | "screenplay" | "edit") =>
    t(tab === "story" ? "rc3_script_view_story" : tab === "screenplay" ? "rc3_script_view_screenplay" : "rc3_script_edit_tab");
  const hasChecks =
    Boolean(run.views) ||
    run.storyIssues.length > 0 ||
    run.scriptIssues.length > 0 ||
    (run.sourceChecks?.findings?.length ?? 0) > 0 ||
    (run.sourceChecks?.failed?.length ?? 0) > 0;
  const gapIds = useMemo(() => new Set(gaps.map((g) => g.id)), [gaps]);
  // #1093: a blocked run wrote no script; the document area says why and offers a new run.
  const blocked = blockedReason(run);
  const blockedPanel = blocked ? (
    <BlockedRunPanel reason={blocked} onRunAgain={onRunAgain} runAgainDisabled={runAgainDisabled} />
  ) : null;
  // #1100: a run that didn't finish, or that the PD stopped, gets a panel too, never a red box (spec D9, D10).
  const display = runDisplay(run, partRuns);
  const failedPanel =
    display.kind === "failed" || display.kind === "stopped" ? (
      <FailedRunPanel
        stopped={display.kind === "stopped"}
        errorText={runErrorText(run)}
        errorStage={runErrorStage(run)}
        onRunAgain={onRunAgain}
        runAgainDisabled={runAgainDisabled}
      />
    ) : null;
  const errorStage = runErrorStage(run);
  // Spec D10: kept for any status added later; today every unfinished run has a panel.
  const errorBox =
    run.error && !failedPanel ? (
      <div className="rounded-2xl border border-status-failed/30 bg-status-failed/10 px-4 py-3 text-sm text-status-failed">
        <span className="font-semibold">{t("rc3_script_error")}</span>
        {errorStage ? <span className="font-mono text-xs"> ({errorStage})</span> : null}: {runErrorText(run)}
      </div>
    ) : null;
  // #1104: "v{n}" per saved change, derived from the edit log; none when the log can't back it.
  const versions = docVersions(run.views?.scriptDigest, run.edits);
  const labels = approvalLabels(versions, run.approval?.scriptDigest, run.approval?.approvedAt, approved);
  const approvedKnown = labels.approved !== null && labels.current !== null;
  const statusPill = (
    <>
      <StatusPill tone={display.tone}>{t(display.labelKey)}</StatusPill>
      {labels.current !== null && (
        <span className="font-mono text-xs text-ink-muted" data-testid="script-version">
          {interpolate(t("rc3_version_tag"), { n: labels.current })}
        </span>
      )}
    </>
  );

  const approvedLine =
    approved && run.approval ? (
      <p className="flex items-start gap-2 text-sm font-medium text-status-completed">
        <CheckCircle className="mt-0.5 size-4 shrink-0" aria-hidden />
        <span>
          {labels.approved !== null
            ? interpolate(t("rc3_version_approved_by"), {
                n: labels.approved,
                name: run.approval.approvedBy.name,
                time: approvedAtLabel(run),
              })
            : interpolate(t("rc3_script_approved_by"), {
                name: run.approval.approvedBy.name,
                time: approvedAtLabel(run),
              })}
        </span>
      </p>
    ) : null;

  // Shared by both layouts: the approval decision, and what the model did.
  const approvalBody = (
    <>
      {approvedLine ? (
        approvedLine
      ) : outdated && run.status === "ready" ? (
        <p role="status" className="text-sm text-status-draft" data-testid="script-outdated-no-approve">
          {t(
            outdatedReason === "glossary_changed"
              ? "rc3_script_outdated_glossary_no_approve"
              : "rc3_script_outdated_no_approve"
          )}
        </p>
      ) : (
        canApprove && (
          <Button className="h-11 w-full gap-2" onClick={() => handleApprove()} disabled={approving}>
            {approving ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle className="h-4 w-4" />}
            {projectId ? approveLabel : t("rc3_script_approve")}
          </Button>
        )
      )}
      {approvedEarlier && approvedKnown && run.approval && (
        <div role="status" className="space-y-1 text-sm font-medium text-status-draft" data-testid="script-approved-earlier">
          <p>
            {interpolate(t("rc3_version_approved_earlier"), {
              approved: labels.approved as number,
              name: run.approval.approvedBy.name,
              time: approvedAtLabel(run),
              current: labels.current as number,
            })}
          </p>
          <p>{t("rc3_script_approve_to_use")}</p>
        </div>
      )}
      {approvedEarlier && !approvedKnown && (
        <span role="status" className="block text-sm font-medium text-status-draft">
          {t("rc3_script_edit_approve_again")}
          {run.approval && (
            <span className="mt-1 block font-normal text-ink-muted">
              {interpolate(t("rc3_script_approved_by"), {
                name: run.approval.approvedBy.name,
                time: approvedAtLabel(run),
              })}
            </span>
          )}
        </span>
      )}
      {approveError && <p className="text-sm text-status-failed">{approveError}</p>}
      {needsReason && !approved && !outdated && (
        <ApproveAnyway
          testId="script-approve-anyway"
          busy={approving}
          onApprove={(reason) => handleApprove(reason)}
          focusNonce={reasonFocus}
        />
      )}
      {waitingCount !== null && (
        // Batch 2 and #1025: the approval is saved and direction waits for the sheets. The
        // count comes with #1025's lists; a refusal without lists keeps batch 2's line.
        <span role="status" className="block text-sm text-status-draft" data-testid="direction-waits-for-sheets">
          {waitingCount > 0
            ? interpolate(t("rc3_direction_waits_for_sheets"), { count: waitingCount })
            : t("rc3_auto_start_waits_for_sheets")}
          {/* Handoff §4.4: the way forward, one click away. */}
          <button
            type="button"
            onClick={() => requestFix({ stage: 41, id: "sheets-library" })}
            className="ml-2 font-medium text-brand-strong underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/60"
            data-testid="direction-waits-open-sheets"
          >
            {t("fix_open_characters_places")}
          </button>
        </span>
      )}
      {autoError && (
        <span role="alert" className="block text-sm text-status-failed">
          {rc3AutoStartErrorText(autoError, t, { stage: t("rc3_direction_step_title"), step: t("rc3_step_pick_direction") })}
        </span>
      )}
    </>
  );
  const callsDisclosure = (className?: string, listClassName?: string) =>
    run.calls.length > 0 || run.model ? (
      <Disclosure title={t("rc3_script_calls")} icon={Cpu} className={className}>
        {run.model && (
          <p className="border-b border-line px-5 py-3 text-xs text-ink-subtle">
            {t("rc3_script_model")}: <span className="font-mono text-ink-muted">{run.model.provider} / {run.model.model}</span>
          </p>
        )}
        <ul className={cn("divide-y divide-line text-sm text-ink-muted", listClassName)}>
          {run.calls.map((call) => {
            const url = rc3CallUrl(call.s3Key);
            return (
              <li key={call.s3Key} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-3">
                <span className="text-ink">{t(CALL_STAGE_KEYS[call.stage])}</span>
                <span className="font-mono text-xs">{call.promptVersion}</span>
                <span className="font-mono text-xs">{(call.latencyMs / 1000).toFixed(1)}s</span>
                {call.usage && <span className="font-mono text-xs">{call.usage.totalTokens} tok</span>}
                {call.status === "failed" && (
                  // #1100: yellow like the run's own "Didn't finish", never red.
                  <span className="text-xs font-semibold text-status-draft">{t("rc3_script_call_failed")}</span>
                )}
                {url && (
                  <a
                    href={url}
                    target="_blank"
                    rel="noreferrer"
                    className="ml-auto inline-flex items-center gap-1 text-xs text-brand-strong underline-offset-4 hover:underline"
                  >
                    {t("rc3_script_call_open")}
                    <ExternalLink className="size-3" aria-hidden />
                  </a>
                )}
              </li>
            );
          })}
        </ul>
      </Disclosure>
    ) : null;

  if (layout === "workspace") {
    const workspaceView = view === "review" ? "review" : "story";
    // The rows need the project and a script with lines; a run that cannot be edited shows them read-only.
    const hasRows = Boolean(projectId) && scenesOf(run.script).some((scene) => scene.beats.length > 0);
    const goToBeat =
      run.views && hasRows
        ? (beatId: string) => {
            setView("review");
            setFocus((prev) => ({ beatId, nonce: (prev?.nonce ?? 0) + 1 }));
          }
        : undefined;
    // The server's rule: with the workflow contract on it asks for a fix (or a reason) before approving check errors.
    const workflowContract = config?.workflowContract ?? true;
    const reviewItems = buildReviewItems({ run, gaps, outdated, outdatedReason, workflowContract });
    // #1091: what the check cards may offer. Nothing new on a run that is approved or outdated (R11).
    const open = !approved && !outdated;
    const reasonOk = open && canApprove && reasonCanApprove(run.checkErrors, workflowContract);
    const checkCardsActions: CheckCardActions = {
      reasonCanApprove: reasonOk,
      // A run that cannot be approved any more never says "after the others" (R11).
      everyErrorAllowsReason: !open || everyErrorAllowsReason(run.checkErrors),
      closed: !open,
      onApproveWithReason: reasonOk
        ? () => {
            setApproveError(null);
            setNeedsReason(true);
            setView("review");
            setReasonFocus((n) => n + 1);
          }
        : undefined,
      onRunAgain: open ? onRunAgain : undefined,
      runAgainDisabled,
    };
    const sourceVisible = visibleSourceChecks(run.sourceChecks, gapIds, run.views?.scriptDigest);
    const counts = reviewCounts(reviewItems, {
      warnings: sourceVisible?.warnings.length ?? 0,
      notes: (sourceVisible?.notes.length ?? 0) + (sourceVisible && (sourceVisible.stale || sourceVisible.failed > 0) ? 1 : 0),
    });
    const blockingChecks = blockingItems(reviewItems).flatMap((item) => (item.kind === "check" ? [item] : []));
    const blockingDecisions = blockingChecks.map((item) => checkCardActions(item, checkCardsActions));

    return (
      <>
        {/* The document: header and tabs stay, the text or the lines scroll. */}
        <section
          className="flex min-w-0 flex-col rounded-3xl border border-line bg-surface-raised/40 shadow-card [grid-area:center] xl:min-h-0 xl:overflow-hidden"
          data-testid="script-editor"
        >
          <div className="shrink-0 space-y-4 border-b border-line px-5 py-4">
            {banner}
            <div className="flex flex-wrap items-center gap-3">
              {statusPill}
              <Rc3Progress progress={run.progress} busy={run.status === "running"} testId="run-progress" />
              {run.previousStateFrom && (
                <span className="text-xs text-ink-muted" data-testid="run-previous-state">
                  {t("rc3_script_previous_state")}
                </span>
              )}
              {run.views && (
                <span className="ml-auto">
                  <SegmentTabs
                    items={[
                      { id: "story" as const, label: t("rc3_script_view_story") },
                      { id: "review" as const, label: t("rc3_script_review_tab") },
                    ]}
                    value={workspaceView}
                    onChange={setView}
                  />
                </span>
              )}
            </div>
            {errorBox}
          </div>
          {(blockedPanel || failedPanel) && (
            // #1093, #1100: the "no script" body, for a blocked run's panel and a failed or stopped run's.
            <div className="max-h-[75dvh] min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-5 xl:max-h-none" data-testid="script-blocked-scroll">
              {blockedPanel}
              {failedPanel}
            </div>
          )}
          {run.views && (
            <div
              // One scroll for the document at every width: bounded by the screen below xl too, so a long script never
              // makes the page itself long; from xl the column's height bounds it.
              className="max-h-[75dvh] min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-5 xl:max-h-none"
              data-testid="script-editor-scroll"
            >
              {config?.fidelityContract && projectId && (
                <FidelityContractPanel
                  projectId={projectId}
                  partIndex={run.source?.partIndex ?? 0}
                  runId={run.id}
                  editorName={approver?.name ?? ""}
                  scriptDigest={run.views?.scriptDigest}
                  presentation="dialog"
                />
              )}
              {workspaceView === "story" ? (
                <DocumentView className="max-h-none overflow-visible">{run.views.story}</DocumentView>
              ) : hasRows && projectId ? (
                <ScriptBeatEditor
                  run={run}
                  projectId={projectId}
                  variant="rows"
                  readOnly={!canEdit}
                  glossary={glossary}
                  focusBeatId={focus?.beatId}
                  focusNonce={focus?.nonce}
                  stickyActions
                  openBeatId={focusBeatId}
                  onOpenDone={onFocusDone}
                />
              ) : (
                <DocumentView className="max-h-none overflow-visible">{run.views.screenplay}</DocumentView>
              )}
            </div>
          )}
          {/* #1070: the decision stays under the document, outside its scroll. */}
          {run.views && (
            <div
              className="max-h-[45dvh] shrink-0 space-y-3 overflow-y-auto border-t border-line px-5 py-4"
              data-testid="script-approval-footer"
            >
              {workspaceView === "review" ? (
                <>
                  {!approved && !outdated && run.status === "ready" && blockingChecks.length > 0 && (
                    <div className="space-y-2 rounded-xl border border-status-failed/25 bg-status-failed/[0.06] px-3 py-2.5" data-testid="approval-attention">
                      <p className="text-sm font-semibold text-status-failed">{t("rc3_review_approval_attention")}</p>
                      <ul className="space-y-1 text-xs text-ink">
                        {blockingChecks.map((item, i) => {
                          const where = item.locations[0];
                          const unplaced = item.unplaced[0];
                          return (
                            <li key={item.code} className="flex min-w-0 items-center gap-2" data-testid={`approval-attention-${item.code}`}>
                              <span className="min-w-0 flex-1 truncate" title={t(checkTitleKey(item.code))}>
                                {t(checkTitleKey(item.code))}
                              </span>
                              {/* #1091 D7, D10: a line to open only where editing it clears the check; else where it is. */}
                              {goToBeat && where && blockingDecisions[i].goToLine ? (
                                <button
                                  type="button"
                                  onClick={() => goToBeat(where.beatId)}
                                  className="shrink-0 font-medium text-brand-strong underline-offset-4 outline-none hover:underline focus-visible:underline"
                                >
                                  {locationLabel(where)}
                                </button>
                              ) : where ? (
                                <span className="shrink-0 text-ink-muted">{locationLabel(where)}</span>
                              ) : unplaced ? (
                                <span className="shrink-0 text-ink-muted">{unplaced === "?" ? t("rc3_review_unplaced_no_id") : unplaced}</span>
                              ) : null}
                            </li>
                          );
                        })}
                      </ul>
                      {/* #1091 D10: one action row for the list, not one per row. */}
                      <CheckActionButtons
                        approveWithReason={blockingDecisions.some((d) => d.approveWithReason)}
                        runAgain={blockingDecisions.some((d) => d.runAgain)}
                        actions={checkCardsActions}
                      />
                    </div>
                  )}
                  {approvalBody}
                  {onNext && (
                    <div className="flex flex-wrap items-center justify-end gap-3">
                      <NextBlockedNote reason={nextBlockedReason} className="mr-auto" />
                      <Button className="h-10 gap-1" variant="secondary" onClick={onNext} disabled={Boolean(nextBlockedReason)}>
                        {t("mithril_next")}
                        <ChevronRight className="h-4 w-4" aria-hidden />
                      </Button>
                    </div>
                  )}
                </>
              ) : (
                (approvedLine ?? (
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <p className="text-sm text-ink-muted">{t("rc3_script_story_go_review")}</p>
                    <Button className="h-10 gap-1" onClick={() => setView("review")}>
                      {t("rc3_script_review_tab")}
                      <ChevronRight className="h-4 w-4" aria-hidden />
                    </Button>
                  </div>
                ))
              )}
            </div>
          )}
        </section>

        {/* Review and what the model did: one scroll for the column. */}
        <aside className="flex min-w-0 flex-col gap-4 [grid-area:right] xl:min-h-0 xl:overflow-y-auto" data-testid="script-review-column">
          {/* Production overhaul 12-18: the story may need more time than the chosen length; advice only. */}
          {durationNote}
          {/* Stream B: how the story was planned for its length, or why it has no plan; only on a run of the switch. */}
          {showsStoryPlanPanel(run.narrativePlan) && (
            <Panel title={t("rc3_story_plan_title")} icon={BookOpen} className="xl:shrink-0">
              <StoryPlanSummary plan={run.narrativePlan} check={run.narrativeCheck} scriptDigest={run.views?.scriptDigest} />
            </Panel>
          )}
          {hasChecks && (
            <Panel title={t("rc3_ws_checks")} icon={ShieldCheck} className="xl:shrink-0" bodyClassName="space-y-4">
              <ReviewSummary counts={counts} noScript={Boolean(blocked)} />
              <ReviewList items={reviewItems} onGoToBeat={goToBeat} actions={checkCardsActions} />
              {/* Audit RC3-06 / RC3-13: compared with the story text; warn-only. */}
              <SourceChecks
                checks={run.sourceChecks}
                shownIds={gapIds}
                scriptDigest={run.views?.scriptDigest}
                script={run.script}
                storyPack={run.storyPack}
                onGoToBeat={goToBeat}
              />
              {/* #1059: advisory; never part of the counts above or of the approval. */}
              <SemanticReview run={run} projectId={projectId} enabled={config?.semanticReview === true} onGoToBeat={goToBeat} />
            </Panel>
          )}

          {callsDisclosure("xl:shrink-0", "max-h-72 overflow-y-auto")}
        </aside>
      </>
    );
  }

  return (
    <div className="space-y-5">
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_19rem]">
        {/* The document */}
        <section className="min-w-0 space-y-4 rounded-3xl border border-line bg-surface-raised/40 p-5 shadow-card">
          <div className="flex flex-wrap items-center gap-3">
            {statusPill}
            <Rc3Progress progress={run.progress} busy={run.status === "running"} testId="run-progress" />
            {run.previousStateFrom && (
              // Batch 8: 01 read where the previous episode left its characters and props.
              <span className="text-xs text-ink-muted" data-testid="run-previous-state">
                {t("rc3_script_previous_state")}
              </span>
            )}
          </div>

          {errorBox}

          {blockedPanel}
          {failedPanel}

          {run.views && (
            <div className="space-y-4">
              <SegmentTabs items={views.map((tab) => ({ id: tab, label: viewLabel(tab) }))} value={activeView} onChange={setView} />
              {config?.fidelityContract && projectId && (
                <FidelityContractPanel
                  projectId={projectId}
                  partIndex={run.source?.partIndex ?? 0}
                  runId={run.id}
                  editorName={approver?.name ?? ""}
                  scriptDigest={run.views?.scriptDigest}
                />
              )}
              {activeView === "edit" && projectId ? (
                <ScriptBeatEditor run={run} projectId={projectId} openBeatId={focusBeatId} onOpenDone={onFocusDone} />
              ) : (
                <DocumentView>{activeView === "story" ? run.views.story : run.views.screenplay}</DocumentView>
              )}
            </div>
          )}
        </section>

        {/* Checks, the decision, and what the model did */}
        <aside className="min-w-0 space-y-4">
          {durationNote}
          {hasChecks && (
            <Panel title={t("rc3_ws_checks")} icon={ShieldCheck}>
              <div className="space-y-4">
                {run.views &&
                  (run.checkErrors.length > 0 ? (
                    <section className="space-y-2">
                      <h4 className="text-xs font-semibold uppercase tracking-[0.08em] text-status-failed">{t("rc3_script_check_errors")}</h4>
                      <ul className="flex flex-wrap gap-1.5">
                        {run.checkErrors.map((code) => {
                          const refs = run.checkErrorRefs?.[code] ?? [];
                          return (
                            <li key={code} className="rounded-lg border border-status-failed/25 bg-status-failed/10 px-2 py-1 font-mono text-xs text-status-failed">
                              <span>{code}</span>
                              {refs.length > 0 && <span className="font-semibold"> · {refs.join(", ")}</span>}
                            </li>
                          );
                        })}
                      </ul>
                    </section>
                  ) : (
                    <p className="flex items-center gap-2 text-sm font-medium text-status-completed">
                      <CheckCircle className="size-4 shrink-0" aria-hidden />
                      {t("rc3_script_check_clean")}
                    </p>
                  ))}

                {run.views && (run.unnamedSpeakerRepairs?.length ?? 0) > 0 && (
                  <p className="rounded-xl border border-status-draft/25 bg-status-draft/[0.07] px-3 py-2.5 text-sm text-status-draft">
                    {interpolate(t("rc3_script_unnamed_speaker_repaired"), {
                      beats: run.unnamedSpeakerRepairs!.map((r) => r.beatId).join(", "),
                    })}
                  </p>
                )}

                {/* #1093 D8: the stopped step's issues are the reason, shown in the panel. */}
                {blocked?.step !== "story" && <IssueList title={t("rc3_script_story_issues")} issues={run.storyIssues} />}
                {blocked?.step !== "script" && <IssueList title={t("rc3_script_script_issues")} issues={run.scriptIssues} />}

                {/* Audit RC3-06 / RC3-13: compared with the story text; warn-only. */}
                <SourceChecks
                  checks={run.sourceChecks}
                  shownIds={gapIds}
                  scriptDigest={run.views?.scriptDigest}
                  script={run.script}
                  storyPack={run.storyPack}
                />

                {/* Stream B: how the story was planned for its length, or why it has no plan; only on a run of the switch. */}
                {showsStoryPlanPanel(run.narrativePlan) && (
                  <div className="space-y-2">
                    <h3 className="text-sm font-semibold text-ink">{t("rc3_story_plan_title")}</h3>
                    <StoryPlanSummary plan={run.narrativePlan} check={run.narrativeCheck} scriptDigest={run.views?.scriptDigest} />
                  </div>
                )}

                {/* #1059: advisory. */}
                <SemanticReview run={run} projectId={projectId} enabled={config?.semanticReview === true} />

                {run.views && <GlossaryGaps gaps={gaps} />}

                {/* Only a run the backend wrote `sceneText` for (gate ON, #1037). */}
                {run.views && Array.isArray(run.sceneText) && projectId && (
                  <SceneTextPanel
                    entries={run.sceneText}
                    beats={sceneTextChoices.beats}
                    items={sceneTextChoices.items}
                    disabled={!canEdit}
                    onChange={(entries) => void saveRc3SceneText(projectId, run.id, entries)}
                  />
                )}
              </div>
            </Panel>
          )}

          {run.views && (
            <Panel title={t("rc3_ws_approval")} icon={BadgeCheck}>
              <div className="space-y-3">
                {approvalBody}
              </div>
            </Panel>
          )}

          {callsDisclosure()}
        </aside>
      </div>

      {nested && approved && projectId && <DirectionSection projectId={projectId} run={run} approver={approver} />}
    </div>
  );
}
