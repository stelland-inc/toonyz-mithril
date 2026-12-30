import fs from "fs";
import path from "path";
import { describe, expect, it } from "vitest";
import {
  toRc3Clip,
  toRc3Cut,
  toRc3Direction,
  toRc3Frame,
  toRc3Run,
  toRc3Storyboard,
  toRc3VideoPlan,
} from "../services/firestore/rc3Runs";
import type { Rc3Cut, Rc3Run } from "../services/firestore/types";
import {
  rc3DirectionFacts,
  rc3FinalCutFacts,
  rc3ScriptFacts,
  rc3SheetsFacts,
  rc3StepKeyOf,
  rc3FixFor,
  rc3WhatsLeft,
  rc3StepOverview,
  rc3StoryboardFacts,
  rc3VideoFacts,
  type Rc3DirectionFacts,
  type Rc3FinalCutFacts,
  type Rc3ScriptFacts,
  type Rc3StepFacts,
  type Rc3StoryboardFacts,
  type Rc3VideoFacts,
} from "./stepStatus";

// ── Fixtures ──────────────────────────────────────────────────────────────────────────────────────────────

const story = { digests: ["d-part1"], revision: "rev-2", appliedAt: 2000, loaded: true };
const source = { partIndex: 0, textDigest: "d-part1", paragraphCount: null, sourceRevision: "rev-2" };

const run = (id: string, data: Partial<Rc3Run> & { approved?: boolean } = {}) => {
  const { approved = false, ...rest } = data;
  return toRc3Run(id, {
    status: "ready",
    source,
    views: { scriptDigest: "s1" } as Rc3Run["views"],
    ...(approved ? { approval: { scriptDigest: "s1" } as Rc3Run["approval"] } : {}),
    ...rest,
  });
};

const script = (over: Partial<Rc3ScriptFacts> = {}): Rc3ScriptFacts => ({
  usableApproved: true,
  approvedOutdated: false,
  running: false,
  waitingApproval: false,
  failed: false,
  ...over,
});
const direction = (over: Partial<Rc3DirectionFacts> = {}): Rc3DirectionFacts => ({
  approvedCurrent: true,
  outdated: null,
  running: false,
  waitingApproval: false,
  failed: false,
  ...over,
});
const storyboard = (over: Partial<Rc3StoryboardFacts> = {}): Rc3StoryboardFacts => ({
  approvedCurrent: true,
  outdated: false,
  any: true,
  running: false,
  failed: false,
  framesApproved: 12,
  framesTotal: 12,
  framesFailed: 0,
  framesChanged: 0,
  ...over,
});
const video = (over: Partial<Rc3VideoFacts> = {}): Rc3VideoFacts => ({
  plan: true,
  planOutdated: false,
  planRunning: false,
  planFailed: false,
  clipsTotal: 6,
  clipsDone: 6,
  clipsMade: 6,
  clipsFailed: 0,
  clipsChanged: 0,
  ...over,
});
const finalCut = (over: Partial<Rc3FinalCutFacts> = {}): Rc3FinalCutFacts => ({
  parts: 1,
  partsApproved: 1,
  partsOutOfDate: 0,
  deliverableExport: true,
  exportRunning: false,
  exportProblem: false,
  ...over,
});
const allDone = (over: Partial<Rc3StepFacts> = {}): Rc3StepFacts => ({
  setupBlock: null,
  script: script(),
  sheets: { missing: 0 },
  direction: direction(),
  storyboard: storyboard(),
  video: video(),
  finalCut: finalCut(),
  ...over,
});

// ── Overview ──────────────────────────────────────────────────────────────────────────────────────────────

describe("rc3StepOverview: a finished episode", () => {
  it("shows every step with its real state, and Characters & Places as ready, never complete", () => {
    const { status, prerequisite, episodeComplete } = rc3StepOverview(allDone());
    expect(status.setup?.state).toBe("complete");
    expect(status.script?.state).toBe("complete");
    expect(status.sheets?.state).toBe("ready");
    expect(status.direction?.state).toBe("complete");
    expect(status.storyboard).toMatchObject({ state: "complete", count: { done: 12, total: 12 } });
    expect(status.video).toMatchObject({ state: "complete", count: { done: 6, total: 6 } });
    expect(status.finalCut?.state).toBe("complete");
    expect(Object.values(prerequisite).every((p) => p.kind === "met")).toBe(true);
    expect(episodeComplete).toBe(true);
  });
});

