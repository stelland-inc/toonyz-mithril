"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { BookOpenText, CheckCircle, Clapperboard, Cpu, ExternalLink, Loader2, Map as MapIcon, MapPin, PencilLine, Play, ShieldCheck, TriangleAlert, type LucideIcon } from "lucide-react";
import { NativeSelect, cn } from "@/ui";
import { Disclosure, FollowColumn, StatusDot } from "@/features/studio/Workspace";
import { entityLabels, spellId, storyLabels } from "../utils/entityLabels";
import { sceneLabel } from "../utils/shotLabels";
import { variantWord } from "./variantWord";
import { Button } from "@/features/studio/StudioButton";
import { StagingPanel } from "./StagingPanel";
import { DirectionDraftSummary, DirectionEditorNotes, DirectionReadingPanel } from "./DirectionReadingPanel";
import { approvalRefusalText, isV4Direction, shotAdvice, tensionPercent } from "../utils/directionReading";
import { checkItems, readiness, type ReviewSeverity } from "../utils/directionReview";
import { StateSheetsPanel } from "./StateSheetsPanel";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import {
  isRc3DirectionApproved,
  isRc3DirectionApprovedEarlier,
  isRc3DirectionCurrent,
  isRc3DirectionSheetsCurrent,
  markRc3DirectionApproved,
  Rc3ApprovalError,
  rc3BeatsChanged,
  rc3DirectionSheetChanges,
  rc3MissingSheets,
  rc3UnlinkedBackgrounds,
  type Rc3SheetDocsLike,
  subscribeToRc3Directions,
  subscribeToRc3Storyboards,
} from "../../services/firestore/rc3Runs";
import type { ReadState } from "../../services/firestore/liveList";
import { ReadStateBox } from "./ReadStateBox";
import { ApproveAnyway } from "./ApproveAnyway";
import type { Rc3Direction, Rc3Run, Rc3Storyboard } from "../../services/firestore/types";
import { useEditorDraft } from "../hooks/useEditorDraft";
import { useRc3DirectionEdit } from "../hooks/useRc3DirectionEdit";
import { useRc3SheetDocs } from "../hooks/useRc3SheetDocs";
import { useStage } from "../hooks/useStage";
import { DirectionEditErrors, DirectionEditLog } from "./DirectionShotEditor";
import { ApproveButton, DirectionReview, IdList, ReadinessCard, STATUS_TONES, readinessTitle, reviewFindings } from "./DirectionReviewRail";
import { NavigatorLegend, ShotNavigator } from "./ShotNavigator";
import { ShotTimePanel, StoryFlowPanel } from "./StoryFlowPanel";
import { ShotView, shotBeats } from "./ShotView";
import { PositionReviewPanel } from "./PositionReviewPanel";
import { usePositionReview } from "../hooks/usePositionReview";
import { StageBoard, stageShotAlerts } from "./StageBoard";
import { useRc3AutoStart } from "../hooks/useRc3AutoStart";
import { requestFix } from "@/lib/nav/fixTarget";
import { useFixReveal } from "@/lib/nav/useFixReveal";
import { rc3ApproveLabel, rc3HasCurrentStoryboard, rc3AutoStartErrorText } from "../utils/autoStart";
import { useRc3DirectionOrchestrator, type Rc3DirectionJobUpdate } from "../hooks/useRc3DirectionOrchestrator";
import { STEP3_NOT_READY, parseStep3Gate, step3OverrideIds, step3RefusalText, type Rc3Step3Gate } from "../utils/step3Gate";
import { Step3GateNotice, Step3GateWarning } from "./Step3GateNotice";
import { Step3DirectionMark } from "./Step3PlanningMarks";
import { rc3CallUrl } from "../utils/brief";
import { StoryboardSection } from "./StoryboardSection";
import { approvalLabels, docVersions } from "../utils/revision";
import { beatTextById, isRc3DirectionEditable, sheetChangeLabel, sheetDisplayNames } from "../utils/direction";
import { pageDateTime } from "../utils/pageDate";
import { useRc3Config } from "@/lib/rc3/useRc3Config";
import { jobFailureText, saidNotNow } from "@/lib/credits/refusal";
import { Rc3Progress } from "./Rc3Progress";

/** How many direction versions have a button of their own. */
const SHOWN_VERSIONS = 3;

function approvedAtLabel(direction: Rc3Direction): string {
  const at = direction.approval?.approvedAt;
  return at && typeof at.toDate === "function" ? pageDateTime(at.toDate()) : "";
}

/** #1104: the approved and current version numbers of a direction; each null when the log can't back it. */
function ApprovedEarlierMark({ labels }: { labels: { approved: number | null; current: number | null } }) {
  const { t } = useLanguage();
  const text =
    labels.approved !== null && labels.current !== null
      ? interpolate(t("rc3_version_list_approved_earlier"), { approved: labels.approved, current: labels.current })
      : t("rc3_version_list_approved_earlier_plain");
  return (
    <span title={text}>
      <CheckCircle role="img" aria-label={text} className="size-3.5 text-ink-subtle" />
    </span>
  );
}

function directionLabels(direction: Rc3Direction) {
  return approvalLabels(
    docVersions(direction.directionDigest, direction.edits),
    direction.approval?.directionDigest,
    direction.approval?.approvedAt,
    isRc3DirectionApproved(direction)
  );
}

