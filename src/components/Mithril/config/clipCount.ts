/**
 * 총 컷 갯수 — the exact number of storyboard clips a run produces, regardless of
 * accumulated duration.
 *
 * The control is surfaced twice on purpose (#594): once on Story Adaptation as
 * part of 생성 구성, and again on the Storyboard stage that actually consumes it.
 * Both read and write the same `PipelineSettings.totalCutCount`, so the limits
 * and option list have to live here rather than in either component.
 */

export const CLIP_COUNT_MIN = 20;
export const CLIP_COUNT_STEP = 10;

export function getClipCountLimits(projectType: string): { default: number; max: number } {
  const isWebnovelTrailer = projectType === "webnovel-trailer" || projectType === "webnovel-trailer-nsfw";
  return isWebnovelTrailer ? { default: 20, max: 40 } : { default: 70, max: 80 };
}

/** Selectable values, CLIP_COUNT_MIN..max in CLIP_COUNT_STEP increments. */
export function getClipCountOptions(max: number): number[] {
  const options: number[] = [];
  for (let v = CLIP_COUNT_MIN; v <= max; v += CLIP_COUNT_STEP) options.push(v);
  return options;
}

/**
 * The value to show given what is persisted. A stored value outside this
 * project type's range (e.g. carried over from a trailer project) falls back to
 * the default rather than rendering an option the select doesn't contain.
 */
export function resolveClipCount(stored: number | undefined, projectType: string): number {
  const { default: fallback, max } = getClipCountLimits(projectType);
  if (!stored) return fallback;
  if (stored < CLIP_COUNT_MIN || stored > max) return fallback;
  if ((stored - CLIP_COUNT_MIN) % CLIP_COUNT_STEP !== 0) return fallback;
  return stored;
}
