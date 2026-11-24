"use client";

import { useCallback, useEffect, useState } from "react";
import { Undo2, Redo2, ZoomIn, ZoomOut, Scissors } from "lucide-react";
import { DEFAULT_FADE_SEC } from "@/utils/video/exportSpec";
import { useLanguage } from "@/contexts/LanguageContext";
import { MOCK_CLIPS, type TimelineClip } from "./mockClips";
import { useTimelinePlayback, MIN_CLIP_SEC } from "./useTimelinePlayback";
import { useUndoableState } from "./useTimelineHistory";
import PreviewPlayer from "./PreviewPlayer";
import { captionAt } from "./captionCues";
import TimelineTrack, { MIN_ZOOM, MAX_ZOOM } from "./TimelineTrack";

interface VideoTimelineEditorProps {
  /** Seed clips (e.g. a project's real generated clips). Defaults to demo mock data. */
  initialClips?: TimelineClip[];
  /** Fires with the committed clip list (order + trim) after every edit, so a
   *  parent (e.g. the Export button) can read what the user actually did here
   *  instead of re-deriving order from the database. */
  onClipsChange?: (clips: TimelineClip[]) => void;
  /** Whether to show each clip's caption in the preview overlay. Default true. */
  captionsEnabled?: boolean;
  /** Audit P1.5: no speed control; every clip plays at 1x (the plan fits the target instead). */
  speedLocked?: boolean;
  /** Music is on (#1044): shows each clip's bed switch. Default false: the editor is unchanged. */
  musicEnabled?: boolean;
  /** The picked track's audio, played under the preview (volume only, no ducking). */
  musicUrl?: string | null;
}

function sameClipOrder(a: TimelineClip[], b: TimelineClip[]) {
  return a.length === b.length && a.every((clip, i) => clip.id === b[i].id);
}

