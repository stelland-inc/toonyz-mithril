import type { TranslationKey } from "@/lib/i18n";
import type { Rc3SceneTexts } from "@/lib/rc3/sceneText";
import {
  isRc3ClipPromptCurrent,
  isRc3DirectionApproved,
  isRc3FrameApproved,
  isRc3ScriptApproved,
  isRc3StoryboardCurrent,
  isRc3VideoPlanCurrent,
  rc3MissingSheets,
  type Rc3SheetBackgroundLike,
  type Rc3SheetPropLike,
} from "../services/firestore/rc3Runs";
import type {
  Rc3AssetSource,
  Rc3Clip,
  Rc3Cut,
  Rc3Direction,
  Rc3FinishedVideo,
  Rc3Frame,
  Rc3Run,
  Rc3Storyboard,
  Rc3VideoPlan,
} from "../services/firestore/types";
import { isRc3CutDeliverable } from "../Rc3Script/utils/finalCut";
import { runSourceMatch, withoutOutdated, type SourceState } from "../Rc3Script/utils/sourceVersion";
import type { FixTarget } from "@/lib/nav/fixTarget";
import { STORY_SETUP_BLOCK_KEYS, type StorySetupBlock } from "./gate";

/**
 * The real state of each RC3 step, for the step bar, the step on screen, Next and Finish.
 *
 * Two layers, both pure:
 * - `rc3*Facts` read the saved records (runs, directions, storyboards, frames, plans, clips, cuts, final approvals)
 *   with the same rules the steps themselves use, and boil them down to a few counts and flags.
 * - `rc3StepOverview` turns those facts into one status per step and one prerequisite per step.
 *
 * A fact that is still loading is `null`; the step then shows no state rather than a wrong one. Nothing here ever
 * marks a step done because it was visited or because it comes before the step on screen.
 */

export type Rc3StepKey = "comic" | "setup" | "script" | "sheets" | "direction" | "storyboard" | "video" | "finalCut";

export const RC3_STEP_ORDER: readonly Rc3StepKey[] = ["comic", "setup", "script", "sheets", "direction", "storyboard", "video", "finalCut"];

/** The RC3 stage ids (config/projectTypes.ts, RC3_STAGES). */
export const RC3_STEP_STAGE_IDS: Record<Rc3StepKey, number> = {
  comic: 46,
  setup: 1,
  script: 40,
  sheets: 41,
  direction: 42,
  storyboard: 43,
  video: 44,
  finalCut: 45,
};

export function rc3StepKeyOf(stageId: number): Rc3StepKey | null {
  return RC3_STEP_ORDER.find((key) => RC3_STEP_STAGE_IDS[key] === stageId) ?? null;
}

/**
 * `ready` is for Characters & Places only: it has no rule that makes it complete, so it is never shown as complete.
 */
export type Rc3StepState = "not_started" | "in_progress" | "needs_attention" | "complete" | "out_of_date" | "ready";

export const RC3_STEP_STATE_KEYS: Record<Rc3StepState, TranslationKey> = {
  not_started: "rc3_step_state_not_started",
  in_progress: "rc3_step_state_in_progress",
  needs_attention: "rc3_step_state_needs_attention",
  complete: "rc3_step_state_complete",
  out_of_date: "rc3_step_state_out_of_date",
  ready: "rc3_step_state_ready",
};

export interface Rc3StepStatus {
  state: Rc3StepState;
  /** A short plain reason; `params` fill its `{placeholders}`. */
  reason: TranslationKey;
  params?: Record<string, string | number>;
  /** How far along the step is, when it can be counted (for example 3 of 12 frames approved). */
  count?: { done: number; total: number };
}

/** What a step needs from the steps before it. `unknown` while the data is loading. */
export type Rc3Prerequisite = { kind: "met" } | { kind: "missing"; reason: TranslationKey } | { kind: "unknown" };

// ── Facts ────────────────────────────────────────────────────────────────────────────────────────────────

