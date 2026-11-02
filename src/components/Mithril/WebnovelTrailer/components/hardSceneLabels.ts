import type { TranslationKey } from "@/lib/i18n";
import type { HardSceneCode, HardSceneWithheldReason } from "../../services/firestore/types";
import type { HardSceneState } from "../utils/hardSceneLookup";

/** The four badge states the PD sees (#971): level 2, level 1, level 0, and "not assessed" (withheld, stale or none). */
export type HardSceneBucket = "priority" | "caution" | "clear" | "unassessed";

export const HARD_SCENE_BUCKETS: readonly HardSceneBucket[] = ["priority", "caution", "clear", "unassessed"];

export const HARD_SCENE_BUCKET_LABEL_KEYS: Record<HardSceneBucket, TranslationKey> = {
  priority: "hard_scene_state_priority",
  caution: "hard_scene_state_caution",
  clear: "hard_scene_state_clear",
  unassessed: "hard_scene_state_unassessed",
};

export const HARD_SCENE_CODE_LABEL_KEYS: Record<HardSceneCode, TranslationKey> = {
  A2: "hard_scene_code_a2",
  A1: "hard_scene_code_a1",
  B: "hard_scene_code_b",
  C: "hard_scene_code_c",
  E: "hard_scene_code_e",
  F: "hard_scene_code_f",
};

export const HARD_SCENE_REASON_KEYS: Record<HardSceneWithheldReason, TranslationKey> = {
  no_text: "hard_scene_reason_no_text",
  call_failed: "hard_scene_reason_failed",
  invalid_response: "hard_scene_reason_failed",
  blocked: "hard_scene_reason_blocked",
  unbacked_evidence: "hard_scene_reason_unsure",
  needs_review: "hard_scene_reason_unsure",
  code_conflict: "hard_scene_reason_unsure",
  no_location_path: "hard_scene_reason_unsure",
};

export function hardSceneBucket(state: HardSceneState): HardSceneBucket {
  if (state.state !== "assessed") return "unassessed";
  return state.level === 2 ? "priority" : state.level === 1 ? "caution" : "clear";
}
