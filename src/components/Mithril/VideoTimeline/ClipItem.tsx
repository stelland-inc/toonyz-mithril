"use client";

import { useRef } from "react";
import { Reorder, useDragControls } from "framer-motion";
import type { TimelineClip } from "./mockClips";
import { clampTrimIn, clampTrimOut } from "./useTimelinePlayback";

interface ClipItemProps {
  clip: TimelineClip;
  pixelsPerSecond: number;
  onTrimChange: (clipId: string, next: { trimIn: number; trimOut: number }) => void;
}

export default function ClipItem({ clip, pixelsPerSecond, onTrimChange }: ClipItemProps) {
  const dragControls = useDragControls();
  const width = Math.max((clip.trimOut - clip.trimIn) * pixelsPerSecond, 32);

  return (
    <Reorder.Item
      value={clip}
      dragListener={false}
      dragControls={dragControls}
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
        <span className="text-[10px] text-white/40">{(clip.trimOut - clip.trimIn).toFixed(1)}s</span>
      </div>

      <TrimHandle side="left" clip={clip} pixelsPerSecond={pixelsPerSecond} onTrimChange={onTrimChange} />
      <TrimHandle side="right" clip={clip} pixelsPerSecond={pixelsPerSecond} onTrimChange={onTrimChange} />
    </Reorder.Item>
  );
}

function TrimHandle({
  side,
  clip,
  pixelsPerSecond,
  onTrimChange,
}: {
  side: "left" | "right";
  clip: TimelineClip;
  pixelsPerSecond: number;
  onTrimChange: (clipId: string, next: { trimIn: number; trimOut: number }) => void;
}) {
  const draggingRef = useRef<{ startX: number; startTrimIn: number; startTrimOut: number } | null>(null);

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
    const drag = draggingRef.current;
    if (!drag) return;
    const deltaSec = (e.clientX - drag.startX) / pixelsPerSecond;
    if (side === "left") {
      const trimIn = clampTrimIn(drag.startTrimIn + deltaSec, clip.trimOut);
      onTrimChange(clip.id, { trimIn, trimOut: clip.trimOut });
    } else {
      const trimOut = clampTrimOut(drag.startTrimOut + deltaSec, clip.trimIn, clip.sourceDuration);
      onTrimChange(clip.id, { trimIn: clip.trimIn, trimOut });
    }
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    draggingRef.current = null;
    try {
      e.currentTarget.releasePointerCapture(e.pointerId);
    } catch {
      // No-op if the pointer was never captured.
    }
  };

  return (
    <div
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      className={`absolute top-0 bottom-0 z-10 w-2 cursor-ew-resize bg-white/40 hover:bg-white/70 ${
        side === "left" ? "left-0" : "right-0"
      }`}
    />
  );
}