export interface Rc3ScriptFacts {
  /** An approved script the later steps can use (approved, not written from an earlier story). */
  usableApproved: boolean;
  /** Approved scripts exist, but only ones written from an earlier story. */
  approvedOutdated: boolean;
  running: boolean;
  /** A finished script that is not approved (or was edited since its approval). */
  waitingApproval: boolean;
  /** The newest script did not finish. */
  failed: boolean;
}

export interface Rc3SheetsFacts {
  /** Characters and places the selected script names that have no sheet yet. */
  missing: number;
}

export interface Rc3DirectionFacts {
  /** The selected script has an approved direction that is current for it (and for the sheets it read). */
  approvedCurrent: boolean;
  /** Why the approved directions are left out, when they all are: the script or the sheets changed since. */
  outdated: "script" | "sheets" | null;
  running: boolean;
  waitingApproval: boolean;
  failed: boolean;
}

export interface Rc3StoryboardFacts {
  /** A storyboard with every frame approved and current. */
  approvedCurrent: boolean;
  /** Stage 6: clips can be made from the pictures that are ready, while others are still open. */
  someReady?: boolean;
  /** Storyboards exist, but none fits the direction as it is now. */
  outdated: boolean;
  any: boolean;
  running: boolean;
  failed: boolean;
  framesApproved: number;
  framesTotal: number;
  framesFailed: number;
  /** Frames approved earlier whose picture or text has changed since. */
  framesChanged: number;
}

export interface Rc3VideoFacts {
  plan: boolean;
  planOutdated: boolean;
  planRunning: boolean;
  planFailed: boolean;
  clipsTotal: number;
  /** Finished, and still made from the frame and wording the shot has now. */
  clipsDone: number;
  /** Finished clips of any age: what a cut can use. */
  clipsMade: number;
  clipsFailed: number;
  /** Finished clips whose frame or wording changed since. */
  clipsChanged: number;
}

export interface Rc3FinalCutFacts {
  parts: number;
  partsApproved: number;
  partsOutOfDate: number;
  /** An export of the plan in use passed its check (or was accepted) and can be approved as final. */
  deliverableExport: boolean;
  exportRunning: boolean;
  /** The newest export failed, or did not pass its check. */
  exportProblem: boolean;
}

export interface Rc3StepFacts {
  setupBlock: StorySetupBlock | null;
  script: Rc3ScriptFacts | null;
  sheets: Rc3SheetsFacts | null;
  direction: Rc3DirectionFacts | null;
  storyboard: Rc3StoryboardFacts | null;
  video: Rc3VideoFacts | null;
  finalCut: Rc3FinalCutFacts | null;
  /** #1186: set only for a project whose last three steps come from one uploaded video; null while it has none. */
  finishedVideo?: Rc3FinishedVideo | null;
  /** #1209: set only for a comic project; null while its episodes load. */
  comic?: { used: boolean; stale: boolean } | null;
}

const isFailed = (status: string | undefined) => status === "failed" || status === "blocked";

/** Script facts from every run of the project; null while the runs load. */
export function rc3ScriptFacts(runs: Rc3Run[] | null, story: SourceState | null): Rc3ScriptFacts | null {
  if (runs === null) return null;
  const usable = withoutOutdated(runs, story);
  return {
    usableApproved: usable.some(isRc3ScriptApproved),
    approvedOutdated: runs.some((run) => isRc3ScriptApproved(run) && runSourceMatch(run, story) === "outdated"),
    running: runs.some((run) => run.status === "running"),
    waitingApproval: usable.some((run) => run.status === "ready" && !isRc3ScriptApproved(run)),
    // Runs arrive newest first.
    failed: isFailed(runs[0]?.status),
  };
}

/** Sheet facts for the selected script; null while the sheets load or with no script. */
export function rc3SheetsFacts(
  run: Rc3Run | null,
  sheetDocs: { loaded: boolean; props: Rc3SheetPropLike[]; backgrounds: Rc3SheetBackgroundLike[] } | null
): Rc3SheetsFacts | null {
  if (!run || !sheetDocs?.loaded) return null;
  // IA: an item the script names as an actor is not a missing character (as the Direction step counts them).
  const itemIds = Object.values(run.sourceItemRefs ?? {}).flat();
  const missing = rc3MissingSheets(run.script, sheetDocs.props, sheetDocs.backgrounds, itemIds);
  return { missing: missing.characters.length + missing.locations.length };
}