describe("rc3StepOverview: nothing done yet", () => {
  const empty: Rc3StepFacts = {
    setupBlock: null,
    script: script({ usableApproved: false }),
    sheets: null,
    direction: null,
    storyboard: null,
    video: null,
    finalCut: null,
  };

  it("never marks a later step done; every step after Script waits for an approved script, with the reason", () => {
    const { status, prerequisite, episodeComplete } = rc3StepOverview(empty);
    expect(status.script).toEqual({ state: "not_started", reason: "rc3_status_script_none" });
    for (const key of ["sheets", "direction", "storyboard", "video", "finalCut"] as const) {
      expect(prerequisite[key]).toEqual({ kind: "missing", reason: "rc3_prereq_script" });
      expect(status[key]).toEqual({ state: "not_started", reason: "rc3_prereq_script" });
    }
    expect(episodeComplete).toBe(false);
  });
});

describe("rc3StepOverview: loading", () => {
  it("shows no state while the data loads, and holds the prerequisite as unknown", () => {
    const { status, prerequisite } = rc3StepOverview({
      setupBlock: "loading",
      script: null,
      sheets: null,
      direction: null,
      storyboard: null,
      video: null,
      finalCut: null,
    });
    expect(Object.values(status).every((s) => s === null)).toBe(true);
    expect(prerequisite.script).toEqual({ kind: "unknown" });
    expect(prerequisite.finalCut).toEqual({ kind: "unknown" });
  });

  it("shows the earlier steps while a later one is still loading", () => {
    const { status, prerequisite } = rc3StepOverview(allDone({ video: null, finalCut: null }));
    expect(status.storyboard?.state).toBe("complete");
    expect(status.video).toBeNull();
    expect(prerequisite.video).toEqual({ kind: "met" });
    expect(prerequisite.finalCut).toEqual({ kind: "unknown" });
    expect(status.finalCut).toBeNull();
  });
});

describe("rc3StepOverview: Story setup", () => {
  it("is in progress while the story is prepared, needs attention when a choice is missing, not started with no story", () => {
    expect(rc3StepOverview(allDone({ setupBlock: "preparing" })).status.setup).toEqual({
      state: "in_progress",
      reason: "story_setup_block_preparing",
    });
    expect(rc3StepOverview(allDone({ setupBlock: "settings_missing" })).status.setup?.state).toBe("needs_attention");
    expect(rc3StepOverview(allDone({ setupBlock: "no_story" })).status.setup?.state).toBe("not_started");
  });

  it("locks Script with Story setup's reason, but never carries that block past Script", () => {
    const { prerequisite, status } = rc3StepOverview(allDone({ setupBlock: "settings_missing" }));
    expect(prerequisite.script).toEqual({ kind: "missing", reason: "story_setup_block_settings_missing" });
    // An older project already has an approved script: Script still says so, and later steps are open.
    expect(status.script?.state).toBe("complete");
    expect(prerequisite.direction).toEqual({ kind: "met" });
  });
});

describe("rc3StepOverview: Script", () => {
  it("names a running script, one waiting for approval, an outdated approval and a failure", () => {
    const of = (f: Partial<Rc3ScriptFacts>) => rc3StepOverview(allDone({ script: script({ usableApproved: false, ...f }) })).status.script;
    expect(of({ running: true })?.state).toBe("in_progress");
    expect(of({ waitingApproval: true })).toEqual({ state: "in_progress", reason: "rc3_status_script_waiting" });
    expect(of({ approvedOutdated: true })).toEqual({ state: "out_of_date", reason: "rc3_status_script_outdated" });
    expect(of({ failed: true })?.state).toBe("needs_attention");
  });
});