export default function VideoTimelineEditor({
  initialClips,
  onClipsChange,
  captionsEnabled = true,
  speedLocked = false,
  musicEnabled = false,
  musicUrl = null,
}: VideoTimelineEditorProps) {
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

  // Report the committed (non-draft) state on every edit — reorder-commit and
  // trim-change both go through `commitClips`, so this single effect covers
  // both without needing to touch either handler.
  useEffect(() => {
    onClipsChange?.(committedClips);
  }, [committedClips, onClipsChange]);

  const [playheadSec, setPlayheadSec] = useState(0);
  const [seekVersion, setSeekVersion] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [zoomLevel, setZoomLevel] = useState(1);

  const { totalDuration, offsets, getLocation, getGlobalTime } = useTimelinePlayback(clips);

  const captionLocation = getLocation(playheadSec);
  const currentCaption = captionsEnabled
    ? captionAt(clips[captionLocation.clipIndex], captionLocation.localSec)
    : null;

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

  const handleRateChange = useCallback(
    (clipId: string, rate: number) => {
      commitClips(committedClips.map((c) => (c.id === clipId ? { ...c, playbackRate: rate } : c)));
    },
    [committedClips, commitClips]
  );

  const handleVolumeChange = useCallback(
    (clipId: string, volume: number) => {
      commitClips(committedClips.map((c) => (c.id === clipId ? { ...c, volume } : c)));
    },
    [committedClips, commitClips]
  );

  // One-click fade: both ends at once, or both off.
  const handleFadeToggle = useCallback(
    (clipId: string) => {
      commitClips(
        committedClips.map((c) => {
          if (c.id !== clipId) return c;
          const on = (c.fadeIn ?? 0) > 0 || (c.fadeOut ?? 0) > 0;
          return { ...c, fadeIn: on ? 0 : DEFAULT_FADE_SEC, fadeOut: on ? 0 : DEFAULT_FADE_SEC };
        })
      );
    },
    [committedClips, commitClips]
  );

  const handleMusicMuteToggle = useCallback(
    (clipId: string) => {
      commitClips(committedClips.map((c) => (c.id === clipId ? { ...c, musicMuted: !c.musicMuted } : c)));
    },
    [committedClips, commitClips]
  );

  // The last remaining clip can't be removed: an empty timeline has nothing to export.
  const handleDelete = useCallback(
    (clipId: string) => {
      if (committedClips.length <= 1) return;
      commitClips(committedClips.filter((c) => c.id !== clipId));
    },
    [committedClips, commitClips]
  );

  // Inserts a copy of the given clip right after itself. The suffix carries a
  // timestamp so repeated duplicates of the same clip never collide — the
  // export route strips anything from `#` onward before matching back to the
  // source Firestore doc (same convention as split's `#a`/`#b`).
  const handleDuplicate = useCallback(
    (clipId: string) => {
      const index = committedClips.findIndex((c) => c.id === clipId);
      if (index < 0) return;
      const original = committedClips[index];
      const copy: TimelineClip = { ...original, id: `${original.id}#copy${Date.now()}` };
      const next = [...committedClips];
      next.splice(index + 1, 0, copy);
      commitClips(next);
    },
    [committedClips, commitClips]
  );

  // Cuts the clip under the playhead into two, at the playhead's position
  // within that clip's own source time. Each half keeps the original clip's id
  // with a `#a`/`#b` suffix (stripped server-side before matching back to the
  // source Firestore doc — see the concat route) since both halves still point
  // at the same underlying video.
  const canSplitAtPlayhead = (() => {
    const { clipIndex, localSec } = getLocation(playheadSec);
    if (clipIndex < 0) return false;
    const clip = committedClips[clipIndex];
    if (!clip) return false;
    return localSec > clip.trimIn + MIN_CLIP_SEC && localSec < clip.trimOut - MIN_CLIP_SEC;
  })();

  const handleSplitAtPlayhead = useCallback(() => {
    const { clipIndex, localSec } = getLocation(playheadSec);
    if (clipIndex < 0) return;
    const clip = committedClips[clipIndex];
    if (!clip) return;
    if (!(localSec > clip.trimIn + MIN_CLIP_SEC && localSec < clip.trimOut - MIN_CLIP_SEC)) return;

    const left: TimelineClip = { ...clip, id: `${clip.id}#a`, trimOut: localSec };
    const right: TimelineClip = { ...clip, id: `${clip.id}#b`, trimIn: localSec };
    const next = [...committedClips];
    next.splice(clipIndex, 1, left, right);
    commitClips(next);
  }, [committedClips, commitClips, getLocation, playheadSec]);

  // Undo/redo + split + zoom keyboard shortcuts.
  useEffect(() => {
    function isTypingTarget(target: EventTarget | null) {
      const el = target as HTMLElement | null;
      return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable);
    }
    function handleKeyDown(e: KeyboardEvent) {
      if (isTypingTarget(e.target)) return;
      if (!(e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        handleSplitAtPlayhead();
        return;
      }
      if (!(e.metaKey || e.ctrlKey)) return;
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
  }, [undo, redo, handleSplitAtPlayhead]);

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
        caption={currentCaption}
        musicUrl={musicEnabled ? musicUrl : null}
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
          <span className="mx-1 h-4 w-px bg-white/10" />
          <button
            onClick={handleSplitAtPlayhead}
            disabled={!canSplitAtPlayhead}
            title={t("video_timeline_split")}
            aria-label={t("video_timeline_split")}
            className="flex h-7 w-7 items-center justify-center rounded-md text-white/50 transition-colors hover:bg-white/10 hover:text-white disabled:cursor-not-allowed disabled:opacity-30 disabled:hover:bg-transparent"
          >
            <Scissors size={15} />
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
        onRateChange={speedLocked ? undefined : handleRateChange}
        onDuplicate={handleDuplicate}
        onVolumeChange={handleVolumeChange}
        onFadeToggle={handleFadeToggle}
        musicEnabled={musicEnabled}
        onMusicMuteToggle={handleMusicMuteToggle}
        onDelete={handleDelete}
        canDelete={committedClips.length > 1}
        onSeek={seekTo}
      />
    </div>
  );
}
