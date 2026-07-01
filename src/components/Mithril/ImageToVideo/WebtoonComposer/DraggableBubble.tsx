"use client";

import React, { useState, useCallback, useRef, useMemo } from 'react';
import { getSfxRaster, sfxRasterHash } from './sfxRenderer';
import type { BubbleOverlay, SfxItem } from './types';

/** Outline colour per overlay kind, so layers are distinguishable while dragging. */
const KIND_OUTLINE: Record<BubbleOverlay['kind'], string> = {
  speech: 'rgba(59,130,246,0.7)',      // blue
  thought: 'rgba(139,92,246,0.75)',    // violet
  narration: 'rgba(245,158,11,0.85)', // amber
  sfx: 'rgba(236,72,153,0.85)',        // pink
};

/** A single draggable bubble/SFX overlay rendered over the preview background. */
export function DraggableBubble({
  overlay,
  sfxItem,
  previewScale,
  onMove,
  onMoveEnd,
  onHide,
  onTransform,
  onTransformEnd,
  onBubbleResize,
  onGestureStart,
  onGestureEnd,
}: {
  overlay: BubbleOverlay;
  sfxItem?: SfxItem;
  previewScale: number;
  onMove: (bubbleId: string, previewLeft: number, previewTop: number) => void;
  onMoveEnd: () => void;
  onHide: (bubbleId: string) => void;
  /** Live-update an SFX transform field (rotation / fontSize) during a handle drag. */
  onTransform: (sfxId: string, patch: Partial<Pick<SfxItem, 'rotation' | 'fontSize' | 'width' | 'height'>>) => void;
  /** Persist after a rotate / resize handle drag ends. */
  onTransformEnd: () => void;
  /** Live-update a (non-SFX) bubble's scale during a resize-handle drag.
   *  Supply `scaleX`/`scaleY` independently, or both for a proportional drag.
   *  `x`/`y` (absolute strip px) reposition the top-left so the opposite edge
   *  stays anchored when dragging the left/top handles. */
  onBubbleResize: (
    bubbleId: string,
    patch: { scaleX?: number; scaleY?: number; x?: number; y?: number }
  ) => void;
  /** Marks the start of an undoable gesture (drag/resize/rotate) so every
   *  intervening state update collapses into a single undo step. */
  onGestureStart: () => void;
  /** Marks the end of the gesture started by `onGestureStart`, pushing the
   *  single coalesced checkpoint (or a no-op if nothing actually changed). */
  onGestureEnd: () => void;
}) {
  // Offset between pointer and bubble top-left, captured on drag start.
  const grabRef = useRef<{ dx: number; dy: number } | null>(null);
  const [active, setActive] = useState(false);
  // Reveal rotate/resize handles on hover (SFX only).
  const [hovered, setHovered] = useState(false);
  // The overlay box, used to read its center for rotate/resize math.
  const boxRef = useRef<HTMLDivElement>(null);
  // Resize drag state captured at handle pointer-down.
  //  - SFX use `startDist` (pointer distance from center) + `startW`/`startH`.
  //  - Bubbles anchor their top-left (`startLeft`/`startTop`) and scale relative
  //    to the box size at drag start (`startW`/`startH`) and the axis scales
  //    (`startScaleX`/`startScaleY`). `mode` selects which axis the handle drives.
  const resizeRef = useRef<{
    mode: 'uniform' | 'x' | 'y' | 'l' | 't';
    startDist: number;
    startLeft: number;
    startTop: number;
    startW: number;
    startH: number;
    startScaleX: number;
    startScaleY: number;
    // Strip-space anchors/sizes for the left/top handles, so the opposite edge
    // (right/bottom) stays pinned while x/y move.
    startStripRight: number;
    startStripBottom: number;
    startStripW: number;
    startStripH: number;
    // SFX-only: model width/height snapshotted at drag-start (scale base).
    startSfxW: number;
    startSfxH: number;
    // SFX-only: |pointer − center| per axis at drag-start, so per-axis edge
    // handles scale width/height about the center from a fixed reference.
    startSfxDx: number;
    startSfxDy: number;
  } | null>(null);

  const startDrag = useCallback(
    (e: React.PointerEvent<Element>) => {
      e.preventDefault();
      e.stopPropagation();
      (e.target as Element).setPointerCapture(e.pointerId);
      const container = (e.currentTarget as Element).parentElement?.parentElement as HTMLElement;
      const parent = container.getBoundingClientRect();
      grabRef.current = {
        dx: e.clientX - parent.left - overlay.left,
        dy: e.clientY - parent.top - overlay.top,
      };
      setActive(true);
      onGestureStart();
    },
    [overlay.left, overlay.top, onGestureStart]
  );

  const moveDrag = useCallback(
    (e: React.PointerEvent<Element>) => {
      if (!grabRef.current) return;
      const container = (e.currentTarget as Element).parentElement?.parentElement as HTMLElement;
      const parent = container.getBoundingClientRect();
      const left = e.clientX - parent.left - grabRef.current.dx;
      const top = e.clientY - parent.top - grabRef.current.dy;
      onMove(overlay.bubbleId, left, top);
    },
    [onMove, overlay.bubbleId]
  );

  const endDrag = useCallback(
    (e: React.PointerEvent<Element>) => {
      if (!grabRef.current) return;
      grabRef.current = null;
      setActive(false);
      try {
        (e.target as Element).releasePointerCapture(e.pointerId);
      } catch {
        /* ignore */
      }
      onMoveEnd();
      onGestureEnd();
    },
    [onMoveEnd, onGestureEnd]
  );

  // Center of the overlay box in client (viewport) coordinates.
  const boxCenter = useCallback((): { cx: number; cy: number } => {
    const r = boxRef.current?.getBoundingClientRect();
    if (!r) return { cx: 0, cy: 0 };
    return { cx: r.left + r.width / 2, cy: r.top + r.height / 2 };
  }, []);

  // ── Rotation handle: angle of the pointer around the box center ──────────
  const rotateMove = useCallback(
    (e: React.PointerEvent<Element>) => {
      if (!sfxItem) return;
      const { cx, cy } = boxCenter();
      // 0° when pointer is straight above center; clockwise positive.
      const deg = (Math.atan2(e.clientX - cx, -(e.clientY - cy)) * 180) / Math.PI;
      onTransform(sfxItem.id, { rotation: Math.round(deg) });
    },
    [sfxItem, boxCenter, onTransform]
  );

  const startRotate = useCallback(
    (e: React.PointerEvent<Element>) => {
      e.preventDefault();
      e.stopPropagation();
      (e.target as Element).setPointerCapture(e.pointerId);
      onGestureStart();
      rotateMove(e);
    },
    [rotateMove, onGestureStart]
  );

  // ── Resize handles ───────────────────────────────────────────────────────
  // SFX keep a single corner handle that scales the warped box from its center.
  // Bubbles get three handles: a corner (proportional) plus right/bottom edge
  // handles that stretch width or height independently, anchoring the opposite
  // edge so the top-left corner stays put.
  const startResize = useCallback(
    (mode: 'uniform' | 'x' | 'y' | 'l' | 't') => (e: React.PointerEvent<Element>) => {
      e.preventDefault();
      e.stopPropagation();
      (e.target as Element).setPointerCapture(e.pointerId);
      onGestureStart();
      const { cx, cy } = boxCenter();
      const r = boxRef.current?.getBoundingClientRect();
      const ps = previewScale || 1;
      const stripW = overlay.width / ps;
      const stripH = overlay.height / ps;
      // Snapshot the SFX model size at drag-start so the resize scales from a
      // FIXED base. Reading sfxItem.width/height live each move would compound
      // (we write it back via onTransform), making the box grow uncontrollably.
      const startSfxW = sfxItem
        ? sfxItem.width ?? (sfxItem.height ?? (sfxItem.fontSize ?? 0) * 1.5) * 2
        : 0;
      const startSfxH = sfxItem
        ? sfxItem.height ?? (sfxItem.fontSize ?? 0) * 1.5
        : 0;
      resizeRef.current = {
        mode,
        startDist: Math.hypot(e.clientX - cx, e.clientY - cy) || 1,
        startLeft: r?.left ?? 0,
        startTop: r?.top ?? 0,
        startW: Math.max(1, r?.width ?? 1),
        startH: Math.max(1, r?.height ?? 1),
        startScaleX: overlay.scaleX,
        startScaleY: overlay.scaleY,
        startStripRight: overlay.left / ps + stripW,
        startStripBottom: overlay.top / ps + stripH,
        startStripW: stripW,
        startStripH: stripH,
        startSfxW,
        startSfxH,
        startSfxDx: Math.abs(e.clientX - cx) || 1,
        startSfxDy: Math.abs(e.clientY - cy) || 1,
      };
    },
    [boxCenter, previewScale, sfxItem, overlay.scaleX, overlay.scaleY, overlay.left, overlay.top, overlay.width, overlay.height, onGestureStart]
  );

  const resizeMove = useCallback(
    (e: React.PointerEvent<Element>) => {
      const st = resizeRef.current;
      if (!st) return;
      // SFX: scale the warped box about its center, from the drag-start snapshot
      // (never the live, already-scaled size — that compounds). The corner
      // ('uniform') handle scales both axes proportionally; the edge handles
      // ('x'/'l' → width, 'y'/'t' → height) scale a single axis independently,
      // each measured against the per-axis start distance from center.
      if (overlay.kind === 'sfx' && sfxItem) {
        const { cx, cy } = boxCenter();
        const clamp = (n: number) => Math.min(2000, Math.max(24, Math.round(n)));
        // Always emit BOTH width+height: resolveWarpedSfxBox only honours
        // explicit dims when both are set, so the unchanged axis carries its
        // snapshot base (otherwise a single-axis edit on a never-resized SFX
        // would be ignored and the box would fall back to the raster size).
        if (st.mode === 'x' || st.mode === 'l') {
          const f = Math.abs(e.clientX - cx) / st.startSfxDx;
          onTransform(sfxItem.id, { width: clamp(st.startSfxW * f), height: clamp(st.startSfxH) });
        } else if (st.mode === 'y' || st.mode === 't') {
          const f = Math.abs(e.clientY - cy) / st.startSfxDy;
          onTransform(sfxItem.id, { width: clamp(st.startSfxW), height: clamp(st.startSfxH * f) });
        } else {
          const factor = Math.hypot(e.clientX - cx, e.clientY - cy) / st.startDist;
          onTransform(sfxItem.id, {
            width: clamp(st.startSfxW * factor),
            height: clamp(st.startSfxH * factor),
          });
        }
        return;
      }
      // Bubbles: scale relative to the size at drag start. The right/bottom
      // handles ('x'/'y') anchor the top-left; the left/top handles ('l'/'t')
      // anchor the opposite edge by also shifting x/y in strip space.
      const clampS = (n: number) => Math.min(5, Math.max(0.2, n));
      if (st.mode === 'x') {
        const newW = Math.max(1, e.clientX - st.startLeft);
        onBubbleResize(overlay.bubbleId, { scaleX: clampS((st.startScaleX * newW) / st.startW) });
      } else if (st.mode === 'y') {
        const newH = Math.max(1, e.clientY - st.startTop);
        onBubbleResize(overlay.bubbleId, { scaleY: clampS((st.startScaleY * newH) / st.startH) });
      } else if (st.mode === 'l') {
        const startRight = st.startLeft + st.startW;
        const newW = Math.max(1, startRight - e.clientX);
        const scaleX = clampS((st.startScaleX * newW) / st.startW);
        // Keep the right edge pinned: derive the new width from the clamped scale.
        const x = st.startStripRight - st.startStripW * (scaleX / st.startScaleX);
        onBubbleResize(overlay.bubbleId, { scaleX, x });
      } else if (st.mode === 't') {
        const startBottom = st.startTop + st.startH;
        const newH = Math.max(1, startBottom - e.clientY);
        const scaleY = clampS((st.startScaleY * newH) / st.startH);
        // Keep the bottom edge pinned: derive the new height from the clamped scale.
        const y = st.startStripBottom - st.startStripH * (scaleY / st.startScaleY);
        onBubbleResize(overlay.bubbleId, { scaleY, y });
      } else {
        const startDiag = Math.hypot(st.startW, st.startH) || 1;
        const newDiag = Math.hypot(
          Math.max(1, e.clientX - st.startLeft),
          Math.max(1, e.clientY - st.startTop)
        );
        const factor = newDiag / startDiag;
        onBubbleResize(overlay.bubbleId, {
          scaleX: clampS(st.startScaleX * factor),
          scaleY: clampS(st.startScaleY * factor),
        });
      }
    },
    [sfxItem, boxCenter, onTransform, onBubbleResize, overlay.kind, overlay.bubbleId]
  );

  const endTransform = useCallback(
    (e: React.PointerEvent<Element>) => {
      resizeRef.current = null;
      try {
        (e.target as Element).releasePointerCapture(e.pointerId);
      } catch {
        /* ignore */
      }
      // SFX persist via the SFX save path; bubbles via the override save path.
      if (overlay.kind === 'sfx') onTransformEnd();
      else onMoveEnd();
      onGestureEnd();
    },
    [onTransformEnd, onMoveEnd, overlay.kind, onGestureEnd]
  );

  const outlineColor = KIND_OUTLINE[overlay.kind];
  // Resize handle is available on every overlay; the rotate handle is SFX-only.
  const showResize = hovered;
  const showRotate = overlay.kind === 'sfx' && hovered;

  // Rasterize SFX so the overlay previews the same pixels the export composites.
  // Keyed on the pixel-hash (not object identity) so dragging/rotating/resizing
  // — which don't change pixels — never re-encode the PNG via toDataURL.
  const rasterHash = sfxItem ? sfxRasterHash(sfxItem) : null;
  const sfxRasterUrl = useMemo<string | null>(() => {
    if (!sfxItem) return null;
    try {
      return getSfxRaster(sfxItem).toDataURL('image/png');
    } catch {
      return null;
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rasterHash]);

  return (
    <div
      ref={boxRef}
      onPointerEnter={() => setHovered(true)}
      onPointerLeave={() => setHovered(false)}
      style={{
        position: 'absolute',
        left: overlay.left,
        top: overlay.top,
        width: overlay.width,
        height: overlay.height,
        touchAction: 'none',
        outline: `${overlay.hasOverride ? '1px solid' : '1px dashed'} ${outlineColor}`,
        // Bubbles/SFX must sit above the panel overlays (which set zIndex 1, or 5
        // while dragging) so their pointer area wins — otherwise the panel's
        // full-area move surface swallows the click and the panel drags instead.
        zIndex: active ? 20 : 10,
      }}
    >
      {overlay.kind === 'sfx' && sfxItem ? (
        sfxRasterUrl ? (
          /* eslint-disable-next-line @next/next/no-img-element */
          <img
            src={sfxRasterUrl}
            alt={sfxItem.text}
            draggable={false}
            onPointerDown={startDrag}
            onPointerMove={moveDrag}
            onPointerUp={endDrag}
            style={{
              display: 'block',
              width: '100%',
              height: '100%',
              objectFit: 'fill',
              cursor: active ? 'grabbing' : 'grab',
              touchAction: 'none',
              userSelect: 'none',
              transform: `rotate(${sfxItem.rotation}deg) skewX(${sfxItem.skewX}deg)`,
              transformOrigin: 'center',
            }}
          />
        ) : (
          <div
            onPointerDown={startDrag}
            onPointerMove={moveDrag}
            onPointerUp={endDrag}
            style={{ width: '100%', height: '100%', cursor: active ? 'grabbing' : 'grab', touchAction: 'none' }}
          />
        )
      ) : (
        /* eslint-disable-next-line @next/next/no-img-element */
        <img
          src={overlay.src}
          alt="bubble"
          draggable={false}
          onPointerDown={startDrag}
          onPointerMove={moveDrag}
          onPointerUp={endDrag}
          style={{
            display: 'block',
            width: '100%',
            height: '100%',
            cursor: active ? 'grabbing' : 'grab',
            touchAction: 'none',
          }}
        />
      )}
      <button
        type="button"
        title="Hide this overlay"
        onPointerDown={(e) => {
          e.preventDefault();
          e.stopPropagation();
        }}
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          onHide(overlay.bubbleId);
        }}
        className="absolute -top-2 -right-2 w-4 h-4 flex items-center justify-center rounded-full bg-red-500 text-white text-[10px] leading-none shadow hover:bg-red-600"
        style={{ touchAction: 'none' }}
      >
        ×
      </button>

      {showRotate && (
        /* Rotation handle (SFX only) — a tall invisible hit-area bridges the gap
            down to the box top edge, so moving onto it never fires the box's
            pointerleave (which would hide the handle before it can be grabbed). */
        <div
          title="Drag to rotate"
          onPointerDown={startRotate}
          onPointerMove={rotateMove}
          onPointerUp={endTransform}
          className="absolute left-1/2 -top-6 -translate-x-1/2 w-4 h-6 flex justify-center cursor-grab"
          style={{ touchAction: 'none' }}
        >
          {/* Visible stalk + knob (non-interactive; the wrapper handles input). */}
          <div className="w-px h-full bg-pink-400/70 pointer-events-none" />
          <div className="absolute top-0 left-1/2 -translate-x-1/2 w-3 h-3 rounded-full bg-pink-500 border border-white shadow pointer-events-none" />
        </div>
      )}
      {showResize && (
        /* Corner handle — drag diagonally to resize proportionally (SFX font /
            bubble both axes). Aspect ratio is preserved, so bubble text scales too. */
        <div
          title="Drag to resize (keeps proportion)"
          onPointerDown={startResize('uniform')}
          onPointerMove={resizeMove}
          onPointerUp={endTransform}
          className={`absolute -bottom-1.5 -right-1.5 w-3 h-3 rounded-sm border border-white shadow cursor-nwse-resize ${
            overlay.kind === 'sfx' ? 'bg-pink-500' : 'bg-blue-500'
          }`}
          style={{ touchAction: 'none' }}
        />
      )}
      {showResize && (
        /* Right-edge handle — stretch width only. Bubbles anchor the left edge;
           SFX scale about their center. */
        <div
          title="Drag to stretch width"
          onPointerDown={startResize('x')}
          onPointerMove={resizeMove}
          onPointerUp={endTransform}
          className={`absolute top-1/2 -right-1.5 -translate-y-1/2 w-3 h-3 rounded-sm border border-white shadow cursor-ew-resize ${
            overlay.kind === 'sfx' ? 'bg-pink-500' : 'bg-blue-500'
          }`}
          style={{ touchAction: 'none' }}
        />
      )}
      {showResize && (
        /* Bottom-edge handle — stretch height only. Bubbles anchor the top edge;
           SFX scale about their center. */
        <div
          title="Drag to stretch height"
          onPointerDown={startResize('y')}
          onPointerMove={resizeMove}
          onPointerUp={endTransform}
          className={`absolute left-1/2 -bottom-1.5 -translate-x-1/2 w-3 h-3 rounded-sm border border-white shadow cursor-ns-resize ${
            overlay.kind === 'sfx' ? 'bg-pink-500' : 'bg-blue-500'
          }`}
          style={{ touchAction: 'none' }}
        />
      )}
      {showResize && (
        /* Left-edge handle — stretch width only. Bubbles anchor the right edge;
           SFX scale about their center. */
        <div
          title="Drag to stretch width"
          onPointerDown={startResize('l')}
          onPointerMove={resizeMove}
          onPointerUp={endTransform}
          className={`absolute top-1/2 -left-1.5 -translate-y-1/2 w-3 h-3 rounded-sm border border-white shadow cursor-ew-resize ${
            overlay.kind === 'sfx' ? 'bg-pink-500' : 'bg-blue-500'
          }`}
          style={{ touchAction: 'none' }}
        />
      )}
      {showResize && (
        /* Top-edge handle — stretch height only. Bubbles anchor the bottom edge;
           SFX scale about their center. */
        <div
          title="Drag to stretch height"
          onPointerDown={startResize('t')}
          onPointerMove={resizeMove}
          onPointerUp={endTransform}
          className={`absolute left-1/2 -top-1.5 -translate-x-1/2 w-3 h-3 rounded-sm border border-white shadow cursor-ns-resize ${
            overlay.kind === 'sfx' ? 'bg-pink-500' : 'bg-blue-500'
          }`}
          style={{ touchAction: 'none' }}
        />
      )}
    </div>
  );
}