describe("rc3StepOverview: Characters & Places", () => {
  it("needs attention while sheets the script needs are missing, with the number", () => {
    const { status } = rc3StepOverview(allDone({ sheets: { missing: 3 } }));
    expect(status.sheets).toEqual({ state: "needs_attention", reason: "rc3_status_sheets_missing", params: { n: 3 } });
  });

  it("asks for the sheets on Direction when it has no direction yet", () => {
    const { status } = rc3StepOverview(
      allDone({ sheets: { missing: 2 }, direction: direction({ approvedCurrent: false }), storyboard: null, video: null, finalCut: null })
    );
    expect(status.direction).toEqual({ state: "needs_attention", reason: "rc3_status_direction_sheets_first", params: { n: 2 } });
  });
});

describe("rc3StepOverview: Direction", () => {
  const without = (f: Partial<Rc3DirectionFacts>) =>
    rc3StepOverview(allDone({ direction: direction({ approvedCurrent: false, ...f }), storyboard: null, video: null, finalCut: null }));

  it("is out of date when the only approved direction was made for an earlier script or sheets", () => {
    expect(without({ outdated: "script" }).status.direction?.reason).toBe("rc3_status_direction_outdated_script");
    expect(without({ outdated: "sheets" }).status.direction).toEqual({
      state: "out_of_date",
      reason: "rc3_status_direction_outdated_sheets",
    });
  });

  it("locks Storyboard, Video and Final cut behind the direction", () => {
    const { prerequisite, status } = without({});
    expect(prerequisite.storyboard).toEqual({ kind: "missing", reason: "rc3_prereq_direction" });
    expect(prerequisite.video).toEqual({ kind: "missing", reason: "rc3_prereq_direction" });
    expect(status.finalCut).toEqual({ state: "not_started", reason: "rc3_prereq_direction" });
  });
});

describe("rc3StepOverview: Storyboard", () => {
  it("counts the approved frames", () => {
    const { status, prerequisite } = rc3StepOverview(
      allDone({ storyboard: storyboard({ approvedCurrent: false, framesApproved: 3 }), video: null, finalCut: null })
    );
    expect(status.storyboard).toEqual({
      state: "in_progress",
      reason: "rc3_status_storyboard_frames",
      params: { done: 3, total: 12 },
      count: { done: 3, total: 12 },
    });
    expect(prerequisite.video).toEqual({ kind: "missing", reason: "rc3_prereq_storyboard" });
  });

  it("says when frames failed, changed since approval, or the storyboard no longer fits the direction", () => {
    const of = (f: Partial<Rc3StoryboardFacts>) =>
      rc3StepOverview(allDone({ storyboard: storyboard({ approvedCurrent: false, ...f }), video: null, finalCut: null })).status.storyboard;
    expect(of({ framesFailed: 2 })?.state).toBe("needs_attention");
    expect(of({ framesChanged: 1 })?.state).toBe("out_of_date");
    expect(of({ outdated: true })?.reason).toBe("rc3_status_storyboard_outdated");
    expect(of({ any: false, framesTotal: 0, framesApproved: 0 })).toEqual({ state: "not_started", reason: "rc3_status_storyboard_none" });
  });
});

describe("rc3StepOverview: Video", () => {
  const of = (f: Partial<Rc3VideoFacts>) => rc3StepOverview(allDone({ video: video(f), finalCut: null }));

  it("is complete only when every clip of a current plan is finished", () => {
    expect(of({ clipsDone: 4, clipsMade: 4 }).status.video).toMatchObject({ state: "in_progress", params: { done: 4, total: 6 } });
    expect(of({ planOutdated: true }).status.video?.state).toBe("out_of_date");
    expect(of({ clipsDone: 5, clipsFailed: 1, clipsMade: 5 }).status.video?.state).toBe("needs_attention");
    expect(of({ clipsDone: 5, clipsChanged: 1 }).status.video?.state).toBe("out_of_date");
  });

  it("opens Final cut once at least one clip is made, and not before", () => {
    expect(of({ clipsDone: 0, clipsMade: 0 }).prerequisite.finalCut).toEqual({ kind: "missing", reason: "rc3_prereq_video" });
    expect(of({ plan: false, clipsMade: 0, clipsDone: 0, clipsTotal: 0 }).status.video).toEqual({
      state: "not_started",
      reason: "rc3_status_video_none",
    });
    // Stage 6: the Video step opens with some pictures still open; the Final cut still needs every one.
    const some = rc3StepOverview(allDone({ storyboard: storyboard({ approvedCurrent: false, someReady: true, framesApproved: 3 }) }));
    expect(some.prerequisite.video).toEqual({ kind: "met" });
    expect(some.status.storyboard?.state).not.toBe("complete");
    expect(some.prerequisite.finalCut).toEqual({ kind: "missing", reason: "rc3_prereq_storyboard" });
    expect(of({ clipsDone: 1, clipsMade: 1 }).prerequisite.finalCut).toEqual({ kind: "met" });
  });
});

