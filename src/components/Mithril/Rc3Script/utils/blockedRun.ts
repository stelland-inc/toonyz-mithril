import type { Rc3Issue, Rc3Run } from "../../services/firestore/types";

/**
 * #1093: why a blocked run wrote no script, and which model call stopped.
 * - `story`: the story reading (prompt 01) answered `blocked`; it writes no `storyPack` (spec fact 1).
 * - `script`: the script writer (prompt 02) answered `blocked` after a story reading (spec fact 2).
 * Which list holds issues cannot tell them apart: 01 may answer `review` with notes and still let 02 run (spec fact 3).
 */
export interface BlockedReason {
  step: "story" | "script";
  /** The stopped step's issues: the reason, in the model's words. */
  issues: Rc3Issue[];
  /** What the story reading recorded it could not tell (free text). Empty for `story`. */
  unknowns: string[];
}

/** `null` unless the run is blocked and has no script views (spec D1). */
export function blockedReason(
  run: Pick<Rc3Run, "status" | "views" | "storyPack" | "storyIssues" | "scriptIssues">
): BlockedReason | null {
  if (run.status !== "blocked" || run.views) return null;
  if (!run.storyPack) return { step: "story", issues: run.storyIssues, unknowns: [] };
  const raw = run.storyPack.unknowns;
  const unknowns = Array.isArray(raw)
    ? raw.flatMap((u) => (typeof u === "string" && u.trim() ? [u.trim()] : []))
    : [];
  return { step: "script", issues: run.scriptIssues, unknowns };
}