/**
 * Direction facts for the selected script. `picked` is the direction the pickers use (approved, current for the script
 * and the sheets), `unavailable` the approved ones they leave out. Null while the directions or sheets load.
 */
export function rc3DirectionFacts(input: {
  loaded: boolean;
  directions: Rc3Direction[];
  picked: Rc3Direction | null;
  unavailable: { scriptChanged: boolean; changedSheets: string[] }[];
}): Rc3DirectionFacts | null {
  if (!input.loaded) return null;
  const { directions, picked, unavailable } = input;
  return {
    approvedCurrent: picked !== null,
    outdated: unavailable.length === 0 ? null : unavailable.some((u) => u.scriptChanged) ? "script" : "sheets",
    running: directions.some((d) => d.status === "running"),
    waitingApproval: directions.some((d) => (d.status === "ready" || d.status === "review") && !isRc3DirectionApproved(d)),
    failed: isFailed(directions[0]?.status),
  };
}

/**
 * Storyboard facts for the direction in use. `picked` is the storyboard the pickers use (every frame approved, current
 * for the direction). Without one, the newest storyboard that still fits the direction is counted. Null while the
 * storyboards or their frames load.
 */
export function rc3StoryboardFacts(input: {
  loaded: boolean;
  direction: Rc3Direction;
  storyboards: Rc3Storyboard[];
  framesById: Record<string, Rc3Frame[]>;
  picked: Rc3Storyboard | null;
  /** Stage 6: false when `picked` still has open pictures. */
  pickedApproved?: boolean;
  assetSources?: Record<string, Rc3AssetSource>;
  sceneTexts?: Record<string, Rc3SceneTexts>;
}): Rc3StoryboardFacts | null {
  const { loaded, direction, storyboards, framesById, picked, pickedApproved = true, assetSources, sceneTexts } = input;
  if (!loaded) return null;
  const current = storyboards.filter((s) => isRc3StoryboardCurrent(s, direction));
  const counted = picked ?? current[0] ?? null;
  if (counted && framesById[counted.id] === undefined) return null;
  const frames = counted ? framesById[counted.id] : [];
  const shotIds = (counted?.storyboard?.frames ?? []).map((f) => f.shot_id);
  let framesApproved = 0;
  let framesFailed = 0;
  let framesChanged = 0;
  if (counted) {
    for (const shotId of shotIds) {
      const frame = frames.find((f) => f.shotId === shotId);
      if (!frame) continue;
      if (isRc3FrameApproved(frame, counted, assetSources, sceneTexts)) framesApproved += 1;
      else if (frame.status === "failed") framesFailed += 1;
      else if (frame.approval) framesChanged += 1;
    }
  }
  return {
    approvedCurrent: picked !== null && pickedApproved,
    ...(picked !== null && !pickedApproved ? { someReady: true } : {}),
    outdated: storyboards.length > 0 && current.length === 0,
    any: storyboards.length > 0,
    running: counted?.status === "running",
    failed: isFailed(counted?.status),
    framesApproved,
    framesTotal: shotIds.length,
    framesFailed,
    framesChanged,
  };
}

/**
 * Video facts for the approved storyboard: the plan in use (the one picked on the Video step, else the newest) and its
 * clips, counted as the Video step counts them. Null while the plans or clips load.
 */
