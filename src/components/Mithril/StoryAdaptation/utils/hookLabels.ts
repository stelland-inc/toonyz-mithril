import type { AdaptedScene } from "../../services/firestore/types";

/** #945: pure checks over a part's `hookType` labels. Warn-only; nothing here edits a scene. */

type HookType = AdaptedScene["hookType"];

export interface HookLabelWarnings {
  /** More than one scene is labelled `opening_hook`. */
  multiple: boolean;
  /** Indices of `opening_hook` scenes that are not scene 1. */
  misplaced: number[];
}

export function findHookWarnings(scenes: AdaptedScene[]): HookLabelWarnings {
  const hookIndices = scenes.flatMap((s, i) => (s.hookType === "opening_hook" ? [i] : []));
  return {
    multiple: hookIndices.length > 1,
    misplaced: hookIndices.filter((i) => i !== 0),
  };
}

export interface HookHint {
  /** `set`: this scene is now first; `unset`: this opening hook is no longer first. */
  kind: "set" | "unset";
  suggested: HookType;
}

/** The label the PD is offered when an opening hook is moved off position 1. */
const UNSET_SUGGESTION: HookType = "escalation";

/**
 * Hints after a scene move. `touchedUids` are the scenes a move put at, or took from,
 * position 1; only those can be hinted, so a PD who never touches the order sees none.
 * A hint disappears by itself once the label already matches the position.
 */
export function buildHookHints(
  scenes: AdaptedScene[],
  touchedUids: ReadonlySet<string>,
): Map<string, HookHint> {
  const hints = new Map<string, HookHint>();
  scenes.forEach((scene, index) => {
    if (!scene.sceneUid || !touchedUids.has(scene.sceneUid)) return;
    if (index === 0 && scene.hookType !== "opening_hook") {
      hints.set(scene.sceneUid, { kind: "set", suggested: "opening_hook" });
    } else if (index > 0 && scene.hookType === "opening_hook") {
      hints.set(scene.sceneUid, { kind: "unset", suggested: UNSET_SUGGESTION });
    }
  });
  return hints;
}

/** Scene uids a move from `fromIndex` to `toIndex` puts at, or takes from, position 1. */
export function scenesTouchingFirstSlot(
  before: AdaptedScene[],
  fromIndex: number,
  toIndex: number,
): string[] {
  if (fromIndex === toIndex || (fromIndex !== 0 && toIndex !== 0)) return [];
  // Moving to the front displaces the old first scene; moving off the front promotes the second.
  const other = fromIndex === 0 ? before[1] : before[0];
  return [before[fromIndex]?.sceneUid, other?.sceneUid].filter((uid): uid is string => Boolean(uid));
}