type View = "shots" | "staging" | "positions" | "story" | "review";

interface ViewTab {
  id: View;
  label: string;
  icon: LucideIcon;
  count?: number;
  /** Only where the review has no column of its own. */
  narrowOnly?: boolean;
}

/** The workspace's views, as tabs: arrow keys move between them, and the tab row scrolls sideways on a narrow screen. */
function ViewTabs({ tabs, value, onChange, children, className }: { className?: string; tabs: ViewTab[]; value: View; onChange: (view: View) => void; children?: ReactNode }) {
  const { t } = useLanguage();
  const row = useRef<HTMLDivElement>(null);
  const move = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
    const buttons = [...(row.current?.querySelectorAll<HTMLButtonElement>('[role="tab"]') ?? [])].filter((b) => getComputedStyle(b).display !== "none");
    const at = buttons.indexOf(document.activeElement as HTMLButtonElement);
    if (at < 0) return;
    event.preventDefault();
    const next = buttons[(at + (event.key === "ArrowRight" ? 1 : -1) + buttons.length) % buttons.length];
    next.focus();
    next.click();
  };
  return (
    <div className={cn("flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-line", className)}>
      <div ref={row} role="tablist" aria-label={t("rc3_views")} onKeyDown={move} className="-mb-px flex min-w-0 gap-1 overflow-x-auto">
        {tabs.map((tab) => {
          const active = tab.id === value;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              id={`direction-tab-${tab.id}`}
              aria-selected={active}
              aria-controls={`direction-view-${tab.id}`}
              tabIndex={active ? 0 : -1}
              onClick={() => onChange(tab.id)}
              className={cn(
                "inline-flex h-11 shrink-0 items-center gap-2 border-b-2 px-2.5 text-sm font-medium outline-none transition-colors duration-150 focus-visible:bg-white/[0.08] focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand-strong/60 sm:px-3.5",
                active ? "border-brand-strong text-ink" : "border-transparent text-ink-muted hover:text-ink",
                tab.narrowOnly && "xl:hidden"
              )}
            >
              <tab.icon aria-hidden className={cn("hidden size-4 sm:block", active && "text-brand-strong")} />
              {tab.label}
              {tab.count != null && tab.count > 0 && <span className="text-xs tabular-nums text-ink-muted">{tab.count}</span>}
            </button>
          );
        })}
      </div>
      {children}
    </div>
  );
}

interface DirectionDetailProps {
  projectId: string;
  direction: Rc3Direction;
  run: Rc3Run;
  approver: { id: string; name: string } | null;
  /** Resolves `false` when nothing was saved (no approver or digest), so nothing is started. */
  onApprove: (direction: Rc3Direction, reason?: string) => Promise<boolean | void>;
  /** #1000: live prop and background docs; the direction is stale once a sheet it pinned changes. */
  sheetDocs: Rc3SheetDocsLike;
  /** #991 D5: false when a stepper step hosts this section alone, so it renders no child section. */
  nested?: boolean;
  /** Opens the Sheets step (B-3's plate note links there when given). */
  onGoToSheets?: () => void;
}

