/**
 * Build-time gate for the hard-scene badge and summary in video-gen (#971). Next inlines
 * `NEXT_PUBLIC_*` only for literal `process.env.NAME` reads, so the flag is read by name.
 * OFF (default): no badge, no summary, no hashing; the stage is unchanged.
 */
export function isHardSceneFlagsEnabled(): boolean {
  return process.env.NEXT_PUBLIC_USE_HARD_SCENE_FLAGS === 'true';
}