describe("rc3StepOverview: Final cut", () => {
  const of = (f: Partial<Rc3FinalCutFacts>) => rc3StepOverview(allDone({ finalCut: finalCut(f) }));

  it("is complete only when every part is approved as final and still current", () => {
    expect(of({ partsApproved: 0 }).status.finalCut).toEqual({ state: "in_progress", reason: "rc3_status_final_approve" });
    expect(of({ partsApproved: 0 }).episodeComplete).toBe(false);
    expect(of({ partsApproved: 0, partsOutOfDate: 1 }).status.finalCut?.state).toBe("out_of_date");
    expect(of({ partsApproved: 0, partsOutOfDate: 1 }).episodeComplete).toBe(false);
  });

  it("counts parts approved as final", () => {
    const { status, episodeComplete } = of({ parts: 3, partsApproved: 1, deliverableExport: false });
    expect(status.finalCut).toEqual({
      state: "in_progress",
      reason: "rc3_status_final_parts",
      params: { done: 1, total: 3 },
      count: { done: 1, total: 3 },
    });
    expect(episodeComplete).toBe(false);
  });

  it("says when nothing was exported or the last export did not pass", () => {
    expect(of({ partsApproved: 0, deliverableExport: false }).status.finalCut?.reason).toBe("rc3_status_final_none");
    expect(of({ partsApproved: 0, deliverableExport: false, exportProblem: true }).status.finalCut?.state).toBe("needs_attention");
  });
});

describe("rc3StepKeyOf", () => {
  it("maps the RC3 stage ids and nothing else", () => {
    expect(rc3StepKeyOf(1)).toBe("setup");
    expect(rc3StepKeyOf(44)).toBe("video");
    expect(rc3StepKeyOf(7)).toBeNull();
  });
});

// ── Facts ─────────────────────────────────────────────────────────────────────────────────────────────────

describe("rc3ScriptFacts", () => {
  it("is null while the runs load", () => {
    expect(rc3ScriptFacts(null, story)).toBeNull();
  });

  it("finds a usable approval, and an approval only from an earlier story", () => {
    expect(rc3ScriptFacts([run("r1", { approved: true })], story)).toMatchObject({ usableApproved: true });
    const old = run("r0", { approved: true, source: { ...source, textDigest: "d-old", sourceRevision: "rev-1" } as Rc3Run["source"] });
    expect(rc3ScriptFacts([old], story)).toMatchObject({ usableApproved: false, approvedOutdated: true });
  });

  it("sees a script waiting for approval, one running, and a failed newest run", () => {
    expect(rc3ScriptFacts([run("r1")], story)).toMatchObject({ waitingApproval: true });
    expect(rc3ScriptFacts([run("r2", { status: "running" })], story)).toMatchObject({ running: true });
    expect(rc3ScriptFacts([run("r2", { status: "failed" }), run("r1")], story)).toMatchObject({ failed: true });
  });
});

describe("rc3SheetsFacts", () => {
  it("counts the characters and places the script names that have no sheet", () => {
    const r = run("r1", {
      script: { scenes: [{ location_ref: "L_ROOM", beats: [{ actor_refs: ["C_A", "C_B"] }] }] },
    });
    expect(rc3SheetsFacts(r, { loaded: true, props: [], backgrounds: [] })).toEqual({ missing: 3 });
    expect(rc3SheetsFacts(r, { loaded: false, props: [], backgrounds: [] })).toBeNull();
    expect(rc3SheetsFacts(null, { loaded: true, props: [], backgrounds: [] })).toBeNull();
  });
});

