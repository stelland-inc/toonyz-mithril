"use client";

import { Reorder } from "framer-motion";
import type { TimelineClip } from "./mockClips";
import ClipItem from "./ClipItem";

export const BASE_PIXELS_PER_SECOND = 40;
export const MIN_ZOOM = 0.25;
export const MAX_ZOOM = 4;

interface TimelineTrackProps {
  clips: TimelineClip[];
  /** Each clip's start offset on the global timeline (from useTimelinePlayback). */
  offsets: number[];
  playheadSec: number;
  totalDuration: number;
  zoomLevel: number;
  onReorder: (next: TimelineClip[]) => void;
  onReorderCommit: () => void;
  onTrimChange: (clipId: string, next: { trimIn: number; trimOut: number }) => void;
  onRateChange?: (clipId: string, rate: number) => void;
  onDuplicate: (clipId: string) => void;
  onVolumeChange: (clipId: string, volume: number) => void;
  onFadeToggle: (clipId: string) => void;
  musicEnabled?: boolean;
  onMusicMuteToggle?: (clipId: string) => void;
  onDelete: (clipId: string) => void;
  canDelete: boolean;
  onSeek: (sec: number) => void;
}

export default function TimelineTrack({
  clips,
  offsets,
  playheadSec,
  totalDuration,
  zoomLevel,
  onReorder,
  onReorderCommit,
  onTrimChange,
  onRateChange,
  onDuplicate,
  onVolumeChange,
  onFadeToggle,
  musicEnabled,
  onMusicMuteToggle,
  onDelete,
  canDelete,
  onSeek,
}: TimelineTrackProps) {
  const pixelsPerSecond = BASE_PIXELS_PER_SECOND * zoomLevel;
  const trackWidth = Math.max(totalDuration * pixelsPerSecond, 1);

  const handleRulerClick = (e: React.MouseEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const x = e.clientX - rect.left;
    onSeek(x / pixelsPerSecond);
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
                style={{ left: i * pixelsPerSecond }}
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
          {clips.map((clip, i) => (
            <ClipItem
              key={clip.id}
              clip={clip}
              pixelsPerSecond={pixelsPerSecond}
              playheadSec={playheadSec}
              clipStartSec={offsets[i] ?? 0}
              onTrimChange={onTrimChange}
              onRateChange={onRateChange}
              onDuplicate={onDuplicate}
              onVolumeChange={onVolumeChange}
              onFadeToggle={onFadeToggle}
              musicEnabled={musicEnabled}
              onMusicMuteToggle={onMusicMuteToggle}
              onDelete={onDelete}
              canDelete={canDelete}
              onReorderCommit={onReorderCommit}
            />
          ))}
        </Reorder.Group>

        {/* Playhead */}
        <div
          className="pointer-events-none absolute top-0 bottom-0 w-px bg-white shadow-[0_0_4px_rgba(255,255,255,0.8)]"
          style={{ left: Math.min(playheadSec, totalDuration) * pixelsPerSecond }}
        />
      </div>
    </div>
  );
}
