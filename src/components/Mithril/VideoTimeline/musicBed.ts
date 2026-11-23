import type { TimelineClip } from "./mockClips";

/** Preview level of the bed: volume only, no ducking (#1044 D8). The export mixes the real bed. */
export const PREVIEW_BED_VOLUME = 0.5;

/** The bed's element volume while `clip` is under the playhead: 0 on a muted clip. */
export function previewBedVolume(clip: TimelineClip | undefined): number {
  return clip?.musicMuted ? 0 : PREVIEW_BED_VOLUME;
}