export function rc3VideoFacts(input: {
  storyboard: Rc3Storyboard;
  frames: Rc3Frame[];
  plan: Rc3VideoPlan | null;
  /** null while the plans load. */
  plansLoaded: boolean;
  /** null while the clips of `plan` load. */
  clips: Rc3Clip[] | null;
  assetSources?: Record<string, Rc3AssetSource>;
  sceneTexts?: Record<string, Rc3SceneTexts>;
}): Rc3VideoFacts | null {
  const { storyboard, frames, plan, plansLoaded, clips, assetSources, sceneTexts } = input;
  if (!plansLoaded) return null;
  const empty: Rc3VideoFacts = {
    plan: false,
    planOutdated: false,
    planRunning: false,
    planFailed: false,
    clipsTotal: 0,
    clipsDone: 0,
    clipsMade: 0,
    clipsFailed: 0,
    clipsChanged: 0,
  };
  if (!plan) return empty;
  if (clips === null) return null;
  const shotIds = (plan.plan?.jobs ?? []).map((job) => job.shot_ids[0]);
  const clipByShot = new Map(clips.map((clip) => [clip.shotId, clip]));
  const facts: Rc3VideoFacts = {
    ...empty,
    plan: true,
    planOutdated: !isRc3VideoPlanCurrent(plan, storyboard),
    planRunning: plan.status === "running",
    planFailed: isFailed(plan.status),
    clipsTotal: shotIds.length,
  };
  for (const shotId of shotIds) {
    const clip = clipByShot.get(shotId);
    if (!clip) continue;
    if (clip.status === "failed") {
      facts.clipsFailed += 1;
      continue;
    }
    if (clip.status !== "done" || !clip.videoUrl) continue;
    facts.clipsMade += 1;
    const frame = frames.find((f) => f.shotId === shotId);
    const current = Boolean(
      frame &&
        isRc3FrameApproved(frame, storyboard, assetSources, sceneTexts) &&
        clip.frameImageKey === frame.imageKey &&
        isRc3ClipPromptCurrent(clip, plan)
    );
    if (current) facts.clipsDone += 1;
    else facts.clipsChanged += 1;
  }
  return facts;
}

/**
 * Final cut facts: the final approval of every story part, and the exports of the plan in use. `parts` holds each
 * part's approval state, with `checked: false` while an approval's record is still being compared with what it was
 * made from. Null while anything loads.
 */
export function rc3FinalCutFacts(input: {
  parts: { state: "approved" | "out_of_date" | "not_approved"; checked: boolean }[] | null;
  /** Exports of the plan in use, newest first; null while they load. Empty with no plan. */
  cuts: Rc3Cut[] | null;
}): Rc3FinalCutFacts | null {
  const { parts, cuts } = input;
  if (parts === null || cuts === null) return null;
  if (parts.some((p) => p.state === "approved" && !p.checked)) return null;
  const newest = cuts[0];
  return {
    parts: parts.length,
    partsApproved: parts.filter((p) => p.state === "approved").length,
    partsOutOfDate: parts.filter((p) => p.state === "out_of_date").length,
    deliverableExport: cuts.some((cut) => cut.status === "completed" && Boolean(cut.videoKey) && isRc3CutDeliverable(cut)),
    exportRunning: cuts.some((cut) => cut.status === "pending" || cut.status === "running"),
    exportProblem: Boolean(
      newest && (newest.status === "failed" || (newest.status === "completed" && !isRc3CutDeliverable(newest)))
    ),
  };
}

// ── Overview ─────────────────────────────────────────────────────────────────────────────────────────────

export interface Rc3StepOverview {
  /** `comic` is there only for comic projects (#1209). */
  status: Record<Exclude<Rc3StepKey, "comic">, Rc3StepStatus | null> & { comic?: Rc3StepStatus | null };
  prerequisite: Record<Exclude<Rc3StepKey, "comic">, Rc3Prerequisite> & { comic?: Rc3Prerequisite };
  /** The episode is finished: every story part's final cut is approved and not out of date. */
  episodeComplete: boolean;
}

const MET: Rc3Prerequisite = { kind: "met" };
const UNKNOWN: Rc3Prerequisite = { kind: "unknown" };
const missing = (reason: TranslationKey): Rc3Prerequisite => ({ kind: "missing", reason });

