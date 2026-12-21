"use client";

import { useEffect, useRef, useState } from "react";
import { Play, Pause } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { TimelineClip } from "./mockClips";
import type { ClipLocation } from "./useTimelinePlayback";
import { previewBedVolume } from "./musicBed";

interface PreviewPlayerProps {
  clips: TimelineClip[];
  playheadSec: number;
  /** Bumped whenever the parent wants us to hard-seek (ruler click, reorder, mount). */
  seekVersion: number;
  isPlaying: boolean;
  totalDuration: number;
  getLocation: (sec: number) => ClipLocation;
  getGlobalTime: (clipIndex: number, localSec: number) => number;
  onTimeUpdate: (sec: number) => void;
  onTogglePlay: () => void;
  onReachEnd: () => void;
  /** Caption text for the clip currently under the playhead, or null to hide. */
  caption?: string | null;
  /** The music bed (#1044 D8): played under the clips, synced to the playhead, volume only. */
  musicUrl?: string | null;
}

function formatTime(sec: number) {
  const s = Math.max(0, Math.floor(sec));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${r.toString().padStart(2, "0")}`;
}

/**
 * Plays clips back-to-back using two stacked <video> elements: the active one
 * plus a preloaded "next" one, swapped at trim boundaries so cuts don't stall
 * on a network fetch. Manual seeks (seekVersion) resync both slots; natural
 * playback advances via each element's own timeupdate event.
 */
export default function PreviewPlayer({
  clips,
  playheadSec,
  seekVersion,
  isPlaying,
  totalDuration,
  getLocation,
  getGlobalTime,
  onTimeUpdate,
  onTogglePlay,
  onReachEnd,
  caption,
  musicUrl = null,
}: PreviewPlayerProps) {
  const { t } = useLanguage();
  const bedRef = useRef<HTMLAudioElement | null>(null);
  const videoRefA = useRef<HTMLVideoElement | null>(null);
  const videoRefB = useRef<HTMLVideoElement | null>(null);
  const videoRefs = [videoRefA, videoRefB] as const;

  const clipIndexForSlotRef = useRef<[number | null, number | null]>([null, null]);
  const activeClipIndexRef = useRef(0);
  const activeSlotRef = useRef<0 | 1>(0);
  const playheadRef = useRef(playheadSec);
  const [, bumpRender] = useState(0);

  useEffect(() => {
    playheadRef.current = playheadSec;
  }, [playheadSec]);

  // The bed follows the playhead: seeks and the play state re-sync it; between seeks it plays
  // on its own clock (a small drift is fine for a volume-only preview).
  const bedClipIndex = getLocation(playheadSec).clipIndex;
  const bedVolume = previewBedVolume(clips[bedClipIndex]);
  useEffect(() => {
    const el = bedRef.current;
    if (!el || !musicUrl) return;
    el.volume = bedVolume;
  }, [bedVolume, musicUrl]);
  useEffect(() => {
    const el = bedRef.current;
    if (!el || !musicUrl) return;
    try {
      el.currentTime = playheadRef.current;
    } catch {
      /* metadata not loaded yet; the element starts from 0 */
    }
  }, [seekVersion, musicUrl]);
  useEffect(() => {
    const el = bedRef.current;
    if (!el || !musicUrl) return;
    if (isPlaying) el.play().catch(() => {});
    else el.pause();
  }, [isPlaying, musicUrl]);

  function setActiveSlot(slot: 0 | 1) {
    activeSlotRef.current = slot;
    bumpRender((t) => t + 1);
  }

  function loadClipIntoSlot(slot: 0 | 1, clipIndex: number, seekTo: number) {
    const clip = clips[clipIndex];
    const el = videoRefs[slot].current;
    if (!clip || !el) return;
    if (clipIndexForSlotRef.current[slot] !== clipIndex) {
      el.src = clip.s3ClipUrl;
      clipIndexForSlotRef.current[slot] = clipIndex;
    }
    el.playbackRate = clip.playbackRate ?? 1;
    // Browsers cap element volume at 1; the export applies the full 0-2 gain.
    el.volume = Math.min(1, Math.max(0, clip.volume ?? 1));
    const applySeek = () => {
      el.currentTime = seekTo;
    };
    if (el.readyState >= 1) applySeek();
    else el.addEventListener("loadedmetadata", applySeek, { once: true });
  }

  // Explicit seeks: ruler click/drag, reorder, initial mount.
  useEffect(() => {
    if (clips.length === 0) return;
    const { clipIndex, localSec } = getLocation(playheadRef.current);
    if (clipIndex < 0) return;

    const slot = activeSlotRef.current;
    activeClipIndexRef.current = clipIndex;
    loadClipIntoSlot(slot, clipIndex, localSec);

    const nextSlot: 0 | 1 = slot === 0 ? 1 : 0;
    const nextClipIndex = clipIndex + 1;
    if (nextClipIndex < clips.length) {
      loadClipIntoSlot(nextSlot, nextClipIndex, clips[nextClipIndex].trimIn);
    }

    if (isPlaying) videoRefs[slot].current?.play().catch(() => {});
    else videoRefs[slot].current?.pause();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seekVersion, clips]);

  // Play/pause toggle acts on whichever slot is currently active.
  useEffect(() => {
    const el = videoRefs[activeSlotRef.current].current;
    if (!el) return;
    if (isPlaying) el.play().catch(() => {});
    else el.pause();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isPlaying]);

  function handleTimeUpdate(slot: 0 | 1) {
    return () => {
      if (slot !== activeSlotRef.current) return;
      const el = videoRefs[slot].current;
      const clipIndex = activeClipIndexRef.current;
      const clip = clips[clipIndex];
      if (!el || !clip) return;

      if (el.currentTime >= clip.trimOut - 0.03) {
        el.pause();
        const nextClipIndex = clipIndex + 1;
        if (nextClipIndex >= clips.length) {
          onTimeUpdate(getGlobalTime(clipIndex, clip.trimOut));
          onReachEnd();
          return;
        }
        const nextSlot: 0 | 1 = slot === 0 ? 1 : 0;
        const nextClip = clips[nextClipIndex];
        const nextEl = videoRefs[nextSlot].current;
        activeClipIndexRef.current = nextClipIndex;
        if (nextEl) {
          nextEl.currentTime = nextClip.trimIn;
          if (isPlaying) nextEl.play().catch(() => {});
        }
        setActiveSlot(nextSlot);

        const afterNextIndex = nextClipIndex + 1;
        if (afterNextIndex < clips.length) {
          loadClipIntoSlot(slot, afterNextIndex, clips[afterNextIndex].trimIn);
        }
        onTimeUpdate(getGlobalTime(nextClipIndex, nextClip.trimIn));
        return;
      }

      onTimeUpdate(getGlobalTime(clipIndex, el.currentTime));
    };
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="relative aspect-video w-full overflow-hidden rounded-lg border border-white/10 bg-black">
        <video
          ref={videoRefA}
          playsInline
          className={`absolute inset-0 h-full w-full object-contain transition-opacity duration-150 ${
            activeSlotRef.current === 0 ? "z-10 opacity-100" : "pointer-events-none z-0 opacity-0"
          }`}
          onTimeUpdate={handleTimeUpdate(0)}
        />
        <video
          ref={videoRefB}
          playsInline
          className={`absolute inset-0 h-full w-full object-contain transition-opacity duration-150 ${
            activeSlotRef.current === 1 ? "z-10 opacity-100" : "pointer-events-none z-0 opacity-0"
          }`}
          onTimeUpdate={handleTimeUpdate(1)}
        />

        {musicUrl && <audio ref={bedRef} src={musicUrl} preload="auto" />}

        {clips.length === 0 && (
          <div className="absolute inset-0 flex items-center justify-center text-sm text-white/30">
            No clips
          </div>
        )}

        {caption && (
          <div className="pointer-events-none absolute inset-x-0 bottom-4 z-20 flex justify-center px-6">
            <span className="max-w-[90%] rounded-md bg-black/60 px-3 py-1.5 text-center text-sm font-medium text-white shadow-sm">
              {caption}
            </span>
          </div>
        )}
      </div>

      <div className="flex items-center gap-3">
        <button
          onClick={onTogglePlay}
          disabled={clips.length === 0}
          title={isPlaying ? t("video_timeline_pause") : t("video_timeline_play")}
          aria-label={isPlaying ? t("video_timeline_pause") : t("video_timeline_play")}
          className="flex items-center justify-center rounded-full bg-white w-8 h-8 text-black transition-colors hover:bg-white/90 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {isPlaying ? <Pause size={16} fill="currentColor" /> : <Play size={16} fill="currentColor" className="ml-0.5" />}
        </button>
        <span className="text-xs text-white/40">
          {formatTime(playheadSec)} / {formatTime(totalDuration)}
        </span>
      </div>
    </div>
  );
}
