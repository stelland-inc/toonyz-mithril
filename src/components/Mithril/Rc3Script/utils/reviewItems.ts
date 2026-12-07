import type { Rc3Issue, Rc3Run } from "../../services/firestore/types";
import { blockedReason } from "./blockedRun";
import type { Rc3GlossaryGap } from "./sheets";
import type { OutdatedReason } from "./sourceVersion";

/**
 * The Script step's Review panel as a list of findings (Step 2 UX). Built only from what the run already carries, and
 * changes no rule: what blocks approval is what the server refuses.
 * - `blocking`: approval is refused as things stand. A script of an earlier story (the server refuses it outright), and,
 *   with the workflow contract on, the script's check errors (the server asks for a fix, or for a reason where the check
 *   allows one).
 * - `warning`: worth a look; approval is not affected (lines shown as narration, new names, check errors when the
 *   workflow contract is off).
 * - `info`: notes from the story reading and the script writer. A blocked run's reason is not a note (#1093).
 * The story-check findings (audit P2, warn-only) keep their own list; only their counts join the summary.
 */

export type ReviewSeverity = "blocking" | "warning" | "info";

/** Where a finding sits: the line to open in "Edit lines", and how to say it (scene N, line M; or scene N alone). */
export interface ReviewLocation {
  beatId: string;
  scene: number;
  line: number | null;
}

export type ReviewItem =
  | { kind: "outdated"; severity: "blocking"; reason: OutdatedReason | undefined }
  | { kind: "check"; severity: "blocking" | "warning"; code: string; locations: ReviewLocation[]; unplaced: string[] }
  | { kind: "unnamedSpeaker"; severity: "warning"; locations: ReviewLocation[]; unplaced: string[] }
  | { kind: "newNames"; severity: "warning"; names: ReviewName[] }
  | { kind: "storyNote" | "scriptNote"; severity: "info"; issue: Rc3Issue; location: ReviewLocation | null };

export interface ReviewName {
  gap: Rc3GlossaryGap;
  /** Every line that uses the name (a place: each scene set there, at its first line). */
  locations: ReviewLocation[];
  /** The text of the first such line, for context. */
  context: string;
}

export interface ReviewCounts {
  blocking: number;
  review: number;
  notes: number;
}

interface BeatInfo {
  scene: number;
  line: number;
  text: string;
  actors: string[];
}

interface ScriptIndex {
  beats: Map<string, BeatInfo>;
  /** Scene id → its number and first beat id. */
  scenes: Map<string, { scene: number; firstBeat: string | null; place: string }>;
}

const str = (value: unknown): string => (typeof value === "string" ? value : "");
const records = (value: unknown): Record<string, unknown>[] =>
  Array.isArray(value) ? value.filter((x): x is Record<string, unknown> => Boolean(x) && typeof x === "object") : [];

export function indexScript(script: Rc3Run["script"]): ScriptIndex {
  const beats = new Map<string, BeatInfo>();
  const scenes = new Map<string, { scene: number; firstBeat: string | null; place: string }>();
  records((script as Record<string, unknown> | null)?.scenes).forEach((scene, i) => {
    const sceneBeats = records(scene.beats);
    scenes.set(str(scene.scene_id), {
      scene: i + 1,
      firstBeat: sceneBeats.length > 0 ? str(sceneBeats[0].beat_id) : null,
      place: str(scene.location_ref),
    });
    sceneBeats.forEach((beat, j) => {
      beats.set(str(beat.beat_id), {
        scene: i + 1,
        line: j + 1,
        text: str(beat.text),
        actors: Array.isArray(beat.actor_refs) ? beat.actor_refs.map(String) : [],
      });
    });
  });
  return { beats, scenes };
}

/** A line or scene id as a place in the script; null when the script has no such id. */
export function locate(index: ScriptIndex, id: string): ReviewLocation | null {
  const beat = index.beats.get(id);
  if (beat) return { beatId: id, scene: beat.scene, line: beat.line };
  const scene = index.scenes.get(id);
  if (scene?.firstBeat) return { beatId: scene.firstBeat, scene: scene.scene, line: null };
  return null;
}