/** Story setup's in-flight blocks: the setup is moving, not stuck. */
const SETUP_MOVING: readonly StorySetupBlock[] = ["preparing", "split_running", "settings_saving"];

function setupStatus(block: StorySetupBlock | null): Rc3StepStatus | null {
  if (block === "loading") return null;
  if (block === null) return { state: "complete", reason: "rc3_status_setup_complete" };
  const reason = STORY_SETUP_BLOCK_KEYS[block];
  if (block === "no_story") return { state: "not_started", reason };
  return { state: SETUP_MOVING.includes(block) ? "in_progress" : "needs_attention", reason };
}

function comicStatus(f: { used: boolean; stale: boolean }): Rc3StepStatus {
  if (!f.used) return { state: "not_started", reason: "rc3_status_comic_none" };
  if (f.stale) return { state: "out_of_date", reason: "rc3_status_comic_stale" };
  return { state: "complete", reason: "rc3_status_comic_complete" };
}

function scriptStatus(f: Rc3ScriptFacts): Rc3StepStatus {
  if (f.usableApproved) return { state: "complete", reason: "rc3_status_script_complete" };
  if (f.running) return { state: "in_progress", reason: "rc3_status_script_running" };
  if (f.waitingApproval) return { state: "in_progress", reason: "rc3_status_script_waiting" };
  if (f.approvedOutdated) return { state: "out_of_date", reason: "rc3_status_script_outdated" };
  if (f.failed) return { state: "needs_attention", reason: "rc3_status_script_failed" };
  return { state: "not_started", reason: "rc3_status_script_none" };
}

function sheetsStatus(f: Rc3SheetsFacts): Rc3StepStatus {
  if (f.missing > 0) return { state: "needs_attention", reason: "rc3_status_sheets_missing", params: { n: f.missing } };
  return { state: "ready", reason: "rc3_status_sheets_ready" };
}

function directionStatus(f: Rc3DirectionFacts, sheets: Rc3SheetsFacts | null): Rc3StepStatus {
  if (f.approvedCurrent) return { state: "complete", reason: "rc3_status_direction_complete" };
  if (f.running) return { state: "in_progress", reason: "rc3_status_direction_running" };
  if (f.waitingApproval) return { state: "in_progress", reason: "rc3_status_direction_waiting" };
  if (f.outdated === "script") return { state: "out_of_date", reason: "rc3_status_direction_outdated_script" };
  if (f.outdated === "sheets") return { state: "out_of_date", reason: "rc3_status_direction_outdated_sheets" };
  if (f.failed) return { state: "needs_attention", reason: "rc3_status_direction_failed" };
  if (sheets && sheets.missing > 0) {
    return { state: "needs_attention", reason: "rc3_status_direction_sheets_first", params: { n: sheets.missing } };
  }
  return { state: "not_started", reason: "rc3_status_direction_none" };
}

function storyboardStatus(f: Rc3StoryboardFacts): Rc3StepStatus {
  const count = { done: f.framesApproved, total: f.framesTotal };
  if (f.approvedCurrent) return { state: "complete", reason: "rc3_status_storyboard_complete", params: { total: f.framesTotal }, count };
  if (!f.any) return { state: "not_started", reason: "rc3_status_storyboard_none" };
  if (f.outdated) return { state: "out_of_date", reason: "rc3_status_storyboard_outdated" };
  if (f.running) return { state: "in_progress", reason: "rc3_status_storyboard_running" };
  if (f.failed) return { state: "needs_attention", reason: "rc3_status_storyboard_failed" };
  if (f.framesFailed > 0) {
    return { state: "needs_attention", reason: "rc3_status_storyboard_frames_failed", params: { n: f.framesFailed }, count };
  }
  if (f.framesChanged > 0) {
    return { state: "out_of_date", reason: "rc3_status_storyboard_frames_changed", params: { n: f.framesChanged }, count };
  }
  return {
    state: "in_progress",
    reason: "rc3_status_storyboard_frames",
    params: { done: f.framesApproved, total: f.framesTotal },
    count,
  };
}

