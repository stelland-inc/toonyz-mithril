import type { TranslationKey } from "@/lib/i18n";
import { toWorkGenreId } from "../config/workGenres";
import type { IdConverterStep, UploadType } from "../services/firestore/types";

/**
 * The one rule for "can the project leave Story setup". The stage rail and the Previous/Next
 * buttons both read it (through MithrilContext), so they can never disagree again. It is computed
 * from saved data only (the IdConverter doc, the story split, the saved pipeline settings), never
 * from a mounted component's local state.
 */
export type StorySetupBlock =
  | "loading"
  | "no_story"
  | "preparing"
  | "chapters_stale"
  | "settings_saving"
  | "settings_save_failed"
  | "settings_missing"
  | "split_running"
  | "split_missing";

/**
 * Audit F8: where Story setup's settings save stands. Only an RC3 Story setup reports it (MithrilContext keeps it
 * at "idle" for the old workflow), so the old workflow's gate is unchanged.
 * - `saving`: a change is waiting to be written or being written.
 * - `failed`: a write failed; the change was undone and the producer has not yet chosen to retry or keep the saved value.
 */
export type StorySetupSaveState = "idle" | "saving" | "failed";

export interface StorySetupFacts {
  /** The IdConverter doc has been read at least once. */
  loaded: boolean;
  /** An applied story exists (a file name or a text file on the IdConverter doc). */
  hasStory: boolean;
  /** `idConverter/data.currentStep`, or null when there is no doc. */
  step: IdConverterStep | null;
  uploadType: UploadType;
  splitPartCount: number;
  splitRunning: boolean;
  /** Saved `settings/pipeline` values. */
  targetDuration?: string;
  genreHint?: string;
  /** Audit F8 (RC3 only): absent means idle. */
  saveState?: StorySetupSaveState;
  /** #1035: Single Chapter files changed since 작품분석 ran; absent means not stale. */
  chaptersStale?: boolean;
}

export function storySetupBlock(facts: StorySetupFacts): StorySetupBlock | null {
  if (!facts.loaded) return "loading";
  if (!facts.hasStory) return "no_story";
  if (facts.step !== "completed") return "preparing";
  if (facts.chaptersStale) return "chapters_stale";
  if (facts.saveState === "failed") return "settings_save_failed";
  if (facts.saveState === "saving") return "settings_saving";
  if (!facts.targetDuration || toWorkGenreId(facts.genreHint) === null) return "settings_missing";
  if (facts.uploadType !== "chapter") {
    if (facts.splitRunning) return "split_running";
    if (facts.splitPartCount === 0) return "split_missing";
  }
  return null;
}

/** Copy for each block, shown next to the disabled Next button and on locked rail steps. */
export const STORY_SETUP_BLOCK_KEYS: Record<StorySetupBlock, TranslationKey> = {
  loading: "story_setup_block_loading",
  no_story: "story_setup_block_no_story",
  preparing: "story_setup_block_preparing",
  chapters_stale: "story_setup_block_chapters_stale",
  settings_saving: "story_setup_block_settings_saving",
  settings_save_failed: "story_setup_block_settings_save_failed",
  settings_missing: "story_setup_block_settings_missing",
  split_running: "story_setup_block_split_running",
  split_missing: "story_setup_block_split_missing",
};

/**
 * Whether a stage is locked by Story setup.
 *
 * - Stages up to and including Story setup are never locked, so finished steps can always be revisited.
 * - With no story at all, every later stage is locked wherever the user is: nothing after Story
 *   setup can work without one.
 * - Any other block locks later stages only while the user is on Story setup (or before it). A user
 *   already working on a later stage of an older project is not trapped by, say, a genre that was
 *   never saved; Story setup still shows what is missing.
 */
export function isStageLockedBySetup(opts: {
  stageIds: readonly number[];
  setupStageId: number | null;
  currentStage: number;
  targetStage: number;
  block: StorySetupBlock | null;
}): boolean {
  const { stageIds, setupStageId, currentStage, targetStage, block } = opts;
  if (setupStageId === null || block === null) return false;
  const setupIndex = stageIds.indexOf(setupStageId);
  const targetIndex = stageIds.indexOf(targetStage);
  if (setupIndex === -1 || targetIndex === -1 || targetIndex <= setupIndex) return false;
  if (block === "no_story") return true;
  const currentIndex = stageIds.indexOf(currentStage);
  return currentIndex !== -1 && currentIndex <= setupIndex;
}
