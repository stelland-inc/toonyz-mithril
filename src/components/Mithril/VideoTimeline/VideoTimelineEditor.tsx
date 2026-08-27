"use client";

import { useCallback, useEffect, useState } from "react";
import { MOCK_CLIPS, type TimelineClip } from "./mockClips";
import { useTimelinePlayback } from "./useTimelinePlayback";
import PreviewPlayer from "./PreviewPlayer";
import TimelineTrack from "./TimelineTrack";

interface VideoTimelineEditorProps {
  /** Seed clips (e.g. a project's real generated clips). Defaults to demo mock data. */
  initialClips?: TimelineClip[];
}

export default function VideoTimelineEditor({ initialClips }: VideoTimelineEditorProps) {
  const [clips, setClips] = useState<TimelineClip[]>(initialClips ?? MOCK_CLIPS);
  const [playheadSec, setPlayheadSec] = useState(0);
  const [seekVersion, setSeekVersion] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);

  const { totalDuration, getLocation, getGlobalTime } = useTimelinePlayback(clips);

  // If a trim edit shrinks the timeline past the current playhead, clamp and resync.
  useEffect(() => {
    setPlayheadSec((prev) => {
      if (prev > totalDuration) {
        setSeekVersion((v) => v + 1);
        return totalDuration;
      }
      return prev;
    });
  }, [totalDuration]);

  const seekTo = useCallback(
    (sec: number) => {
      setPlayheadSec(Math.max(0, Math.min(sec, totalDuration)));
      setSeekVersion((v) => v + 1);
    },
    [totalDuration]
  );

  const handleTimeUpdate = useCallback((sec: number) => {
    setPlayheadSec(sec);
  }, []);

  const handleReorder = useCallback((next: TimelineClip[]) => {
    setClips(next);
    setSeekVersion((v) => v + 1);
  }, []);

  const handleTrimChange = useCallback((clipId: string, next: { trimIn: number; trimOut: number }) => {
    setClips((prev) => prev.map((c) => (c.id === clipId ? { ...c, ...next } : c)));
  }, []);

  return (
    <div className="flex flex-col gap-6">
      <PreviewPlayer
        clips={clips}
        playheadSec={playheadSec}
        seekVersion={seekVersion}
        isPlaying={isPlaying}
        totalDuration={totalDuration}
        getLocation={getLocation}
        getGlobalTime={getGlobalTime}
        onTimeUpdate={handleTimeUpdate}
        onTogglePlay={() => setIsPlaying((p) => !p)}
        onReachEnd={() => setIsPlaying(false)}
      />
      <TimelineTrack
        clips={clips}
        playheadSec={playheadSec}
        totalDuration={totalDuration}
        onReorder={handleReorder}
        onTrimChange={handleTrimChange}
        onSeek={seekTo}
      />
    </div>
  );
}