function DirectionDetail({ projectId, direction, run, approver, onApprove, sheetDocs, nested = true, onGoToSheets }: DirectionDetailProps) {
  const { t } = useLanguage();
  const config = useRc3Config();
  const [approving, setApproving] = useState(false);
  const [approveError, setApproveError] = useState<string | null>(null);
  // Step 4 fix B2: the codes behind a refusal, kept out of the sentence and shown only on hover (for support).
  const [approveErrorCodes, setApproveErrorCodes] = useState<string[]>([]);
  // Audit P0.3: the server asked for a reason to approve over check errors that allow it.
  const [needsReason, setNeedsReason] = useState(false);
  const [storyboards, setStoryboards] = useState<Rc3Storyboard[]>([]);
  const [confirmingReset, setConfirmingReset] = useState(false);
  // The shot open in the centre; the first one until the PD picks another.
  const [openShotId, setOpenShotId] = useState<string | null>(null);
  const [view, setView] = useState<View>("shots");
  const top = useRef<HTMLDivElement>(null);
  const { error: autoError, clearError: clearAutoError } = useRc3AutoStart({ projectId });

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
  const versionLabels = directionLabels(direction);
  const approvedKnown = versionLabels.approved !== null && versionLabels.current !== null;
  // #995 D5: a direction made on an older script digest is stale: it can be read, not used.
  const scriptCurrent = isRc3DirectionCurrent(direction, run);
  // #1000 D10: the same treatment when a sheet the direction used was redrawn or re-described.
  const changedSheets = sheetDocs.loaded
    ? rc3DirectionSheetChanges(direction, sheetDocs.props, sheetDocs.backgrounds, { pinImage: sheetDocs.pinImage })
    : [];
  const current = scriptCurrent && changedSheets.length === 0;
  const canApprove = direction.status === "ready" && direction.direction !== null && !approved && current;
  const beatTexts = useMemo(() => beatTextById(run.script), [run.script]);
  const beats = useMemo(() => shotBeats(run.script), [run.script]);
  // Audit P2.2 (UX-13): names, never raw ids; a child and an adult stay apart.
  const labels = useMemo(() => {
    const entities = ((run.storyPack as { entities?: Array<{ entity_id: string; display_name?: string }> } | null)?.entities) ?? [];
    return entityLabels(entities, (token) => variantWord(t, token));
  }, [run.storyPack, t]);
  const nameOf = useCallback((id: string) => labels[id] ?? spellId(id), [labels]);
  const allLabels = useMemo(() => storyLabels(run.storyPack, (token) => variantWord(t, token)), [run.storyPack, t]);
  // #1027 S3: shots whose own beats changed since the direction was written (a note, not stale).
  const changedBeats = new Set(rc3BeatsChanged(direction, run.script));
  const approveLabel = rc3ApproveLabel("direction", {
    hasCurrentStoryboard: rc3HasCurrentStoryboard(storyboards, direction),
  });
  const stage = useStage(direction, run, projectId, sheetDocs.backgrounds as ReadonlyArray<{ id: string; matchedLocationId?: string | null }>, allLabels);
  const draft = useEditorDraft(direction);
  const positions = usePositionReview(projectId, run.id, direction); // stage 4A
  const holding = positions.review?.holding ?? 0;
  const unsure = positions.review?.unsure.length ?? 0;

  const handleApprove = async (reason?: string) => {
    setApproving(true);
    setApproveError(null);
    setApproveErrorCodes([]);
    clearAutoError();
    try {
      if (reason) await onApprove(direction, reason);
      else await onApprove(direction);
      setNeedsReason(false);
      // Handoff §4.9: approving only saves the decision; the storyboard starts from its own step.
    } catch (error) {
      console.error("Failed to approve RC3 direction:", error);
      if (error instanceof Rc3ApprovalError) {
        // S3-007 R-M1: the server checks the sheets too; its two refusals are said in the PD's language, by name.
        if (error.code === "sheets_changed") {
          // The server's list, else what this page found itself; with neither, the sentence without names.
          const sheets = sheetDisplayNames(error.sheets.length > 0 ? error.sheets : changedSheets, allLabels);
          setApproveError(sheets
            ? interpolate(t("rc3_direction_approve_sheets_changed"), { sheets })
            : t("rc3_direction_approve_sheets_changed_unnamed"));
        } else if (error.code === "sheets_unreadable") {
          setApproveError(t("rc3_direction_approve_sheets_unreadable"));
        } else {
          // Step 4 fix B2: the refusal in the PD's words (how many problems, what to do), not the server's sentence.
          setApproveError(approvalRefusalText(t, error.code, error.errors.length));
          // Of the position questions these are IDs of our own, which tell nobody anything.
          setApproveErrorCodes(error.code?.startsWith("positions_") ? [] : error.errors);
        }
        setNeedsReason(error.code === "override_reason_required");
      } else {
        setApproveError(t("rc3_direction_approve_failed"));
      }
    } finally {
      setApproving(false);
    }
  };

  const shots = direction.direction?.shots ?? [];
  const activeShotId = shots.some((shot) => shot.shot_id === openShotId) ? openShotId : (shots[0]?.shot_id ?? null);
  const activeIndex = shots.findIndex((shot) => shot.shot_id === activeShotId);
  const touched = new Set(direction.editorPass?.outcome === "edited" ? direction.editorPass.review.map((item) => item.shot_id) : []);
  const alerts = (shotId: string) => {
    const scene = stage && !stage.stale ? stage.sceneOf(shotId) : null;
    return shotAdvice(direction, shotId).length + (scene ? stageShotAlerts(scene, shotId) : 0) + checkItems(direction).filter((item) => item.shotId === shotId).length;
  };
  const hasAlerts = shots.some((shot) => alerts(shot.shot_id) > 0);

  // A view or a shot opened from further down the page starts at the top of the workspace.
  const bringUp = () => {
    const el = top.current;
    if (el && el.getBoundingClientRect().top < 0) el.scrollIntoView({ block: "start" });
  };
  const openView = (next: View) => {
    setView(next);
    bringUp();
  };
  const openShot = (shotId: string) => {
    setOpenShotId(shotId);
    setView("shots");
    bringUp();
  };

  const sheetName = (id: string) => {
    const label = sheetChangeLabel(id, direction.assetSources);
    return allLabels[label] ?? label;
  };
  const context = {
    direction,
    editable,
    scriptCurrent,
    changedSheets: changedSheets.map(sheetName),
    beatTexts,
    nameOf: (id: string) => allLabels[id] ?? nameOf(id),
    onOpenShot: openShot,
    onOpenStaging: () => openView("staging"),
    holding,
    unsure,
    onOpenPositions: () => openView("positions"),
    onGoToSheets,
  };
  const findings = reviewFindings(t, context);
  const checks = direction.direction ? checkItems(direction) : [];
  const counts: Record<ReviewSeverity, number> = {
    blocker: checks.filter((item) => item.severity === "blocker").length + findings.filter((item) => item.severity === "blocker").length,
    override: checks.filter((item) => item.severity === "override").length,
    warning: findings.filter((item) => item.severity === "warning").length,
    suggestion: findings.filter((item) => item.severity === "suggestion").length,
  };
  const state = readiness({ direction, approved, current, warnings: counts.warning, strict: config?.workflowContract ?? true, holding: holding + unsure });

  const hasStory = Boolean(direction.directionReading) || Boolean(direction.editorPass);
  const hasStaging = Boolean(stage) || Object.keys(direction.sceneGraphs ?? {}).length > 0;
  const tabs: ViewTab[] = [
    { id: "shots", label: t("rc3_view_shots"), icon: Clapperboard, count: shots.length },
    ...(hasStaging ? [{ id: "staging" as const, label: t("rc3_view_staging"), icon: MapIcon }] : []),
    ...(positions.enabled ? [{ id: "positions" as const, label: t("rc4_positions_tab"), icon: MapPin, count: holding + unsure }] : []),
    ...(hasStory ? [{ id: "story" as const, label: t("rc3_view_story"), icon: BookOpenText }] : []),
    { id: "review", label: t("rc3_view_review"), icon: ShieldCheck, count: counts.blocker + counts.override + counts.warning, narrowOnly: true },
  ];
  useFixReveal((id) => {
    // Beside the shots from 1280 px; a view of its own on smaller screens.
    if (id === "direction-approve") setView((now) => (window.innerWidth >= 1280 ? now : "review"));
  });
  const shown: View = tabs.some((tab) => tab.id === view) ? view : "shots";
  // The review has its own column from 1280 px; below that it is a view, and the shots give way to it.
  const panel = (id: View, className?: string) => ({
    id: `direction-view-${id}`,
    role: "tabpanel",
    "aria-labelledby": `direction-tab-${id}`,
    className: cn(className, shown !== id && (id === "shots" && shown === "review" ? "hidden xl:block" : "hidden")),
  });
  const activeScene = shots[activeIndex]?.scene_id;
  const sceneReading = direction.reading?.scenes?.find((scene) => scene.scene_id === activeScene);

  return (
    <div ref={top} className="scroll-mt-[var(--ws-sticky-top,0px)] space-y-5">
      {/* E-04c (E04B-D3): started past the character approval check; only while its switch is on. */}
      <Step3DirectionMark step3Gate={direction.step3Gate} nameOf={nameOf} />
      {direction.direction && (
        // One view is no choice: the row then shows only where the review is the second one.
        <ViewTabs className={tabs.length <= 2 ? "xl:hidden" : undefined} tabs={tabs} value={shown} onChange={setView}>
          <p className="hidden pb-1 text-sm text-ink-muted sm:block xl:hidden" data-testid="direction-readiness-line">
            {t(readinessTitle(state))}
          </p>
        </ViewTabs>
      )}

      <div className={cn("grid items-start gap-6", direction.direction ? "xl:grid-cols-[minmax(0,1fr)_21rem]" : "lg:grid-cols-[minmax(0,1fr)_21rem]")}>
        <div className={cn("min-w-0", direction.direction && shown === "review" && "hidden xl:block")}>
          {/* Shots */}
          <div {...panel("shots")}>
            {direction.direction && sceneReading && (
              <div className="mb-5 flex flex-wrap items-start gap-x-4 gap-y-2 rounded-xl border border-line bg-white/[0.02] px-4 py-3" data-testid="scene-strip">
                <span className="text-sm font-semibold text-ink">{sceneLabel(t, sceneReading.scene_id)}</span>
                <span className="inline-flex items-center gap-2 text-xs text-ink-muted">
                  <span aria-hidden className="h-1.5 w-14 overflow-hidden rounded-full bg-white/[0.1]">
                    <span className="block h-full rounded-full bg-brand-strong" style={{ width: `${tensionPercent(sceneReading.tension)}%` }} />
                  </span>
                  {interpolate(t("rc3_reading_tension_one"), { value: String(sceneReading.tension ?? "–") })}
                </span>
                <p className="w-full text-sm leading-relaxed text-ink-muted">{sceneReading.turn}</p>
              </div>
            )}
            {/*
              The shot list and the open shot have a grid of their own. The list is sticky, and a sticky grid item is held
              by its grid container, not by its row: in one grid with the review column, which wraps below them under `xl`,
              the list slid down over the review results and the approval button.
            */}
            <div className={cn("grid min-w-0 items-start gap-5", direction.direction && "lg:grid-cols-[16rem_minmax(0,1fr)]")} data-testid="direction-shots-area">
              {direction.direction && (
                <FollowColumn>
                  <ShotNavigator direction={direction} activeShotId={activeShotId} onOpen={setOpenShotId} alerts={alerts} touched={touched} />
                </FollowColumn>
              )}
              {/* Whichever column is shorter follows the reading, so no side of the page goes empty. */}
              <FollowColumn className="space-y-4">
                {direction.direction ? (
                  <>
                    <NavigatorLegend direction={direction} touched={touched} hasAlerts={hasAlerts} />
                    {!editable && !approved && direction.status === "ready" && isV4Direction(direction) && (
                      // Step 4 fix B3: a v4 direction cannot be edited (the server refuses it), so there is no Edit; say why.
                      <p className="px-1 text-sm leading-relaxed text-ink-muted" data-testid="direction-edit-locked-v4">
                        {t("rc3_direction_edit_locked_v4")}
                      </p>
                    )}
                    {editable && editApi.conflict && (
                      <div role="alert" className="rounded-xl border border-status-draft/30 bg-status-draft/10 px-4 py-3 text-sm text-status-draft">
                        {t("rc3_direction_edit_conflict")}
                      </div>
                    )}
                    <ul>
                      {shots.map((shot, index) => (
                        <ShotView
                          key={shot.shot_id}
                          shot={shot}
                          direction={direction}
                          beats={beats}
                          edit={editable ? editApi : null}
                          hidden={shot.shot_id !== activeShotId}
                          nameOf={nameOf}
                          beatsChanged={changedBeats.has(shot.shot_id)}
                          stage={stage}
                          draft={draft}
                          position={{ index, total: shots.length, previous: shots[index - 1]?.shot_id ?? null, next: shots[index + 1]?.shot_id ?? null }}
                          onOpen={setOpenShotId}
                          onOpenStaging={() => openView("staging")}
                        />
                      ))}
                    </ul>
                  </>
                ) : (
                  <div className="flex min-h-[16rem] items-center justify-center rounded-2xl border border-dashed border-line-strong bg-white/[0.015]">
                    {direction.status === "running" ? (
                      <div role="status" className="flex flex-col items-center gap-3 text-center">
                        <Loader2 aria-hidden className="size-8 animate-spin text-brand-strong motion-reduce:animate-none" />
                        <Rc3Progress progress={direction.progress} busy testId="direction-progress" />
                        <p className="text-xs text-ink-subtle">{t("rc3_wait_can_leave")}</p>
                      </div>
                    ) : (
                      <Clapperboard aria-hidden className="size-8 text-ink-subtle" />
                    )}
                  </div>
                )}
              </FollowColumn>
            </div>
          </div>

          {/* Staging: the map, shot by shot, and the scene's own record below it. */}
          {direction.direction && hasStaging && (
            <div {...panel("staging", "space-y-6")}>
              {stage ? (
                <StageBoard stage={stage} openShotId={activeShotId} onOpenShot={setOpenShotId}>
                  {(sceneId) => <StagingPanel direction={direction} projectId={projectId} run={run} sceneId={sceneId} labelOf={(id) => allLabels[id]} />}
                </StageBoard>
              ) : (
                <StagingPanel direction={direction} projectId={projectId} run={run} labelOf={(id) => allLabels[id]} />
              )}
              <StateSheetsPanel projectId={projectId} runId={run.id} direction={direction} />
            </div>
          )}

          {/* Stage 4A: where the words and the blocking differ about who is where, for the producer to settle. */}
          {direction.direction && positions.enabled && (
            <div {...panel("positions")}>
              <PositionReviewPanel ids={{ projectId, runId: run.id, directionId: direction.id }} read={positions} nameOf={context.nameOf} onOpenShot={openShot} />
            </div>
          )}

          {/* Story: the reading, and what the second pass changed. */}
          {direction.direction && hasStory && (
            <div {...panel("story", "space-y-6")}>
              {direction.directionReading ? <DirectionReadingPanel direction={direction} beatTexts={beatTexts} onOpenShot={openShot} /> : null}
              <DirectionEditorNotes direction={direction} onOpenShot={openShot} />
              <DirectionDraftSummary direction={direction} draft={draft} onOpenShot={openShot} />
            </div>
          )}
        </div>

        {/* Approval first, then what to look at, then the record. */}
        <FollowColumn from="xl" data-fix-id="direction-approve" role="complementary" className={cn("space-y-5", direction.direction && shown !== "review" && "hidden xl:block")} aria-label={t("rc3_ws_checks")}>
          {direction.direction && (
            <ReadinessCard state={state} counts={counts}>
              {versionLabels.current !== null && (
                <p className="font-mono text-xs text-ink-muted" data-testid="direction-version">
                  {interpolate(t("rc3_version_tag"), { n: versionLabels.current })}
                </p>
              )}
              {approvedEarlier && approvedKnown && direction.approval && (
                <div className="space-y-1 text-sm font-medium text-status-draft" data-testid="direction-approved-earlier">
                  <p>
                    {interpolate(t("rc3_version_approved_earlier"), {
                      approved: versionLabels.approved as number,
                      name: direction.approval.approvedBy.name,
                      time: approvedAtLabel(direction),
                      current: versionLabels.current as number,
                    })}
                  </p>
                  <p>{t("rc3_direction_approve_to_use")}</p>
                </div>
              )}
              {approvedEarlier && !approvedKnown && (
                <>
                  <p className="text-sm font-medium text-status-draft">{t("rc3_direction_edit_approve_again")}</p>
                  {direction.approval && (
                    <p className="text-sm text-ink-muted">
                      {interpolate(t("rc3_direction_approved_by"), {
                        name: direction.approval.approvedBy.name,
                        time: approvedAtLabel(direction),
                      })}
                    </p>
                  )}
                </>
              )}
              {approved && direction.approval ? (
                <p className={cn("flex items-start gap-2 text-sm font-medium", current ? "text-status-completed" : "text-ink-muted")}>
                  <CheckCircle className="mt-0.5 size-4 shrink-0" aria-hidden />
                  <span>
                    {versionLabels.approved !== null
                      ? interpolate(t("rc3_version_approved_by"), {
                          n: versionLabels.approved,
                          name: direction.approval.approvedBy.name,
                          time: approvedAtLabel(direction),
                        })
                      : interpolate(t("rc3_direction_approved_by"), {
                          name: direction.approval.approvedBy.name,
                          time: approvedAtLabel(direction),
                        })}
                  </span>
                </p>
              ) : (
                canApprove && <ApproveButton label={t(approveLabel.key)} busy={approving} onClick={() => handleApprove()} />
              )}
              {approveError && (
                <p
                  role="alert"
                  className="text-sm leading-relaxed text-status-failed"
                  title={approveErrorCodes.length > 0 ? approveErrorCodes.join(", ") : undefined}
                  data-testid="direction-approve-error"
                >
                  {approveError}
                </p>
              )}
              {needsReason && !approved && (
                <ApproveAnyway testId="direction-approve-anyway" busy={approving} onApprove={(reason) => handleApprove(reason)} />
              )}
              {autoError && (
                <span role="alert" className="block text-sm text-status-failed">
                  {rc3AutoStartErrorText(autoError, t, { stage: t("rc3_storyboard_step_title"), step: t("rc3_step_pick_storyboard") })}
                </span>
              )}
              {direction.autoStart?.approvedBy && (
                <p className="text-xs text-ink-muted">
                  {interpolate(t("rc3_auto_started_by"), { name: direction.autoStart.approvedBy.name })}
                </p>
              )}
            </ReadinessCard>
          )}

          <DirectionReview {...context} projectId={projectId} run={run} findings={findings} />
          <StoryFlowPanel direction={direction} onOpenShot={openShot} />
          <ShotTimePanel direction={direction} />

          {direction.direction && ((editable && direction.edited) || (direction.edits?.length ?? 0) > 0) && (
            <Disclosure title={t("rc3_direction_edits_title")} icon={PencilLine} defaultOpen className="rounded-2xl" bodyClassName="space-y-3 p-4 sm:p-5">
              {editable && direction.edited && (
                <div className="flex flex-wrap items-center gap-2">
                  {confirmingReset ? (
                    <>
                      <span className="text-sm text-ink-muted">{t("rc3_direction_edit_reset_all_confirm")}</span>
                      <Button
                        size="sm"
                        onClick={async () => {
                          const result = await editApi.reset();
                          if (result.success) setConfirmingReset(false);
                        }}
                        disabled={editApi.pending}
                      >
                        {t("rc3_direction_edit_reset_all_yes")}
                      </Button>
                      <Button variant="outline" size="sm" onClick={() => setConfirmingReset(false)}>
                        {t("rc3_direction_edit_cancel")}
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
                      {t("rc3_direction_edit_reset_all")}
                    </Button>
                  )}
                  <DirectionEditErrors edit={editApi} shotId={null} />
                </div>
              )}
              {(direction.edits?.length ?? 0) > 0 && <DirectionEditLog edits={direction.edits ?? []} />}
            </Disclosure>
          )}

          {(direction.calls.length > 0 || direction.model) && (
            <Disclosure title={t("rc3_script_calls")} icon={Cpu} className="rounded-2xl">
              {direction.model && (
                <p className="border-b border-line px-5 py-3 text-xs text-ink-muted">
                  {t("rc3_script_model")}: <span className="font-mono text-ink-muted">{direction.model.provider} / {direction.model.model}</span>
                </p>
              )}
              <ul className="divide-y divide-line text-sm text-ink-muted">
                {direction.calls.map((call) => {
                  const url = rc3CallUrl(call.s3Key);
                  return (
                    <li key={call.s3Key} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-3">
                      <span className="text-ink">{t("rc3_direction_call")}</span>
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
        </FollowColumn>
      </div>

      {nested && approved && current && <StoryboardSection projectId={projectId} run={run} direction={direction} approver={approver} />}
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
  /** Draws the top row itself, around the direction versions and their actions; without it they have a row of their own. */
  header?: (versions: ReactNode, actions: ReactNode) => ReactNode;
}

/**
 * RC3 Direction (#981): runs 03 on an approved script, lists the directions of the run and
 * shows the selected one's shots with the sheets the server linked. The PD approves a `ready`
 * direction here; the approval is written by this page, never by the backend.
 */
export function DirectionSection({ projectId, run, approver, nested = true, onGoToSheets, header }: DirectionSectionProps) {
  const { t } = useLanguage();
  const [directions, setDirections] = useState<Rc3Direction[]>([]);
  // Whether `directions` is the answer: before it, an empty list is not "none", and planning again could pay twice.
  const [readState, setReadState] = useState<ReadState>("loading");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [jobError, setJobError] = useState<string | null>(null);
  // E-04b (S3-110): the character approval check stopped the start (a notice with a start-anyway box), or let it go
  // with extras not approved yet (a warning). Only ever set from the backend's answer, so never with its switch off.
  const [step3Stop, setStep3Stop] = useState<Rc3Step3Gate | null>(null);
  const [step3Warn, setStep3Warn] = useState<Rc3Step3Gate | null>(null);

  useEffect(() => {
    setStep3Stop(null);
    setStep3Warn(null);
  }, [projectId, run.id]);

  useEffect(() => {
    setDirections([]);
    setReadState("loading");
    setSelectedId(null);
    return subscribeToRc3Directions(
      projectId,
      run.id,
      (read, answered) => {
        setDirections(read);
        if (answered !== false) setReadState("ready");
      },
      () => setReadState("error")
    );
  }, [projectId, run.id]);

  const handleJobUpdate = useCallback((update: Rc3DirectionJobUpdate) => {
    if (update.status === "failed" || update.status === "cancelled") {
      setJobError(jobFailureText(update.error ?? update.status));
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
  const sheetsNeeded = useMemo(() => {
    if (readState !== "ready" || !sheetDocs.loaded || directions.some((direction) => isRc3DirectionCurrent(direction, run))) return null;
    // IA: an item the script names as an actor is not a missing character.
    const itemIds = Object.values(run.sourceItemRefs ?? {}).flat();
    const missing = rc3MissingSheets(run.script, sheetDocs.props, sheetDocs.backgrounds, itemIds);
    if (missing.characters.length === 0 && missing.locations.length === 0) return null;
    const unlinked = rc3UnlinkedBackgrounds(sheetDocs.backgrounds).map((bg) => bg.name || bg.id);
    return { ...missing, unlinked };
  }, [readState, sheetDocs, directions, run]);

  // The story's own name for a missing character or place; an id it does not know stays as it is.
  const names = useMemo(() => storyLabels(run.storyPack, (token) => variantWord(t, token)), [run.storyPack, t]);
  const storyName = (id: string) => names[id] ?? id;
  // E-04b: the approval check's notice never shows a raw script ID; one the story does not name is spelled out.
  const plainName = (id: string) => names[id] ?? spellId(id);

  const selected = directions.find((direction) => direction.id === selectedId) ?? directions[0] ?? null;
  const running = selected?.status === "running";
  const canRun = readState === "ready" && !submitting && !directions.some((direction) => direction.status === "running");

  const handleRun = async (reason?: string) => {
    const stopped = step3Stop;
    setSubmitting(true);
    setSubmitError(null);
    setJobError(null);
    setStep3Warn(null);
    const response = reason && stopped ? await submitJob({ reason, ids: step3OverrideIds(stopped) }) : await submitJob();
    setSubmitting(false);
    if (!response.success) {
      const gate = response.code === STEP3_NOT_READY ? parseStep3Gate(response.step3) : null;
      if (gate) {
        setStep3Stop(gate);
        return;
      }
      // A start with a reason that was refused keeps the list on screen, with the reason why.
      if (!(reason && stopped)) setStep3Stop(null);
      setSubmitError(saidNotNow(response.error) ? null : step3RefusalText(response.code, t) ?? response.error ?? "");
      return;
    }
    setStep3Stop(null);
    const warned = parseStep3Gate(response.step3);
    setStep3Warn(warned && warned.optional.length > 0 ? warned : null);
    if (response.jobId) setSelectedId(response.jobId);
  };

  const handleApprove = async (direction: Rc3Direction, reason?: string) => {
    if (!approver || !direction.directionDigest) return false;
    const shown = direction.stagingRecord?.digest;
    if (shown) await markRc3DirectionApproved(projectId, run.id, direction.id, direction.directionDigest, approver, reason, shown);
    else if (reason) await markRc3DirectionApproved(projectId, run.id, direction.id, direction.directionDigest, approver, reason);
    else await markRc3DirectionApproved(projectId, run.id, direction.id, direction.directionDigest, approver);
    return true;
  };

  const versions = (
    <div className="flex min-w-0 flex-wrap items-center gap-3">
      <h4 className="hidden text-sm font-medium text-ink-muted sm:block">{t("rc3_direction_title")}</h4>
      {directions.length > 0 && (
        <div role="group" aria-label={t("rc3_direction_list")} className="flex flex-wrap gap-1.5">
          {directions.map((direction, index) => {
            const active = direction.id === selected?.id;
            // The newest three and the open one have a button; the rest are in the list beside them.
            if (directions.length > SHOWN_VERSIONS + 1 && index >= SHOWN_VERSIONS && !active) return null;
            const tone = STATUS_TONES[direction.status];
            return (
              <button
                key={direction.id}
                type="button"
                aria-pressed={active}
                onClick={() => setSelectedId(direction.id)}
                className={cn(
                  "inline-flex h-8 items-center gap-1.5 rounded-lg border px-3 text-[13px] font-semibold tabular-nums outline-none transition-colors focus-visible:ring-2 focus-visible:ring-brand-strong/60",
                  active ? "border-brand-strong/60 bg-brand/25 text-ink" : "border-line-strong bg-white/[0.03] text-ink-muted hover:text-ink"
                )}
              >
                <StatusDot tone={tone} />
                #{directions.length - index}
                {isRc3DirectionApproved(direction) ? (
                  <span title={t("rc3_frame_history_approved")}>
                    <CheckCircle
                      role="img"
                      aria-label={t("rc3_frame_history_approved")}
                      className="size-3.5 text-status-completed"
                    />
                  </span>
                ) : isRc3DirectionApprovedEarlier(direction) ? (
                  <ApprovedEarlierMark labels={directionLabels(direction)} />
                ) : null}
                {!isRc3DirectionCurrent(direction, run) && (
                  <span className="ml-0.5 text-status-draft" title={t("rc3_script_edit_direction_stale")}>
                    <TriangleAlert role="img" aria-label={t("rc3_version_old_script")} className="size-3.5" />
                  </span>
                )}
                {isRc3DirectionCurrent(direction, run) && !isRc3DirectionSheetsCurrent(direction, sheetDocs) && (
                  <span className="ml-0.5 text-status-draft" title={t("rc3_direction_sheets_changed_short")}>
                    <TriangleAlert role="img" aria-label={t("rc3_direction_sheets_changed_short")} className="size-3.5" />
                  </span>
                )}
              </button>
            );
          })}
          {directions.length > SHOWN_VERSIONS + 1 && (
            <NativeSelect
              size="sm"
              aria-label={t("rc3_version_earlier")}
              value=""
              onChange={(event) => event.target.value && setSelectedId(event.target.value)}
            >
              <option value="">{t("rc3_version_earlier")}</option>
              {directions.slice(SHOWN_VERSIONS).map((direction, index) => (
                <option key={direction.id} value={direction.id}>
                  #{directions.length - SHOWN_VERSIONS - index}
                </option>
              ))}
            </NativeSelect>
          )}
        </div>
      )}
    </div>
  );
  const actions = (
    <>
      {submitError && <span className="text-sm text-status-failed">{submitError}</span>}
      {jobError && (
        <span className="text-sm text-status-failed">
          {t("rc3_script_job_failed")}: {jobError}
        </span>
      )}
      {running && selected && (
        <Button variant="outline" onClick={() => cancelJob(selected.jobId)}>
          {t("rc3_direction_cancel")}
        </Button>
      )}
      <Button variant={directions.length === 0 ? "default" : "outline"} className="gap-2" data-fix-id="direction-run" onClick={() => handleRun()} disabled={!canRun}>
        {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
        {submitting ? t("rc3_direction_running") : t("rc3_direction_run")}
      </Button>
    </>
  );

  return (
    <section className="space-y-5">
      {header ? (
        header(versions, actions)
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-line bg-surface-raised/30 px-4 py-2.5 sm:px-5">
          {versions}
          <div className="flex flex-wrap items-center gap-3">{actions}</div>
        </div>
      )}

      {step3Stop && (
        <Step3GateNotice gate={step3Stop} nameOf={plainName} busy={!canRun} onStartAnyway={(reason) => handleRun(reason)} />
      )}
      {step3Warn && <Step3GateWarning gate={step3Warn} nameOf={plainName} />}

      {sheetsNeeded && (
        <section className="space-y-2 rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-3">
          <h5 className="text-sm font-semibold text-status-draft">{t("rc3_direction_sheets_needed")}</h5>
          <IdList title={t("rc3_direction_missing_characters")} ids={sheetsNeeded.characters} nameOf={storyName} />
          <IdList title={t("rc3_direction_missing_locations")} ids={sheetsNeeded.locations} nameOf={storyName} />
          <IdList title={t("rc3_direction_link_backgrounds")} ids={sheetsNeeded.unlinked} />
          {/* Handoff §4.4: each missing sheet opens its own card in Characters & Places. */}
          {[...sheetsNeeded.characters, ...sheetsNeeded.locations].length > 0 && (
            <ul className="flex flex-wrap gap-2" data-testid="direction-sheets-fix">
              {[...sheetsNeeded.characters, ...sheetsNeeded.locations].map((id) => (
                <li key={id}>
                  <button
                    type="button"
                    onClick={() => requestFix({ stage: 41, id: `sheet:${id}` })}
                    className="inline-flex items-center gap-1.5 rounded-full border border-status-draft/40 bg-status-draft/10 px-3 py-1 text-xs font-medium text-ink transition-colors hover:border-status-draft hover:bg-status-draft/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/60"
                  >
                    {interpolate(t("fix_open_named"), { name: storyName(id) })}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {onGoToSheets && (
            <Button variant="outline" className="h-auto px-3 py-1 text-sm" onClick={onGoToSheets}>
              {t("rc3_direction_go_to_sheets")}
            </Button>
          )}
        </section>
      )}

      {(directions.length === 0 || readState === "error") && <ReadStateBox state={readState} loadingKey="rc3_direction_loading" />}
      {directions.length === 0 ? (
        readState === "ready" && (
          <div className="flex min-h-[14rem] flex-col items-center justify-center gap-3 rounded-3xl border border-dashed border-line-strong bg-white/[0.015] px-6 py-10 text-center">
            <span aria-hidden className="flex size-12 items-center justify-center rounded-2xl bg-brand/15 text-brand-strong [&_svg]:size-5">
              <Clapperboard />
            </span>
            <p className="max-w-sm text-sm text-ink-muted">{t("rc3_direction_none")}</p>
          </div>
        )
      ) : (
        selected && (
          <DirectionDetail
            key={selected.id}
            projectId={projectId}
            direction={selected}
            run={run}
            approver={approver}
            onApprove={handleApprove}
            sheetDocs={sheetDocs}
            nested={nested}
            onGoToSheets={onGoToSheets}
          />
        )
      )}
    </section>
  );
}
