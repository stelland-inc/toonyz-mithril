"use client";

import { Reorder } from "framer-motion";
import type { TimelineClip } from "./mockClips";
import ClipItem from "./ClipItem";

export const PIXELS_PER_SECOND = 40;

interface TimelineTrackProps {
  clips: TimelineClip[];
  playheadSec: number;
  totalDuration: number;
  onReorder: (next: TimelineClip[]) => void;
  onTrimChange: (clipId: string, next: { trimIn: number; trimOut: number }) => void;
  onSeek: (sec: number) => void;
}

export default function TimelineTrack({
  clips,
  playheadSec,
  totalDuration,
  onReorder,
  onTrimChange,
  onSeek,
}: TimelineTrackProps) {
  const trackWidth = Math.max(totalDuration * PIXELS_PER_SECOND, 1);

  const handleRulerClick = (e: React.MouseEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const x = e.clientX - rect.left;
    onSeek(x / PIXELS_PER_SECOND);
  };

  return (
    <div className="overflow-x-auto rounded-lg border border-white/10 bg-white/[0.03] p-4">
      <div className="relative" style={{ width: trackWidth }}>
        {/* Ruler */}
        <div onClick={handleRulerClick} className="relative h-5 cursor-pointer rounded-t bg-white/5">
          {Array.from({ length: Math.ceil(totalDuration) + 1 }).map((_, i) =>
            i % 5 === 0 ? (
              <span
                key={i}
                className="absolute top-0.5 text-[10px] text-white/30"
                style={{ left: i * PIXELS_PER_SECOND }}
              >
                {i}s
              </span>
            ) : null
          )}
        </div>

        {/* Clip track */}
        <Reorder.Group
          axis="x"
          values={clips}
          onReorder={onReorder}
          className="flex list-none gap-1 pt-1"
        >
          {clips.map((clip) => (
            <ClipItem key={clip.id} clip={clip} pixelsPerSecond={PIXELS_PER_SECOND} onTrimChange={onTrimChange} />
          ))}
        </Reorder.Group>

        {/* Playhead */}
        <div
          className="pointer-events-none absolute top-0 bottom-0 w-px bg-white shadow-[0_0_4px_rgba(255,255,255,0.8)]"
          style={{ left: Math.min(playheadSec, totalDuration) * PIXELS_PER_SECOND }}
        />
      </div>
    </div>
  );
}