function videoStatus(f: Rc3VideoFacts): Rc3StepStatus {
  const count = { done: f.clipsDone, total: f.clipsTotal };
  if (!f.plan) return { state: "not_started", reason: "rc3_status_video_none" };
  if (f.planOutdated) return { state: "out_of_date", reason: "rc3_status_video_plan_outdated" };
  if (f.planRunning) return { state: "in_progress", reason: "rc3_status_video_plan_running" };
  if (f.planFailed) return { state: "needs_attention", reason: "rc3_status_video_plan_failed" };
  if (f.clipsTotal > 0 && f.clipsDone === f.clipsTotal) {
    return { state: "complete", reason: "rc3_status_video_complete", params: { total: f.clipsTotal }, count };
  }
  if (f.clipsFailed > 0) return { state: "needs_attention", reason: "rc3_status_video_clips_failed", params: { n: f.clipsFailed }, count };
  if (f.clipsChanged > 0) return { state: "out_of_date", reason: "rc3_status_video_clips_changed", params: { n: f.clipsChanged }, count };
  return { state: "in_progress", reason: "rc3_status_video_clips", params: { done: f.clipsDone, total: f.clipsTotal }, count };
}

function finalCutStatus(f: Rc3FinalCutFacts): Rc3StepStatus {
  const parts = Math.max(f.parts, 1);
  const count = f.parts > 1 ? { done: f.partsApproved, total: f.parts } : undefined;
  if (f.parts > 0 && f.partsApproved === f.parts) return { state: "complete", reason: "rc3_status_final_complete" };
  if (f.partsOutOfDate > 0) return { state: "out_of_date", reason: "rc3_status_final_outdated", params: { n: f.partsOutOfDate }, count };
  if (f.exportRunning) return { state: "in_progress", reason: "rc3_status_final_exporting", count };
  if (f.deliverableExport) return { state: "in_progress", reason: "rc3_status_final_approve", count };
  if (parts > 1 && f.partsApproved > 0) {
    return { state: "in_progress", reason: "rc3_status_final_parts", params: { done: f.partsApproved, total: f.parts }, count };
  }
  if (f.exportProblem) return { state: "needs_attention", reason: "rc3_status_final_export_problem", count };
  return { state: "not_started", reason: "rc3_status_final_none", count };
}

/** #1186 D17: one status for all three steps. */
function finishedVideoStatus(video: Rc3FinishedVideo | null): Rc3StepStatus {
  if (!video) return { state: "not_started", reason: "rc3_status_demo_none" };
  const guessed = video.guessedCuts?.length ?? 0;
  if (guessed > 0) return { state: "needs_attention", reason: "rc3_status_demo_guessed", params: { n: guessed } };
  return { state: "complete", reason: "rc3_status_demo_complete" };
}

/** The status of a step whose own facts are known, or the prerequisite's reason when it is missing. */
function gated(prerequisite: Rc3Prerequisite, status: () => Rc3StepStatus | null): Rc3StepStatus | null {
  if (prerequisite.kind === "unknown") return null;
  if (prerequisite.kind === "missing") return { state: "not_started", reason: prerequisite.reason };
  return status();
}

/** One prerequisite after another: the first one missing (or still unknown) is the one that counts. */
function then(before: Rc3Prerequisite, own: () => Rc3Prerequisite): Rc3Prerequisite {
  return before.kind === "met" ? own() : before;
}

