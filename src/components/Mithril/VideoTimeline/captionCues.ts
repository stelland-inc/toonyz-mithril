import type { CaptionCue, TimelineClip } from "./mockClips";

/** A cue placed on the clip's output: seconds from the clip's start after trim and rate. */
export interface MappedCue {
  startSec: number;
  endSec: number;
  text: string;
}

/**
 * Map one clip's cues through trim and playback rate (#1017 D10). Cue times are source seconds.
 * A cue fully outside [trimIn, trimOut] is dropped; one cut by the trim is clipped to it. The
 * result is in output seconds, i.e. what the export burns in: (t - trimIn) / rate.
 */
export function mapCaptionCues(clip: Pick<TimelineClip, "captionCues" | "trimIn" | "trimOut" | "playbackRate">): MappedCue[] {
  const rate = clip.playbackRate && clip.playbackRate > 0 ? clip.playbackRate : 1;
  const mapped: MappedCue[] = [];
  for (const cue of clip.captionCues ?? []) {
    const start = Math.max(cue.startSec, clip.trimIn);
    const end = Math.min(cue.endSec, clip.trimOut);
    if (!(end > start) || !cue.text.trim()) continue;
    mapped.push({ startSec: (start - clip.trimIn) / rate, endSec: (end - clip.trimIn) / rate, text: cue.text });
  }
  return mapped;
}

/** The cue showing at `localSec` (source seconds into the clip), or null. Start inclusive, end exclusive. */
export function activeCaptionCue(cues: CaptionCue[], localSec: number): CaptionCue | null {
  return cues.find((cue) => localSec >= cue.startSec && localSec < cue.endSec && cue.text.trim()) ?? null;
}

/**
 * What the preview overlay shows for a clip at `localSec`. A clip with `captionCues` shows its
 * active cue and nothing between cues; any other clip keeps its single `caption` (the A path).
 */
export function captionAt(clip: TimelineClip | undefined, localSec: number): string | null {
  if (!clip) return null;
  if (clip.captionCues) return activeCaptionCue(clip.captionCues, localSec)?.text ?? null;
  return clip.caption ?? null;
}
