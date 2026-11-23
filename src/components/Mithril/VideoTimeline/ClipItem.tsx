"use client";

import { useEffect, useRef, useState } from "react";
import { Reorder, useDragControls } from "framer-motion";
import { Copy, Trash2, Blend, Music } from "lucide-react";
import type { TimelineClip } from "./mockClips";
import { clampTrimIn, clampTrimOut } from "./useTimelinePlayback";
import { buildTrimSnapPoints, resolveSnap } from "./snapping";

const SNAP_PIXEL_THRESHOLD = 8;
const RATE_OPTIONS = [0.5, 0.75, 1, 1.25, 1.5, 2];
const VOLUME_OPTIONS = [0, 0.5, 1, 1.5, 2];
// Below this width the extra per-clip controls would overlap; zoom in to reach them.
const MIN_WIDTH_FOR_EXTRAS = 120;

interface TrimValues {
  trimIn: number;
  trimOut: number;
}

interface ClipItemProps {
  clip: TimelineClip;
  pixelsPerSecond: number;
  /** Global timeline playhead position, in seconds — used as a snap target while trimming. */
  playheadSec: number;
  /** Where this clip starts on the global timeline (sum of preceding clips' effective durations). */
  clipStartSec: number;
  onTrimChange: (clipId: string, next: TrimValues) => void;
  onRateChange: (clipId: string, rate: number) => void;
  onDuplicate: (clipId: string) => void;
  onVolumeChange: (clipId: string, volume: number) => void;
  onFadeToggle: (clipId: string) => void;
  /** Music is on for this timeline (#1044): the per-clip bed switch is shown only then. */
  musicEnabled?: boolean;
  onMusicMuteToggle?: (clipId: string) => void;
  onDelete: (clipId: string) => void;
  canDelete: boolean;
  onReorderCommit: () => void;
}