export function rc3StepOverview(facts: Rc3StepFacts): Rc3StepOverview {
  const { setupBlock, script, sheets, direction, storyboard, video, finalCut } = facts;

  // Script needs a finished Story setup. Its block never carries on to later steps (an older project with, say, an
  // unsaved genre is not trapped); with no story at all there is no script either, so later steps stop at Script.
  const scriptPre: Rc3Prerequisite =
    setupBlock === null ? MET : setupBlock === "loading" ? UNKNOWN : missing(STORY_SETUP_BLOCK_KEYS[setupBlock]);
  const needsScript: Rc3Prerequisite = script === null ? UNKNOWN : script.usableApproved ? MET : missing("rc3_prereq_script");
  const storyboardPre = then(needsScript, () =>
    direction === null ? UNKNOWN : direction.approvedCurrent ? MET : missing("rc3_prereq_direction")
  );
  const videoPre = then(storyboardPre, () =>
    storyboard === null ? UNKNOWN : storyboard.approvedCurrent || storyboard.someReady ? MET : missing("rc3_prereq_storyboard")
  );
  const finalPre = then(videoPre, () =>
    storyboard?.someReady ? missing("rc3_prereq_storyboard") : video === null ? UNKNOWN : video.plan && video.clipsMade > 0 ? MET : missing("rc3_prereq_video")
  );

  const prerequisite: Rc3StepOverview["prerequisite"] = {
    setup: MET,
    script: scriptPre,
    sheets: needsScript,
    direction: needsScript,
    storyboard: storyboardPre,
    video: videoPre,
    finalCut: finalPre,
  };

  const status: Rc3StepOverview["status"] = {
    setup: setupStatus(setupBlock),
    // Script shows its own state even when Story setup is unfinished: an older project may have scripts already.
    script: script === null ? null : scriptStatus(script),
    sheets: gated(needsScript, () => (sheets === null ? null : sheetsStatus(sheets))),
    direction: gated(needsScript, () => (direction === null ? null : directionStatus(direction, sheets))),
    storyboard: gated(storyboardPre, () => (storyboard === null ? null : storyboardStatus(storyboard))),
    video: gated(videoPre, () => (video === null ? null : videoStatus(video))),
    finalCut: gated(finalPre, () => (finalCut === null ? null : finalCutStatus(finalCut))),
  };

  const { comic } = facts;
  if (comic !== undefined) {
    prerequisite.comic = MET;
    prerequisite.setup = comic === null ? UNKNOWN : comic.used ? MET : missing("rc3_prereq_comic");
    status.comic = comic === null ? null : comicStatus(comic);
  }

  const { finishedVideo } = facts;
  if (finishedVideo !== undefined) {
    prerequisite.video = prerequisite.finalCut = storyboardPre;
    status.storyboard = status.video = status.finalCut = gated(storyboardPre, () => finishedVideoStatus(finishedVideo));
  }

  return { status, prerequisite, episodeComplete: status.finalCut?.state === "complete" };
}

// ── Where a reason is fixed ──────────────────────────────────────────────────────────────────────────────

/** The step a "do this first" reason is about. */
const PREREQUISITE_STEP: Partial<Record<TranslationKey, Rc3StepKey>> = {
  rc3_prereq_comic: "comic",
  rc3_prereq_script: "script",
  rc3_prereq_direction: "direction",
  rc3_prereq_storyboard: "storyboard",
  rc3_prereq_video: "video",
};