describe("rc3DirectionFacts", () => {
  it("is null until the directions are read", () => {
    expect(rc3DirectionFacts({ loaded: false, directions: [], picked: null, unavailable: [] })).toBeNull();
  });

  it("names the reason the approved directions are left out", () => {
    const d = toRc3Direction("d1", "r1", { status: "ready" });
    expect(rc3DirectionFacts({ loaded: true, directions: [d], picked: d, unavailable: [] })).toMatchObject({
      approvedCurrent: true,
      outdated: null,
    });
    expect(
      rc3DirectionFacts({ loaded: true, directions: [d], picked: null, unavailable: [{ scriptChanged: false, changedSheets: ["C_A"] }] })
    ).toMatchObject({ approvedCurrent: false, outdated: "sheets", waitingApproval: true });
    expect(
      rc3DirectionFacts({ loaded: true, directions: [d], picked: null, unavailable: [{ scriptChanged: true, changedSheets: [] }] })?.outdated
    ).toBe("script");
  });
});

describe("rc3StoryboardFacts", () => {
  const dir = toRc3Direction("d1", "r1", { status: "ready", directionDigest: "dd1" });
  const board = toRc3Storyboard("s1", "r1", "d1", {
    status: "ready",
    directionDigest: "dd1",
    storyboard: {
      frames: [
        { shot_id: "SH1", start_state: "a", visual_instruction: "b" },
        { shot_id: "SH2", start_state: "c", visual_instruction: "d" },
        { shot_id: "SH3", start_state: "e", visual_instruction: "f" },
      ],
    } as never,
  });
  const drawn = (shotId: string, prompt: string, approved: boolean) =>
    toRc3Frame(shotId, {
      status: "done",
      prompt,
      imageKey: `img-${shotId}`,
      approval: approved ? ({ imageKey: `img-${shotId}` } as never) : null,
    });

  it("is null while the storyboards or the counted storyboard's frames load", () => {
    expect(rc3StoryboardFacts({ loaded: false, direction: dir, storyboards: [], framesById: {}, picked: null })).toBeNull();
    expect(rc3StoryboardFacts({ loaded: true, direction: dir, storyboards: [board], framesById: {}, picked: null })).toBeNull();
  });

  it("counts approved, failed and changed frames of the newest storyboard that fits the direction", () => {
    const frames = [
      drawn("SH1", "", true), // approved earlier, text changed since (prompt no longer matches): changed
      toRc3Frame("SH2", { status: "failed" }),
      toRc3Frame("SH3", { status: "drawing" }),
    ];
    const facts = rc3StoryboardFacts({ loaded: true, direction: dir, storyboards: [board], framesById: { s1: frames }, picked: null });
    expect(facts).toMatchObject({ approvedCurrent: false, any: true, framesTotal: 3, framesApproved: 0, framesFailed: 1, framesChanged: 1 });
  });

  it("is out of date when no storyboard fits the direction any more", () => {
    const moved = toRc3Direction("d1", "r1", { status: "ready", directionDigest: "dd2" });
    const facts = rc3StoryboardFacts({ loaded: true, direction: moved, storyboards: [board], framesById: {}, picked: null });
    expect(facts).toMatchObject({ outdated: true, any: true, framesTotal: 0 });
  });
});