function placeAll(index: ScriptIndex, ids: string[]): { locations: ReviewLocation[]; unplaced: string[] } {
  const locations: ReviewLocation[] = [];
  const unplaced: string[] = [];
  for (const id of ids) {
    const where = locate(index, id);
    if (where) locations.push(where);
    else unplaced.push(id);
  }
  return { locations, unplaced };
}

/** The lines that use a name: a person or item on the lines that name it, a place at the first line of its scenes. */
function nameLocations(index: ScriptIndex, gap: Rc3GlossaryGap): ReviewLocation[] {
  const out: ReviewLocation[] = [];
  if (gap.kind === "background") {
    for (const scene of index.scenes.values()) {
      if (scene.place === gap.id && scene.firstBeat) out.push({ beatId: scene.firstBeat, scene: scene.scene, line: null });
    }
    return out;
  }
  for (const [beatId, beat] of index.beats) {
    if (beat.actors.includes(gap.id)) out.push({ beatId, scene: beat.scene, line: beat.line });
  }
  return out;
}

/** An issue's path may name a line (`…S02_B03…`); anything else has no place to go. */
function issueLocation(index: ScriptIndex, issue: Rc3Issue): ReviewLocation | null {
  const match = /S\d+_B\d+/.exec(issue.path ?? "");
  return match ? locate(index, match[0]) : null;
}

export function buildReviewItems(args: {
  run: Pick<
    Rc3Run,
    "status" | "views" | "script" | "storyPack" | "checkErrors" | "checkErrorRefs" | "unnamedSpeakerRepairs" | "storyIssues" | "scriptIssues"
  >;
  gaps: Rc3GlossaryGap[];
  outdated: boolean;
  outdatedReason?: OutdatedReason;
  /** The server's workflow contract: on, it refuses to approve a script with check errors without a fix or a reason. */
  workflowContract: boolean;
}): ReviewItem[] {
  const { run, gaps, outdated, outdatedReason, workflowContract } = args;
  const index = indexScript(run.script);
  const items: ReviewItem[] = [];

  if (outdated && run.status === "ready") items.push({ kind: "outdated", severity: "blocking", reason: outdatedReason });

  if (run.views) {
    for (const code of run.checkErrors) {
      const { locations, unplaced } = placeAll(index, run.checkErrorRefs?.[code] ?? []);
      items.push({ kind: "check", severity: workflowContract ? "blocking" : "warning", code, locations, unplaced });
    }
    const repairs = run.unnamedSpeakerRepairs ?? [];
    if (repairs.length > 0) {
      const { locations, unplaced } = placeAll(index, repairs.map((r) => r.beatId));
      items.push({ kind: "unnamedSpeaker", severity: "warning", locations, unplaced });
    }
    if (gaps.length > 0) {
      items.push({
        kind: "newNames",
        severity: "warning",
        names: gaps.map((gap) => {
          const locations = nameLocations(index, gap);
          const first = locations[0] ? index.beats.get(locations[0].beatId) : undefined;
          return { gap, locations, context: first?.text ?? "" };
        }),
      });
    }
  }

  // #1093 D7: a blocked run's reason shows in the document area's panel, not as notes here.
  const stopped = blockedReason(run)?.step;
  if (stopped !== "story")
    for (const issue of run.storyIssues) items.push({ kind: "storyNote", severity: "info", issue, location: issueLocation(index, issue) });
  if (stopped !== "script")
    for (const issue of run.scriptIssues) items.push({ kind: "scriptNote", severity: "info", issue, location: issueLocation(index, issue) });
  return items;
}

/** The summary's numbers. `sourceChecks`: the warn-only story checks the panel lists (warnings, folded notes). */
export function reviewCounts(items: ReviewItem[], sourceChecks: { warnings: number; notes: number } = { warnings: 0, notes: 0 }): ReviewCounts {
  return {
    blocking: items.filter((i) => i.severity === "blocking").length,
    review: items.filter((i) => i.severity === "warning").length + sourceChecks.warnings,
    notes: items.filter((i) => i.severity === "info").length + sourceChecks.notes,
  };
}

/** The blocking items' first lines, for the approval panel's "go to" links. */
export function blockingItems(items: ReviewItem[]): ReviewItem[] {
  return items.filter((i) => i.severity === "blocking");
}
