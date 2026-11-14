/**
 * Audit P3.3: Pipeline A frozen (decided 2026-11-15). Mirrors the backend `PIPELINE_A_FROZEN`. While it
 * is on and RC3 is off, the creation picker no longer offers Pipeline A types; with RC3 on, the picker
 * already creates RC3 projects. Existing projects stay readable and exportable.
 */
export const PIPELINE_A_TYPES = [
  "text-to-video",
  "text-to-video-nsfw",
  "text-to-video-anime-bg",
  "text-to-video-nsfw-anime-bg",
  "webnovel-trailer",
  "webnovel-trailer-nsfw",
] as const;

export function isPipelineAFrozen(): boolean {
  return process.env.NEXT_PUBLIC_PIPELINE_A_FROZEN === "true";
}