/** The place (`data-fix-id` / `data-fix-also`) where each reason is dealt with. A reason left out needs no one. */
const FIX_AT: Partial<Record<TranslationKey, { step: Rc3StepKey; id: string }>> = {
  rc3_status_comic_none: { step: "comic", id: "comic" },
  rc3_status_comic_stale: { step: "comic", id: "comic" },
  story_setup_block_no_story: { step: "setup", id: "setup-story" },
  story_setup_block_chapters_stale: { step: "setup", id: "setup-story" },
  story_setup_block_split_missing: { step: "setup", id: "setup-story" },
  story_setup_block_settings_save_failed: { step: "setup", id: "setup-settings" },
  story_setup_block_settings_missing: { step: "setup", id: "setup-settings" },
  rc3_status_script_none: { step: "script", id: "script-run" },
  rc3_status_script_outdated: { step: "script", id: "script-run" },
  rc3_status_script_failed: { step: "script", id: "script-run" },
  rc3_status_script_waiting: { step: "script", id: "script-approve" },
  rc3_status_sheets_missing: { step: "sheets", id: "sheets-missing" },
  rc3_status_direction_sheets_first: { step: "sheets", id: "sheets-missing" },
  rc3_status_direction_none: { step: "direction", id: "direction-run" },
  rc3_status_direction_failed: { step: "direction", id: "direction-run" },
  rc3_status_direction_outdated_script: { step: "direction", id: "direction-run" },
  rc3_status_direction_outdated_sheets: { step: "direction", id: "direction-run" },
  rc3_status_direction_waiting: { step: "direction", id: "direction-approve" },
  rc3_status_storyboard_none: { step: "storyboard", id: "storyboard-run" },
  rc3_status_storyboard_outdated: { step: "storyboard", id: "storyboard-run" },
  rc3_status_storyboard_failed: { step: "storyboard", id: "storyboard-run" },
  rc3_status_storyboard_frames_failed: { step: "storyboard", id: "frame:failed" },
  rc3_status_storyboard_frames_changed: { step: "storyboard", id: "frame:changed" },
  rc3_status_storyboard_frames: { step: "storyboard", id: "frame:open" },
  rc3_status_video_none: { step: "video", id: "video-cap" },
  rc3_status_video_plan_outdated: { step: "video", id: "video-cap" },
  rc3_status_video_plan_failed: { step: "video", id: "video-cap" },
  rc3_status_video_clips_failed: { step: "video", id: "clip:failed" },
  rc3_status_video_clips_changed: { step: "video", id: "clip:changed" },
  rc3_status_video_clips: { step: "video", id: "clip:open" },
  rc3_status_final_none: { step: "finalCut", id: "final-export" },
  rc3_status_final_parts: { step: "finalCut", id: "final-export" },
  rc3_status_final_outdated: { step: "finalCut", id: "final-export" },
  rc3_status_final_approve: { step: "finalCut", id: "final-exports" },
  rc3_status_final_export_problem: { step: "finalCut", id: "final-exports" },
  rc3_status_demo_none: { step: "finalCut", id: "demo-upload" },
};

/** Where a status or a "do this first" reason is dealt with, or null when there is nothing for the producer to do. */
export function rc3FixFor(reason: TranslationKey, overview: Rc3StepOverview | null | undefined): FixTarget | null {
  const first = PREREQUISITE_STEP[reason];
  if (first) {
    // The earlier step's own state says what to do there.
    const own = overview?.status[first]?.reason;
    return (own && own !== reason ? rc3FixFor(own, overview) : null) ?? { stage: RC3_STEP_STAGE_IDS[first] };
  }
  const at = FIX_AT[reason];
  return at ? { stage: RC3_STEP_STAGE_IDS[at.step], id: at.id } : null;
}

// ── What's left ──────────────────────────────────────────────────────────────────────────────────────────

export interface Rc3ChecklistItem {
  step: Rc3StepKey;
  stage: number;
  /** Complete, or (Characters & Places) ready. */
  done: boolean;
  /** The step on screen. */
  current: boolean;
  state: Rc3StepState;
  reason: TranslationKey;
  params?: Record<string, string | number>;
  /** Where it is dealt with; null when there is nothing to do there (a job running). */
  fix: FixTarget | null;
}

/**
 * The step on screen and every step before it, each with its real state (handoff P1-2). Built only from
 * `rc3StepOverview`, so the list, the rail and Next never disagree. Steps still loading are left out.
 */
export function rc3WhatsLeft(overview: Rc3StepOverview, current: Rc3StepKey): Rc3ChecklistItem[] {
  const upTo = RC3_STEP_ORDER.indexOf(current);
  if (upTo < 0) return [];
  const items: Rc3ChecklistItem[] = [];
  for (const step of RC3_STEP_ORDER.slice(0, upTo + 1)) {
    const status = overview.status[step];
    if (!status) continue; // loading, or `comic` outside a comic project
    items.push({
      step,
      stage: RC3_STEP_STAGE_IDS[step],
      done: status.state === "complete" || status.state === "ready",
      current: step === current,
      state: status.state,
      reason: status.reason,
      params: status.params,
      fix: rc3FixFor(status.reason, overview),
    });
  }
  return items;
}