describe("rc3VideoFacts", () => {
  const board = toRc3Storyboard("s1", "r1", "d1", {
    status: "ready",
    storyboardDigest: "sb1",
    storyboard: { frames: [{ shot_id: "SH1" }, { shot_id: "SH2" }] } as never,
  });
  const plan = toRc3VideoPlan("pl1", "r1", "d1", "s1", {
    status: "ready",
    storyboardDigest: "sb1",
    plan: { jobs: [{ job_id: "j1", shot_ids: ["SH1"] }, { job_id: "j2", shot_ids: ["SH2"] }] } as never,
  });

  it("is null while the plans or the clips load, and empty with no plan", () => {
    expect(rc3VideoFacts({ storyboard: board, frames: [], plan: null, plansLoaded: false, clips: null })).toBeNull();
    expect(rc3VideoFacts({ storyboard: board, frames: [], plan, plansLoaded: true, clips: null })).toBeNull();
    expect(rc3VideoFacts({ storyboard: board, frames: [], plan: null, plansLoaded: true, clips: null })).toMatchObject({ plan: false });
  });

  it("counts failed clips, and a finished clip whose frame is no longer approved as changed, not done", () => {
    const clips = [
      toRc3Clip("SH1", { status: "done", videoUrl: "https://v/1.mp4" }),
      toRc3Clip("SH2", { status: "failed" }),
    ];
    const facts = rc3VideoFacts({ storyboard: board, frames: [], plan, plansLoaded: true, clips });
    expect(facts).toMatchObject({ plan: true, planOutdated: false, clipsTotal: 2, clipsMade: 1, clipsDone: 0, clipsChanged: 1, clipsFailed: 1 });
  });

  it("sees a plan made for an earlier storyboard", () => {
    const old = toRc3VideoPlan("pl0", "r1", "d1", "s1", { status: "ready", storyboardDigest: "sb0", plan: plan.plan });
    expect(rc3VideoFacts({ storyboard: board, frames: [], plan: old, plansLoaded: true, clips: [] })?.planOutdated).toBe(true);
  });
});

describe("rc3FinalCutFacts", () => {
  const passed = (id: string, over: Partial<Rc3Cut> = {}) => toRc3Cut(id, { status: "completed", videoKey: `k-${id}`, ...over });

  it("is null while anything loads, or while an approval is still being checked", () => {
    expect(rc3FinalCutFacts({ parts: null, cuts: [] })).toBeNull();
    expect(rc3FinalCutFacts({ parts: [], cuts: null })).toBeNull();
    expect(rc3FinalCutFacts({ parts: [{ state: "approved", checked: false }], cuts: [] })).toBeNull();
  });

  it("counts the parts and reads the exports of the plan in use", () => {
    const facts = rc3FinalCutFacts({
      parts: [
        { state: "approved", checked: true },
        { state: "out_of_date", checked: true },
        { state: "not_approved", checked: true },
      ],
      cuts: [passed("c2"), toRc3Cut("c1", { status: "failed" })],
    });
    expect(facts).toEqual({
      parts: 3,
      partsApproved: 1,
      partsOutOfDate: 1,
      deliverableExport: true,
      exportRunning: false,
      exportProblem: false,
    });
  });

  it("sees an export in progress and a newest export that did not pass its check", () => {
    const blocked = passed("c3", { manifest: { verdict: "blocked" } as never });
    expect(rc3FinalCutFacts({ parts: [{ state: "not_approved", checked: true }], cuts: [toRc3Cut("c4", { status: "running" })] })?.exportRunning).toBe(true);
    expect(rc3FinalCutFacts({ parts: [{ state: "not_approved", checked: true }], cuts: [blocked] })).toMatchObject({
      deliverableExport: false,
      exportProblem: true,
    });
  });
});

describe("rc3WhatsLeft", () => {
  it("lists the step on screen and the steps before it, with nothing left on a finished episode", () => {
    const items = rc3WhatsLeft(rc3StepOverview(allDone()), "video");
    expect(items.map((i) => i.step)).toEqual(["setup", "script", "sheets", "direction", "storyboard", "video"]);
    expect(items.every((i) => i.done)).toBe(true);
    expect(items.filter((i) => i.current).map((i) => i.step)).toEqual(["video"]);
  });

  it("marks the unfinished earlier step with its own reason, and the steps it holds back with the prerequisite", () => {
    const overview = rc3StepOverview(allDone({ storyboard: storyboard({ approvedCurrent: false, framesFailed: 12 }) }));
    const items = rc3WhatsLeft(overview, "finalCut");
    const board = items.find((i) => i.step === "storyboard")!;
    expect(board).toMatchObject({ done: false, state: "needs_attention", reason: "rc3_status_storyboard_frames_failed", stage: 43 });
    expect(items.find((i) => i.step === "video")).toMatchObject({ done: false, reason: "rc3_prereq_storyboard" });
    expect(items.find((i) => i.step === "direction")?.done).toBe(true);
  });

  it("counts Characters & Places as done when ready, and leaves out steps still loading", () => {
    const items = rc3WhatsLeft(rc3StepOverview(allDone({ direction: null })), "direction");
    expect(items.find((i) => i.step === "sheets")).toMatchObject({ done: true, state: "ready" });
    expect(items.some((i) => i.step === "direction")).toBe(false);
  });
});

