"use client";

import { useMemo } from "react";
import type { TimelineClip } from "./mockClips";

export const MIN_CLIP_SEC = 0.5;

// A single ffmpeg `atempo` filter only covers 0.5x-2.0x cleanly (values outside
// that range need chained filters) — the UI and export both stay inside it.
export const MIN_PLAYBACK_RATE = 0.5;
export const MAX_PLAYBACK_RATE = 2;

export function clampTrimIn(candidate: number, trimOut: number) {
  return Math.max(0, Math.min(candidate, trimOut - MIN_CLIP_SEC));
}

export function clampTrimOut(candidate: number, trimIn: number, sourceDuration: number) {
  return Math.max(trimIn + MIN_CLIP_SEC, Math.min(candidate, sourceDuration));
}

export interface ClipLocation {
  clipIndex: number;
  /** Seconds into the clip's source video (i.e. already offset by trimIn). */
  localSec: number;
}

/**
 * Derives the timeline's cumulative geometry from ordered, trimmed clips:
 * where each clip starts on the shared timeline, and how to convert between
 * a global timeline position and a (clip, source-local-time) pair.
 */
export function useTimelinePlayback(clips: TimelineClip[]) {
  return useMemo(() => {
    const rates = clips.map((c) => c.playbackRate ?? 1);
    // Displayed (global-timeline) duration shrinks as rate rises — a clip
    // playing at 2x covers its source span in half the wall-clock time.
    const durations = clips.map((c, i) => Math.max(0, c.trimOut - c.trimIn) / rates[i]);
    const offsets: number[] = [];
    let acc = 0;
    for (const d of durations) {
      offsets.push(acc);
      acc += d;
    }
    const totalDuration = acc;

    function getLocation(globalSec: number): ClipLocation {
      if (clips.length === 0) return { clipIndex: -1, localSec: 0 };
      const clamped = Math.max(0, Math.min(globalSec, totalDuration));
      let idx = offsets.findIndex((offset, i) => {
        const next = i + 1 < offsets.length ? offsets[i + 1] : totalDuration;
        return clamped < next || i === offsets.length - 1;
      });
      if (idx === -1) idx = clips.length - 1;
      const clip = clips[idx];
      // Global seconds spent inside this clip, converted to source-time seconds.
      const withinSource = (clamped - offsets[idx]) * rates[idx];
      return { clipIndex: idx, localSec: clip.trimIn + withinSource };
    }

    function getGlobalTime(clipIndex: number, localSec: number): number {
      const clip = clips[clipIndex];
      if (!clip) return 0;
      const withinSource = Math.max(0, Math.min(localSec - clip.trimIn, clip.trimOut - clip.trimIn));
      return offsets[clipIndex] + withinSource / rates[clipIndex];
    }

    return { durations, offsets, totalDuration, getLocation, getGlobalTime };
  }, [clips]);
}
