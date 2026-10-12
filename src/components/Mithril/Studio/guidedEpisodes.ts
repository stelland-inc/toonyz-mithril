import { GUIDED_PART_INDEX } from "./guidedConfig";

/**
 * Pure helpers for the guided multi-episode run (see hooks/useGuidedEpisodes.ts).
 *
 * The guided pipeline's first episode (part GUIDED_PART_INDEX) runs through the
 * existing step chain; every later episode only needs story adaptation +
 * storyboard, run strictly one after another.
 */

/** Same ceiling as the quickstart episode input (and CreateProjectPage). */
export const MAX_GUIDED_EPISODES = 50;

export type EpisodeStage = "adaptation" | "storyboard";

export interface EpisodeCursor {
  partIndex: number;
  stage: EpisodeStage;
}

/** Normalizes a user-entered episode count to an integer in 1..MAX_GUIDED_EPISODES. */
export function clampEpisodeCount(value: unknown): number {
  const n = typeof value === "number" ? value : parseInt(String(value), 10);
  if (!Number.isFinite(n)) return 1;
  return Math.max(1, Math.min(MAX_GUIDED_EPISODES, Math.floor(n)));
}

/**
 * Part indices that still need a run AFTER the first episode, in order.
 * `totalParts` is the number of parts the story splitter actually produced —
 * that, not the requested count, is the truth (the splitter may return fewer).
 * Single-episode projects yield an empty list, so nothing extra ever runs.
 */
export function buildEpisodeRunOrder(totalParts: number): number[] {
  const total = Number.isFinite(totalParts) ? Math.min(Math.floor(totalParts), MAX_GUIDED_EPISODES) : 1;
  const order: number[] = [];
  for (let i = GUIDED_PART_INDEX + 1; i < total; i++) order.push(i);
  return order;
}

/**
 * The step after `cursor` in the sequence adaptation -> storyboard -> next episode.
 * `adaptationOnly` drops the storyboard step (#930): each episode's storyboard then waits
 * for its plan to be approved on stage 35, so the run goes adaptation -> next adaptation.
 */
export function nextEpisodeCursor(
  order: number[],
  cursor: EpisodeCursor,
  adaptationOnly = false
): EpisodeCursor | null {
  if (cursor.stage === "adaptation" && !adaptationOnly) {
    return { partIndex: cursor.partIndex, stage: "storyboard" };
  }
  const at = order.indexOf(cursor.partIndex);
  const nextPart = at >= 0 ? order[at + 1] : undefined;
  return nextPart === undefined ? null : { partIndex: nextPart, stage: "adaptation" };
}

/** 1-based episode number shown to the user for a part index. */
export function episodeNumber(partIndex: number): number {
  return partIndex + 1;
}
