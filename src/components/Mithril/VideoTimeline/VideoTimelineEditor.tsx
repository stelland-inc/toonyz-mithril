"use client";

import { useCallback, useEffect, useState } from "react";
import { Undo2, Redo2, ZoomIn, ZoomOut } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { MOCK_CLIPS, type TimelineClip } from "./mockClips";
import { useTimelinePlayback } from "./useTimelinePlayback";
import { useUndoableState } from "./useTimelineHistory";
import PreviewPlayer from "./PreviewPlayer";
import TimelineTrack, { MIN_ZOOM, MAX_ZOOM } from "./TimelineTrack";

interface VideoTimelineEditorProps {
  /** Seed clips (e.g. a project's real generated clips). Defaults to demo mock data. */
  initialClips?: TimelineClip[];
}

function sameClipOrder(a: TimelineClip[], b: TimelineClip[]) {
  return a.length === b.length && a.every((clip, i) => clip.id === b[i].id);
}

export default function VideoTimelineEditor({ initialClips }: VideoTimelineEditorProps) {
  const { t } = useLanguage();
  const {
    state: committedClips,
    commit: commitClips,
    undo,
    redo,
    canUndo,
    canRedo,
  } = useUndoableState<TimelineClip[]>(initialClips ?? MOCK_CLIPS);
  // Reorder drags fire continuously; this holds the live-visible order during
  // the gesture without touching undo history until the drag actually ends.
  const [draftClips, setDraftClips] = useState<TimelineClip[] | null>(null);
  const clips = draftClips ?? committedClips;

  const [playheadSec, setPlayheadSec] = useState(0);
  const [seekVersion, setSeekVersion] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [zoomLevel, setZoomLevel] = useState(1);

  const { totalDuration, offsets, getLocation, getGlobalTime } = useTimelinePlayback(clips);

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
    setDraftClips(next);
    setSeekVersion((v) => v + 1);
  }, []);

  const handleReorderCommit = useCallback(() => {
    setDraftClips((draft) => {
      if (draft && !sameClipOrder(draft, committedClips)) {
        commitClips(draft);
      }
      return null;
    });
  }, [committedClips, commitClips]);

  const handleTrimChange = useCallback(
    (clipId: string, next: { trimIn: number; trimOut: number }) => {
      commitClips(committedClips.map((c) => (c.id === clipId ? { ...c, ...next } : c)));
    },
    [committedClips, commitClips]
  );

  // Undo/redo + zoom keyboard shortcuts.
  useEffect(() => {
    function isTypingTarget(target: EventTarget | null) {
      const el = target as HTMLElement | null;
      return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable);
    }
    function handleKeyDown(e: KeyboardEvent) {
      if (isTypingTarget(e.target) || !(e.metaKey || e.ctrlKey)) return;
      if (e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) redo();
        else undo();
      } else if (e.key.toLowerCase() === "y") {
        e.preventDefault();
        redo();
      } else if (e.key === "=" || e.key === "+") {
        e.preventDefault();
        setZoomLevel((z) => Math.min(MAX_ZOOM, z * 1.25));
      } else if (e.key === "-") {
        e.preventDefault();
        setZoomLevel((z) => Math.max(MIN_ZOOM, z / 1.25));
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [undo, redo]);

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

      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1">
          <button
            onClick={undo}
            disabled={!canUndo}
            title={t("video_timeline_undo")}
            aria-label={t("video_timeline_undo")}
            className="flex h-7 w-7 items-center justify-center rounded-md text-white/50 transition-colors hover:bg-white/10 hover:text-white disabled:cursor-not-allowed disabled:opacity-30 disabled:hover:bg-transparent"
          >
            <Undo2 size={15} />
          </button>
          <button
            onClick={redo}
            disabled={!canRedo}
            title={t("video_timeline_redo")}
            aria-label={t("video_timeline_redo")}
            className="flex h-7 w-7 items-center justify-center rounded-md text-white/50 transition-colors hover:bg-white/10 hover:text-white disabled:cursor-not-allowed disabled:opacity-30 disabled:hover:bg-transparent"
          >
            <Redo2 size={15} />
          </button>
        </div>

        <div className="flex items-center gap-1">
          <button
            onClick={() => setZoomLevel((z) => Math.max(MIN_ZOOM, z / 1.25))}
            title={t("video_timeline_zoom_out")}
            aria-label={t("video_timeline_zoom_out")}
            className="flex h-7 w-7 items-center justify-center rounded-md text-white/50 transition-colors hover:bg-white/10 hover:text-white"
          >
            <ZoomOut size={15} />
          </button>
          <span className="w-10 text-center text-[11px] text-white/40">{Math.round(zoomLevel * 100)}%</span>
          <button
            onClick={() => setZoomLevel((z) => Math.min(MAX_ZOOM, z * 1.25))}
            title={t("video_timeline_zoom_in")}
            aria-label={t("video_timeline_zoom_in")}
            className="flex h-7 w-7 items-center justify-center rounded-md text-white/50 transition-colors hover:bg-white/10 hover:text-white"
          >
            <ZoomIn size={15} />
          </button>
        </div>
      </div>

      <TimelineTrack
        clips={clips}
        offsets={offsets}
        playheadSec={playheadSec}
        totalDuration={totalDuration}
        zoomLevel={zoomLevel}
        onReorder={handleReorder}
        onReorderCommit={handleReorderCommit}
        onTrimChange={handleTrimChange}
        onSeek={seekTo}
      />
    </div>
  );
}
