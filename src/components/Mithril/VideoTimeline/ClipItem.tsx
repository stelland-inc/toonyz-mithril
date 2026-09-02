"use client";

import { useEffect, useRef, useState } from "react";
import { Reorder, useDragControls } from "framer-motion";
import type { TimelineClip } from "./mockClips";
import { clampTrimIn, clampTrimOut } from "./useTimelinePlayback";
import { buildTrimSnapPoints, resolveSnap } from "./snapping";

const SNAP_PIXEL_THRESHOLD = 8;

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
  onReorderCommit: () => void;
}

export default function ClipItem({
  clip,
  pixelsPerSecond,
  playheadSec,
  clipStartSec,
  onTrimChange,
  onReorderCommit,
}: ClipItemProps) {
  const dragControls = useDragControls();
  const [previewTrim, setPreviewTrim] = useState<TrimValues | null>(null);
  const effectiveTrim = previewTrim ?? { trimIn: clip.trimIn, trimOut: clip.trimOut };
  const width = Math.max((effectiveTrim.trimOut - effectiveTrim.trimIn) * pixelsPerSecond, 32);

  const clipDuration = clip.trimOut - clip.trimIn;
  const playheadOffset = playheadSec - clipStartSec;
  const playheadLocalSec =
    playheadOffset >= 0 && playheadOffset <= clipDuration ? clip.trimIn + playheadOffset : null;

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

      <div
        className="flex h-[calc(100%-1.25rem)] flex-col items-center justify-center gap-0.5 px-2"
        style={{ background: `linear-gradient(135deg, ${clip.accentColor}33, ${clip.accentColor}0d)` }}
      >
        <span className="truncate text-xs font-medium text-white/80">{clip.label}</span>
        <span className="text-[10px] text-white/40">
          {(effectiveTrim.trimOut - effectiveTrim.trimIn).toFixed(1)}s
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