export default function ClipItem({
  clip,
  pixelsPerSecond,
  playheadSec,
  clipStartSec,
  onTrimChange,
  onRateChange,
  onDuplicate,
  onVolumeChange,
  onFadeToggle,
  musicEnabled = false,
  onMusicMuteToggle,
  onDelete,
  canDelete,
  onReorderCommit,
}: ClipItemProps) {
  const dragControls = useDragControls();
  const [previewTrim, setPreviewTrim] = useState<TrimValues | null>(null);
  const effectiveTrim = previewTrim ?? { trimIn: clip.trimIn, trimOut: clip.trimOut };
  const rate = clip.playbackRate ?? 1;
  // Displayed width must divide by rate too — offsets/durations upstream
  // (useTimelinePlayback) already do, so a sped-up clip needs to look shorter
  // here or the row's spacing wouldn't match where clips actually land.
  const width = Math.max(((effectiveTrim.trimOut - effectiveTrim.trimIn) / rate) * pixelsPerSecond, 32);

  const showExtras = width >= MIN_WIDTH_FOR_EXTRAS;
  const volume = clip.volume ?? 1;
  const fadeOn = (clip.fadeIn ?? 0) > 0 || (clip.fadeOut ?? 0) > 0;

  // Effective (global-timeline) duration — matches useTimelinePlayback's offsets.
  const clipDuration = (clip.trimOut - clip.trimIn) / rate;
  const playheadOffset = playheadSec - clipStartSec;
  const playheadLocalSec =
    playheadOffset >= 0 && playheadOffset <= clipDuration ? clip.trimIn + playheadOffset * rate : null;

  const handleCommit = (next: TrimValues) => {
    setPreviewTrim(null);
    onTrimChange(clip.id, next);
  };

  return (
    <Reorder.Item
      value={clip}
      dragListener={false}
      dragControls={dragControls}
      onDragEnd={onReorderCommit}
      style={{ width }}
      whileDrag={{ zIndex: 10, boxShadow: "0 4px 16px rgba(0,0,0,0.5)" }}
      className="relative h-20 shrink-0 select-none overflow-hidden rounded-md border border-white/15 bg-white/5"
    >
      {/* Drag grip — the only region that can initiate a reorder drag */}
      <div
        onPointerDown={(e) => dragControls.start(e)}
        className="flex h-5 cursor-grab items-center justify-center bg-white/10 active:cursor-grabbing"
      >
        <span className="h-0.5 w-4 rounded-full bg-white/40" />
      </div>

      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          onDuplicate(clip.id);
        }}
        onPointerDown={(e) => e.stopPropagation()}
        title="Duplicate clip"
        aria-label="Duplicate clip"
        className="absolute right-0.5 top-0.5 z-20 flex h-4 w-4 items-center justify-center rounded text-white/40 transition-colors hover:bg-white/20 hover:text-white"
      >
        <Copy size={10} />
      </button>

      {showExtras && (
        <div className="absolute left-0.5 top-0.5 z-20 flex items-center gap-0.5">
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onFadeToggle(clip.id);
            }}
            onPointerDown={(e) => e.stopPropagation()}
            title="Fade in/out"
            aria-label="Fade in/out"
            aria-pressed={fadeOn}
            className={`flex h-4 w-4 items-center justify-center rounded transition-colors hover:bg-white/20 ${
              fadeOn ? "bg-[#619CD1]/40 text-white" : "text-white/40 hover:text-white"
            }`}
          >
            <Blend size={10} />
          </button>
          {musicEnabled && onMusicMuteToggle && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onMusicMuteToggle(clip.id);
              }}
              onPointerDown={(e) => e.stopPropagation()}
              title={clip.musicMuted ? "Music is off on this clip" : "Music plays on this clip"}
              aria-label="Music on this clip"
              aria-pressed={!clip.musicMuted}
              className={`flex h-4 w-4 items-center justify-center rounded transition-colors hover:bg-white/20 ${
                clip.musicMuted ? "text-white/40 line-through hover:text-white" : "bg-[#619CD1]/40 text-white"
              }`}
            >
              <Music size={10} />
            </button>
          )}
          <button
            type="button"
            disabled={!canDelete}
            onClick={(e) => {
              e.stopPropagation();
              onDelete(clip.id);
            }}
            onPointerDown={(e) => e.stopPropagation()}
            title="Delete clip"
            aria-label="Delete clip"
            className="flex h-4 w-4 items-center justify-center rounded text-white/40 transition-colors hover:bg-red-500/30 hover:text-white disabled:cursor-not-allowed disabled:opacity-30 disabled:hover:bg-transparent"
          >
            <Trash2 size={10} />
          </button>
        </div>
      )}

      <div
        className="flex h-[calc(100%-1.25rem)] flex-col items-center justify-center gap-0.5 px-2"
        style={{ background: `linear-gradient(135deg, ${clip.accentColor}33, ${clip.accentColor}0d)` }}
      >
        <span className="truncate text-xs font-medium text-white/80">{clip.label}</span>
        <span className="flex items-center gap-1 text-[10px] text-white/40">
          {(effectiveTrim.trimOut - effectiveTrim.trimIn).toFixed(1)}s
          <select
            value={rate}
            onChange={(e) => onRateChange(clip.id, Number(e.target.value))}
            onPointerDown={(e) => e.stopPropagation()}
            title="Playback speed"
            className="rounded border-none bg-white/10 px-0.5 py-0 text-[9px] text-white/60 outline-none hover:bg-white/20"
          >
            {RATE_OPTIONS.map((r) => (
              <option key={r} value={r} className="text-black">
                {r}x
              </option>
            ))}
          </select>
          {showExtras && (
            <select
              value={volume}
              onChange={(e) => onVolumeChange(clip.id, Number(e.target.value))}
              onPointerDown={(e) => e.stopPropagation()}
              title="Volume"
              className="rounded border-none bg-white/10 px-0.5 py-0 text-[9px] text-white/60 outline-none hover:bg-white/20"
            >
              {VOLUME_OPTIONS.map((v) => (
                <option key={v} value={v} className="text-black">
                  {v === 0 ? "Mute" : `${Math.round(v * 100)}%`}
                </option>
              ))}
            </select>
          )}
        </span>
      </div>

      <TrimHandle
        side="left"
        clip={clip}
        pixelsPerSecond={pixelsPerSecond}
        playheadLocalSec={playheadLocalSec}
        onPreview={setPreviewTrim}
        onCommit={handleCommit}
      />
      <TrimHandle
        side="right"
        clip={clip}
        pixelsPerSecond={pixelsPerSecond}
        playheadLocalSec={playheadLocalSec}
        onPreview={setPreviewTrim}
        onCommit={handleCommit}
      />
    </Reorder.Item>
  );
}

