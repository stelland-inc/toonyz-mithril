"use client";

import { useMemo } from "react";
import type { TimelineClip } from "./mockClips";

export const MIN_CLIP_SEC = 0.5;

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
    const durations = clips.map((c) => Math.max(0, c.trimOut - c.trimIn));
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
      return { clipIndex: idx, localSec: clip.trimIn + (clamped - offsets[idx]) };
    }

    function getGlobalTime(clipIndex: number, localSec: number): number {
      const clip = clips[clipIndex];
      if (!clip) return 0;
      const withinEffective = Math.max(0, Math.min(localSec - clip.trimIn, clip.trimOut - clip.trimIn));
      return offsets[clipIndex] + withinEffective;
    }

    return { durations, offsets, totalDuration, getLocation, getGlobalTime };
  }, [clips]);
}