describe("rc3FixFor: a reason opens the place where it is dealt with", () => {
  it("a failed picture opens the failed frame; a step held back opens what the earlier step needs", () => {
    const overview = rc3StepOverview(allDone({ storyboard: storyboard({ approvedCurrent: false, framesFailed: 2 }) }));
    expect(rc3FixFor("rc3_status_storyboard_frames_failed", overview)).toEqual({ stage: 43, id: "frame:failed" });
    expect(rc3FixFor("rc3_prereq_storyboard", overview)).toEqual({ stage: 43, id: "frame:failed" });
    expect(rc3WhatsLeft(overview, "video").find((i) => i.step === "video")?.fix).toEqual({ stage: 43, id: "frame:failed" });
  });

  it("missing sheets open Characters & Places, also from Direction", () => {
    expect(rc3FixFor("rc3_status_direction_sheets_first", null)).toEqual({ stage: 41, id: "sheets-missing" });
  });

  it("while a job runs there is nothing to do, so nothing to click; an unknown earlier step opens as a whole", () => {
    expect(rc3FixFor("rc3_status_video_plan_running", null)).toBeNull();
    expect(rc3FixFor("rc3_status_script_complete", null)).toBeNull();
    expect(rc3FixFor("rc3_prereq_direction", null)).toEqual({ stage: 42 });
  });

  it("every place it names is marked on a page", () => {
    const own = fs.readFileSync(path.join(process.cwd(), "src/components/Mithril/storySetup/stepStatus.ts"), "utf8");
    const ids = new Set([...own.matchAll(/ id: "([a-z]+[-:][a-z]+)"/g)].map((m) => m[1]));
    const marked = ["IdConverter.tsx", ...["index.tsx", "components/RunDetail.tsx", "components/DirectionSection.tsx", "components/StoryboardSection.tsx", "components/VideoSection.tsx", "steps/Rc3SheetsStep.tsx", "steps/Rc3FinalCutStep.tsx", "components/FinishedVideoUpload.tsx"].map((f) => `Rc3Script/${f}`)]
      .map((f) => fs.readFileSync(path.join(process.cwd(), "src/components/Mithril", f), "utf8"))
      .flatMap((text) => [...text.matchAll(/data-fix-(?:id|also)="([^"]+)"/g)].flatMap((m) => m[1].split(" ")));
    expect(ids.size).toBeGreaterThan(12);
    expect([...ids].filter((id) => !marked.includes(id))).toEqual([]);
  });
});

describe("the Comic step (#1209 R17)", () => {
  it("is absent outside comic projects", () => {
    const overview = rc3StepOverview(allDone());
    expect(overview.status.comic).toBeUndefined();
    expect(overview.prerequisite.setup).toEqual({ kind: "met" });
  });

  it("is complete with a used episode that is not older than its panels; Story setup waits for one", () => {
    const of = (comic: Rc3StepFacts["comic"]) => rc3StepOverview(allDone({ comic }));
    expect(of(null).status.comic).toBeNull();
    expect(of({ used: false, stale: false }).status.comic?.state).toBe("not_started");
    expect(of({ used: false, stale: false }).prerequisite.setup).toMatchObject({ kind: "missing", reason: "rc3_prereq_comic" });
    expect(of({ used: true, stale: true }).status.comic?.state).toBe("out_of_date");
    expect(of({ used: true, stale: false }).status.comic?.state).toBe("complete");
    expect(of({ used: true, stale: false }).prerequisite.setup).toEqual({ kind: "met" });
  });
});