function TrimHandle({
  side,
  clip,
  pixelsPerSecond,
  playheadLocalSec,
  onPreview,
  onCommit,
}: {
  side: "left" | "right";
  clip: TimelineClip;
  pixelsPerSecond: number;
  playheadLocalSec: number | null;
  onPreview: (next: TrimValues) => void;
  onCommit: (next: TrimValues) => void;
}) {
  const draggingRef = useRef<{ startX: number; startTrimIn: number; startTrimOut: number } | null>(null);
  const [snapped, setSnapped] = useState(false);

  // A stable listener (registered once) that only acts while a drag session is
  // live — avoids the stale-closure/mismatched-identity issues of attaching
  // and detaching a fresh handler on every pointerdown/up.
  const latestOnPreview = useRef(onPreview);
  useEffect(() => {
    latestOnPreview.current = onPreview;
  });
  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key !== "Escape" || !draggingRef.current) return;
      const { startTrimIn, startTrimOut } = draggingRef.current;
      latestOnPreview.current({ trimIn: startTrimIn, trimOut: startTrimOut });
      draggingRef.current = null;
      setSnapped(false);
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  const computeNext = (clientX: number, shiftHeld: boolean): TrimValues => {
    const drag = draggingRef.current!;
    const deltaSec = (clientX - drag.startX) / pixelsPerSecond;
    const maxSnapDistance = SNAP_PIXEL_THRESHOLD / pixelsPerSecond;

    if (side === "left") {
      let candidate = drag.startTrimIn + deltaSec;
      let didSnap = false;
      if (!shiftHeld) {
        const snapPoints = buildTrimSnapPoints({ sourceDuration: clip.sourceDuration, playheadLocalSec });
        const result = resolveSnap({ target: candidate, points: snapPoints, maxDistance: maxSnapDistance });
        didSnap = result.snapPoint !== null;
        candidate = result.time;
      }
      setSnapped(didSnap);
      return { trimIn: clampTrimIn(candidate, drag.startTrimOut), trimOut: drag.startTrimOut };
    }

    let candidate = drag.startTrimOut + deltaSec;
    let didSnap = false;
    if (!shiftHeld) {
      const snapPoints = buildTrimSnapPoints({ sourceDuration: clip.sourceDuration, playheadLocalSec });
      const result = resolveSnap({ target: candidate, points: snapPoints, maxDistance: maxSnapDistance });
      didSnap = result.snapPoint !== null;
      candidate = result.time;
    }
    setSnapped(didSnap);
    return { trimIn: drag.startTrimIn, trimOut: clampTrimOut(candidate, drag.startTrimIn, clip.sourceDuration) };
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    e.stopPropagation();
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // Some environments report no "active" pointer for capture; dragging still works via move/up.
    }
    draggingRef.current = { startX: e.clientX, startTrimIn: clip.trimIn, startTrimOut: clip.trimOut };
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!draggingRef.current) return;
    onPreview(computeNext(e.clientX, e.shiftKey));
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!draggingRef.current) return;
    const next = computeNext(e.clientX, e.shiftKey);
    try {
      e.currentTarget.releasePointerCapture(e.pointerId);
    } catch {
      // No-op if the pointer was never captured.
    }
    draggingRef.current = null;
    setSnapped(false);
    onCommit(next);
  };

  return (
    <div
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      className={`absolute top-0 bottom-0 z-10 w-2 cursor-ew-resize transition-colors ${
        snapped ? "bg-emerald-400" : "bg-white/40 hover:bg-white/70"
      } ${side === "left" ? "left-0" : "right-0"}`}
    />
  );
}
