"use client";

import React, { useState, useCallback, useRef, useMemo, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { useWebtoonComposer } from './useWebtoonComposer';
import { useMithril } from '../../MithrilContext';
import { resolveS3Url } from '../../services/s3/images';
import type {
  BubbleOverlay,
  ComposerPanel,
  OriginalPageBubble,
  OriginalPageReference,
  PanelOverlay,
  SfxItem,
  SfxWarp,
} from './types';
import { SFX_FONTS, createDefaultSfxItem } from './types';
import { getSfxRaster, sfxRasterHash } from './sfxRenderer';
import BubbleMaskEditor from './BubbleMaskEditor';

function panelThumbSrc(ref: string): string {
  const absolute = resolveS3Url(ref);
  return absolute.startsWith('http')
    ? `/api/mithril/s3/proxy?url=${encodeURIComponent(absolute)}`
    : absolute;
}

/** Outline colour per overlay kind, so layers are distinguishable while dragging. */
const KIND_OUTLINE: Record<BubbleOverlay['kind'], string> = {
  speech: 'rgba(59,130,246,0.7)',      // blue
  thought: 'rgba(139,92,246,0.75)',    // violet
  narration: 'rgba(245,158,11,0.85)', // amber
  sfx: 'rgba(236,72,153,0.85)',        // pink
};

/** A single draggable bubble/SFX overlay rendered over the preview background. */
function DraggableBubble({
  overlay,
  sfxItem,
  previewScale,
  onMove,
  onMoveEnd,
  onHide,
  onTransform,
  onTransformEnd,
  onBubbleResize,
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
    },
    [overlay.left, overlay.top]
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
    },
    [onMoveEnd]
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
      rotateMove(e);
    },
    [rotateMove]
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
    [boxCenter, previewScale, sfxItem, overlay.scaleX, overlay.scaleY, overlay.left, overlay.top, overlay.width, overlay.height]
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
    },
    [onTransformEnd, onMoveEnd, overlay.kind]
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

/**
 * A panel overlay rendered over the baked preview. The panel itself is drawn
 * into the preview canvas, so during a drag we show a live ghost (CSS transform
 * on this box) and only commit on release — the parent then re-stitches so the
 * baked art moves and panels below re-stack. The large box is pointer-events
 * transparent (so bubbles stay clickable); only the move/resize grips capture.
 */
function DraggablePanel({
  overlay,
  previewScale,
  containerWidth,
  containerHeight,
  onDragStart,
  onCommit,
  isSelected,
  onSelect,
  onBeginDrag,
  onGroupDragMove,
  onGroupDragEnd,
  groupMove,
}: {
  overlay: PanelOverlay;
  previewScale: number;
  /** Visible preview-container size (preview px). The resize grip is pinned to
   *  the panel's VISIBLE bottom-right (intersection with the container) so it
   *  stays reachable even when the panel extends past the clipped container. */
  containerWidth: number;
  containerHeight: number;
  /** Fired when a move/resize starts, so the parent can re-render the preview
   *  with this panel (or the whole selected group, for a group drag) omitted
   *  from the bake (its overlay ghost stands in for it while dragging —
   *  otherwise the baked copy stays frozen at the old spot). */
  onDragStart: (panelIndex: number | number[]) => void;
  /** Persist a panel transform (uniform scale and/or horizontal offset). */
  onCommit: (
    panelIndex: number,
    patch: { scale?: number; offsetX?: number; offsetY?: number }
  ) => void;
  /** Whether this panel is part of the active multi-select. */
  isSelected: boolean;
  /** Toggle/set selection on a plain (non-dragged) click. `additive` is true
   *  when shift/ctrl/cmd was held. */
  onSelect: (panelIndex: number, additive: boolean) => void;
  /** Called once a pointer-down on the move surface crosses the drag threshold.
   *  Returns the indices that will move together — either the current
   *  multi-selection (if this panel is part of one) or just this panel
   *  (collapsing the selection). */
  onBeginDrag: (panelIndex: number) => number[];
  /** Broadcasts the live group-drag offset (preview px) so every selected
   *  panel renders the same ghost translate, not just the one under the pointer. */
  onGroupDragMove: (dx: number, dy: number, indices: number[]) => void;
  /** Fired on release of a group drag — parent commits each panel's offset
   *  and re-stitches once. */
  onGroupDragEnd: (indices: number[], dx: number, dy: number) => void;
  /** The active group drag broadcast from the parent, if any. */
  groupMove: { indices: number[]; dx: number; dy: number } | null;
}) {
  // Live drag feedback in preview space: 2D translate + scale factor. Used for
  // solo drags/resizes; group drags instead read `groupMove` from the parent.
  const [drag, setDrag] = useState<{ tx: number; ty: number; sf: number } | null>(null);
  const moveRef = useRef<{
    startX: number;
    startY: number;
    startOffsetX: number;
    startOffsetY: number;
    moved: boolean;
    groupIndices: number[] | null;
  } | null>(null);
  const resizeRef = useRef<{
    startX: number;
    startY: number;
    startW: number;
    startH: number;
    startScale: number;
  } | null>(null);

  const clampScale = (n: number) => Math.min(3, Math.max(0.2, n));
  const MOVE_THRESHOLD = 4; // screen px before a pointer-down is treated as a drag, not a click

  // ── Move handle: free 2D move from the panel's stacked baseline, or a click
  //    to select if the pointer never moves past the threshold ─────────────
  const startMove = useCallback(
    (e: React.PointerEvent<Element>) => {
      e.preventDefault();
      e.stopPropagation();
      (e.target as Element).setPointerCapture(e.pointerId);
      moveRef.current = {
        startX: e.clientX,
        startY: e.clientY,
        startOffsetX: overlay.offsetX,
        startOffsetY: overlay.offsetY,
        moved: false,
        groupIndices: null,
      };
    },
    [overlay.offsetX, overlay.offsetY]
  );
  const moveMove = useCallback(
    (e: React.PointerEvent<Element>) => {
      const st = moveRef.current;
      if (!st) return;
      const dx = e.clientX - st.startX;
      const dy = e.clientY - st.startY;
      if (!st.moved) {
        if (Math.hypot(dx, dy) < MOVE_THRESHOLD) return;
        st.moved = true;
        const indices = onBeginDrag(overlay.panelIndex);
        if (indices.length > 1) {
          st.groupIndices = indices;
          onDragStart(indices);
        } else {
          st.groupIndices = null;
          onDragStart(overlay.panelIndex);
          setDrag({ tx: 0, ty: 0, sf: 1 });
        }
      }
      if (st.groupIndices) {
        onGroupDragMove(dx, dy, st.groupIndices);
      } else {
        setDrag({ tx: dx, ty: dy, sf: 1 });
      }
    },
    [onBeginDrag, onDragStart, onGroupDragMove, overlay.panelIndex]
  );
  const endMove = useCallback(
    (e: React.PointerEvent<Element>) => {
      const st = moveRef.current;
      if (!st) return;
      moveRef.current = null;
      try {
        (e.target as Element).releasePointerCapture(e.pointerId);
      } catch {
        /* ignore */
      }
      if (!st.moved) {
        // Plain click — select only, no offset/re-stitch.
        onSelect(overlay.panelIndex, e.shiftKey || e.ctrlKey || e.metaKey);
        return;
      }
      const dx = e.clientX - st.startX;
      const dy = e.clientY - st.startY;
      if (st.groupIndices) {
        onGroupDragEnd(st.groupIndices, dx, dy);
      } else {
        const ps = previewScale || 1;
        const offsetX = st.startOffsetX + dx / ps;
        const offsetY = st.startOffsetY + dy / ps;
        setDrag(null);
        onCommit(overlay.panelIndex, { offsetX, offsetY });
      }
    },
    [onCommit, onGroupDragEnd, onSelect, overlay.panelIndex, previewScale]
  );

  // ── Resize handle: uniform scale anchored at the panel's top-left corner ──
  const startResize = useCallback(
    (e: React.PointerEvent<Element>) => {
      e.preventDefault();
      e.stopPropagation();
      (e.target as Element).setPointerCapture(e.pointerId);
      resizeRef.current = {
        startX: e.clientX,
        startY: e.clientY,
        startW: Math.max(1, overlay.width),
        startH: Math.max(1, overlay.height),
        startScale: overlay.scale,
      };
      onDragStart(overlay.panelIndex);
      setDrag({ tx: 0, ty: 0, sf: 1 });
    },
    [overlay.width, overlay.height, overlay.scale, overlay.panelIndex, onDragStart]
  );
  const resizeMove = useCallback((e: React.PointerEvent<Element>) => {
    const st = resizeRef.current;
    if (!st) return;
    const startDiag = Math.hypot(st.startW, st.startH) || 1;
    const newDiag = Math.hypot(
      Math.max(1, st.startW + (e.clientX - st.startX)),
      Math.max(1, st.startH + (e.clientY - st.startY))
    );
    setDrag({ tx: 0, ty: 0, sf: newDiag / startDiag });
  }, []);
  const endResize = useCallback(
    (e: React.PointerEvent<Element>) => {
      const st = resizeRef.current;
      if (!st) return;
      const startDiag = Math.hypot(st.startW, st.startH) || 1;
      const newDiag = Math.hypot(
        Math.max(1, st.startW + (e.clientX - st.startX)),
        Math.max(1, st.startH + (e.clientY - st.startY))
      );
      const scale = clampScale((st.startScale * newDiag) / startDiag);
      resizeRef.current = null;
      setDrag(null);
      try {
        (e.target as Element).releasePointerCapture(e.pointerId);
      } catch {
        /* ignore */
      }
      onCommit(overlay.panelIndex, { scale });
    },
    [onCommit, overlay.panelIndex]
  );

  // Pin the resize grip to the panel's VISIBLE bottom-right corner. The preview
  // container is overflow:hidden, so a panel scaled/moved past its right or
  // bottom edge would have a grip placed beyond the clip and unreachable. Clamp
  // the grip (box-local px) to the intersection of the panel box and the
  // container, leaving a small inset so it never sits flush against the seam.
  const GRIP = 14; // w-3.5 / h-3.5
  const INSET = 2;
  const hasBounds = containerWidth > 0 && containerHeight > 0;
  const gripLeft = hasBounds
    ? Math.max(
        INSET,
        Math.min(overlay.width, containerWidth - overlay.left) - GRIP - INSET
      )
    : overlay.width - GRIP - INSET;
  const gripTop = hasBounds
    ? Math.max(
        INSET,
        Math.min(overlay.height, containerHeight - overlay.top) - GRIP - INSET
      )
    : overlay.height - GRIP - INSET;

  // Group members (other than the one under the pointer) have no local `drag`
  // state of their own — they render the parent-broadcast `groupMove` offset
  // instead, so the whole selection visibly moves together.
  const liveDrag =
    groupMove && groupMove.indices.includes(overlay.panelIndex)
      ? { tx: groupMove.dx, ty: groupMove.dy, sf: 1 }
      : drag;

  const outline = isSelected
    ? '2px solid rgba(59,130,246,0.95)'
    : `${overlay.hasOverride ? '1px solid' : '1px dashed'} rgba(16,185,129,0.8)`;

  return (
    <div
      style={{
        position: 'absolute',
        left: overlay.left,
        top: overlay.top,
        width: overlay.width,
        height: overlay.height,
        pointerEvents: 'none',
        outline,
        transform: liveDrag
          ? `translate(${liveDrag.tx}px, ${liveDrag.ty}px) scale(${liveDrag.sf})`
          : undefined,
        transformOrigin: 'top left',
        zIndex: liveDrag ? 5 : 1,
      }}
    >
      {/* Live ghost of the panel art while dragging (the baked copy stays put). */}
      {liveDrag && (
        /* eslint-disable-next-line @next/next/no-img-element */
        <img
          src={overlay.src}
          alt="panel"
          draggable={false}
          style={{
            width: '100%',
            height: '100%',
            objectFit: 'fill',
            opacity: 0.85,
            userSelect: 'none',
          }}
        />
      )}
      {/* Whole-panel move surface — grab anywhere on the panel art to drag it,
          just like a bubble. Bubbles carry a higher zIndex than this panel box,
          so a bubble's own pointer area wins over this surface; empty panel space
          (not covered by any bubble) moves the panel. */}
      <div
        title="Drag to move panel"
        onPointerDown={startMove}
        onPointerMove={moveMove}
        onPointerUp={endMove}
        className="absolute inset-0 cursor-move"
        style={{ pointerEvents: 'auto', touchAction: 'none' }}
      />
      {/* Resize grip — uniform scale. Pinned to the panel's VISIBLE bottom-right
          (clamped to the container) so it stays reachable even when the panel
          extends past the preview container's overflow:hidden clip. */}
      <div
        title="Drag to resize panel (keeps proportion)"
        onPointerDown={startResize}
        onPointerMove={resizeMove}
        onPointerUp={endResize}
        className="absolute w-3.5 h-3.5 rounded-sm border border-white shadow bg-emerald-500 cursor-nwse-resize"
        style={{ left: gripLeft, top: gripTop, pointerEvents: 'auto', touchAction: 'none' }}
      />
    </div>
  );
}

function PanelRow({
  panel,
  position,
  isDragging,
  bgColor,
  bgIsDefault,
  defaultBgColor,
  onBgChange,
  borderWidth,
  borderColor,
  borderSides,
  borderTarget,
  onBorderChange,
  onDragStart,
  onDragOver,
  onDrop,
  onDragEnd,
}: {
  panel: ComposerPanel;
  position: number;
  isDragging: boolean;
  bgColor: string;
  bgIsDefault: boolean;
  defaultBgColor: string;
  onBgChange: (color: string) => void;
  borderWidth: number;
  borderColor: string;
  borderSides: 'all' | 'top-bottom';
  borderTarget: 'art' | 'content';
  onBorderChange: (
    width: number,
    color: string,
    sides: 'all' | 'top-bottom',
    target: 'art' | 'content'
  ) => void;
  onDragStart: () => void;
  onDragOver: (e: React.DragEvent) => void;
  onDrop: () => void;
  onDragEnd: () => void;
}) {
  const [popoverOpen, setPopoverOpen] = useState(false);
  const [popoverPos, setPopoverPos] = useState({ top: 0, left: 0 });
  const popoverRef = useRef<HTMLDivElement>(null);
  const btnRef = useRef<HTMLButtonElement>(null);

  const openPopover = useCallback(() => {
    if (!btnRef.current) return;
    const rect = btnRef.current.getBoundingClientRect();
    setPopoverPos({ top: rect.top + window.scrollY, left: rect.right + window.scrollX + 6 });
    setPopoverOpen(true);
  }, []);

  useEffect(() => {
    if (!popoverOpen) return;
    const onDown = (e: MouseEvent) => {
      if (
        popoverRef.current && !popoverRef.current.contains(e.target as Node) &&
        btnRef.current && !btnRef.current.contains(e.target as Node)
      ) {
        setPopoverOpen(false);
      }
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [popoverOpen]);

  const hasStyling = !bgIsDefault || borderWidth > 0;

  return (
    <>
      <div
        draggable
        onDragStart={onDragStart}
        onDragOver={onDragOver}
        onDrop={onDrop}
        onDragEnd={onDragEnd}
        className={`flex items-center gap-2 px-2 py-1.5 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-md cursor-move select-none ${
          isDragging ? 'opacity-40 ring-2 ring-blue-500' : ''
        }`}
      >
        <span className="text-gray-400 text-xs" aria-hidden>⠿</span>
        <span className="text-[11px] font-mono text-gray-400 dark:text-gray-500 w-5 text-right shrink-0">
          {position + 1}
        </span>
        <div className="flex-1 min-w-0 h-9 bg-gray-100 dark:bg-gray-900 rounded overflow-hidden flex items-center justify-center">
          <img
            src={panelThumbSrc(panel.imageRef)}
            alt={`Panel ${panel.panelIndex + 1}`}
            className="max-w-full max-h-full object-contain"
          />
        </div>
        <button
          ref={btnRef}
          type="button"
          title={`Panel ${position + 1} style settings`}
          onPointerDown={(e) => e.stopPropagation()}
          onClick={() => popoverOpen ? setPopoverOpen(false) : openPopover()}
          className={`shrink-0 w-7 h-7 flex items-center justify-center rounded border text-[13px] transition-colors ${
            popoverOpen
              ? 'bg-blue-500 border-blue-500 text-white'
              : hasStyling
              ? 'bg-white dark:bg-gray-700 border-blue-400 text-blue-500 dark:text-blue-400'
              : 'bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-400 dark:text-gray-500 hover:border-gray-400 hover:text-gray-600'
          }`}
        >
          ✦
        </button>
      </div>

      {popoverOpen && createPortal(
        <div
          ref={popoverRef}
          onPointerDown={(e) => e.stopPropagation()}
          style={{ position: 'absolute', top: popoverPos.top, left: popoverPos.left }}
          className="z-[9999] w-56 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg shadow-lg p-3 flex flex-col gap-3"
        >
          {/* Background */}
          <div>
            <p className="text-[10px] font-semibold uppercase tracking-wider text-gray-400 dark:text-gray-500 mb-1.5">
              Background
            </p>
            <div className="flex items-center gap-2">
              <input
                type="color"
                value={bgIsDefault ? defaultBgColor : bgColor}
                onPointerDown={(e) => e.stopPropagation()}
                onChange={(e) => onBgChange(e.target.value)}
                className="w-7 h-7 rounded cursor-pointer bg-transparent border border-gray-300 dark:border-gray-600"
              />
              <span className="text-[11px] text-gray-500 dark:text-gray-400 flex-1">
                {bgIsDefault ? 'Inherits canvas default' : 'Custom color'}
              </span>
            </div>
          </div>

          <div className="border-t border-gray-100 dark:border-gray-700" />

          {/* Border */}
          <div>
            <p className="text-[10px] font-semibold uppercase tracking-wider text-gray-400 dark:text-gray-500 mb-1.5">
              Border
            </p>
            <div className="flex flex-col gap-2">
              <div className="flex items-center gap-2">
                <label className="text-[11px] text-gray-500 dark:text-gray-400 w-10 shrink-0">Width</label>
                <input
                  type="number"
                  min={0}
                  max={20}
                  step={1}
                  value={borderWidth}
                  onPointerDown={(e) => e.stopPropagation()}
                  onChange={(e) => onBorderChange(Math.min(20, Math.max(0, Number(e.target.value))), borderColor, borderSides, borderTarget)}
                  className="w-14 px-1.5 py-0.5 text-[11px] bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded text-gray-700 dark:text-gray-300 focus:outline-none"
                />
                <span className="text-[10px] text-gray-400">px</span>
              </div>

              {borderWidth > 0 && (
                <>
                  <div className="flex items-center gap-2">
                    <label className="text-[11px] text-gray-500 dark:text-gray-400 w-10 shrink-0">Color</label>
                    <input
                      type="color"
                      value={borderColor}
                      onPointerDown={(e) => e.stopPropagation()}
                      onChange={(e) => onBorderChange(borderWidth, e.target.value, borderSides, borderTarget)}
                      className="w-7 h-7 rounded cursor-pointer bg-transparent border border-gray-300 dark:border-gray-600"
                    />
                  </div>
                  <div className="flex items-center gap-2">
                    <label className="text-[11px] text-gray-500 dark:text-gray-400 w-10 shrink-0">Sides</label>
                    <div className="flex rounded overflow-hidden border border-gray-300 dark:border-gray-600 text-[10px]">
                      <button
                        type="button"
                        onClick={() => onBorderChange(borderWidth, borderColor, 'top-bottom', borderTarget)}
                        className={`px-2 py-1 transition-colors ${
                          borderSides === 'top-bottom'
                            ? 'bg-blue-500 text-white'
                            : 'bg-white dark:bg-gray-700 text-gray-500 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-600'
                        }`}
                      >
                        ↕ Top & Bottom
                      </button>
                      <button
                        type="button"
                        onClick={() => onBorderChange(borderWidth, borderColor, 'all', borderTarget)}
                        className={`px-2 py-1 border-l border-gray-300 dark:border-gray-600 transition-colors ${
                          borderSides === 'all'
                            ? 'bg-blue-500 text-white'
                            : 'bg-white dark:bg-gray-700 text-gray-500 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-600'
                        }`}
                      >
                        ▦ All 4
                      </button>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <label className="text-[11px] text-gray-500 dark:text-gray-400 w-10 shrink-0">Frame</label>
                    <div className="flex rounded overflow-hidden border border-gray-300 dark:border-gray-600 text-[10px]">
                      <button
                        type="button"
                        title="Outline the full panel image"
                        onClick={() => onBorderChange(borderWidth, borderColor, borderSides, 'art')}
                        className={`px-2 py-1 transition-colors ${
                          borderTarget === 'art'
                            ? 'bg-blue-500 text-white'
                            : 'bg-white dark:bg-gray-700 text-gray-500 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-600'
                        }`}
                      >
                        ▢ Image
                      </button>
                      <button
                        type="button"
                        title="Trim white margins and outline only the artwork"
                        onClick={() => onBorderChange(borderWidth, borderColor, borderSides, 'content')}
                        className={`px-2 py-1 border-l border-gray-300 dark:border-gray-600 transition-colors ${
                          borderTarget === 'content'
                            ? 'bg-blue-500 text-white'
                            : 'bg-white dark:bg-gray-700 text-gray-500 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-600'
                        }`}
                      >
                        ⊡ Content
                      </button>
                    </div>
                  </div>
                </>
              )}
            </div>
          </div>
        </div>,
        document.body
      )}
    </>
  );
}

/** Solid kind colours for reference-overlay chips (matches KIND_OUTLINE hues). */
const KIND_CHIP: Record<OriginalPageReference['bubbles'][number]['kind'], string> = {
  speech: '#3b82f6',
  thought: '#8b5cf6',
  narration: '#f59e0b',
};

/**
 * One original manga page rendered with its detected bubble boxes outlined, as a
 * read-only placement reference. Bubble boxes are positioned as percentages of
 * the image's natural size (captured on load), so they track any display width.
 */
function OriginalPageView({
  page,
  onEditBubble,
}: {
  page: OriginalPageReference;
  onEditBubble: (bubbleId: string) => void;
}) {
  const [natural, setNatural] = useState<{ w: number; h: number } | null>(null);

  return (
    <div className="rounded-lg overflow-hidden border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800">
      <div className="flex items-center justify-between px-2.5 py-1.5 border-b border-gray-100 dark:border-gray-700/70">
        <span className="text-[11px] font-semibold text-gray-600 dark:text-gray-300">
          Page {page.pageIndex + 1}
        </span>
        <span className="text-[10px] text-gray-400 dark:text-gray-500">
          {page.bubbles.length > 0
            ? `${page.bubbles.length} bubble${page.bubbles.length === 1 ? '' : 's'}`
            : 'no bubbles'}
        </span>
      </div>
      <div className="relative bg-gray-100 dark:bg-gray-900">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={page.src}
          alt={`Original manga page ${page.pageIndex + 1}`}
          draggable={false}
          onLoad={(e) =>
            setNatural({
              w: e.currentTarget.naturalWidth,
              h: e.currentTarget.naturalHeight,
            })
          }
          className="block w-full select-none"
        />
        {natural &&
          page.bubbles.map((b, i) => {
            const color = KIND_CHIP[b.kind];
            const left = (b.bboxOnPage.x / natural.w) * 100;
            const top = (b.bboxOnPage.y / natural.h) * 100;
            const width = (b.bboxOnPage.w / natural.w) * 100;
            const height = (b.bboxOnPage.h / natural.h) * 100;
            return (
              <div
                key={b.id}
                title={b.text || b.kind}
                className="group absolute"
                style={{
                  left: `${left}%`,
                  top: `${top}%`,
                  width: `${width}%`,
                  height: `${height}%`,
                  outline: `2px solid ${color}`,
                  outlineOffset: '-1px',
                  borderRadius: 4,
                  boxShadow: `0 0 0 1px rgba(0,0,0,0.35)`,
                }}
              >
                <span
                  className="absolute -top-1.5 -left-1.5 min-w-[14px] h-[14px] px-1 flex items-center justify-center rounded-full text-[9px] font-bold text-white leading-none shadow"
                  style={{ backgroundColor: color }}
                >
                  {i + 1}
                </span>
                {b.text && (
                  <span className="pointer-events-none absolute left-0 top-full mt-0.5 z-10 hidden group-hover:block max-w-[180px] px-1.5 py-0.5 rounded bg-gray-900/90 text-white text-[10px] leading-tight whitespace-pre-wrap shadow-lg">
                    {b.text}
                  </span>
                )}
                <button
                  type="button"
                  title="Re-crop this bubble"
                  onClick={(e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    onEditBubble(b.id);
                  }}
                  className="absolute bottom-0.5 right-0.5 hidden group-hover:flex items-center justify-center px-1.5 py-0.5 rounded text-[9px] font-semibold text-white bg-blue-600/90 hover:bg-blue-700 shadow"
                >
                  Edit
                </button>
              </div>
            );
          })}
      </div>
    </div>
  );
}

/** The read-only reference column listing every original page beside the preview. */
function OriginalPageColumn({
  pages,
  onEditBubble,
}: {
  pages: OriginalPageReference[];
  onEditBubble: (bubbleId: string, pageIndex: number) => void;
}) {
  if (pages.length === 0) {
    return (
      <p className="text-[11px] text-gray-400 dark:text-gray-500 text-center py-8">
        Original pages unavailable.
      </p>
    );
  }
  return (
    <div className="space-y-3">
      {pages.map((page) => (
        <OriginalPageView
          key={page.pageIndex}
          page={page}
          onEditBubble={(bubbleId) => onEditBubble(bubbleId, page.pageIndex)}
        />
      ))}
    </div>
  );
}

/** A labelled range slider row used throughout the SFX effect controls. */
function SfxSlider({
  label,
  value,
  min,
  max,
  step,
  suffix,
  onChange,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  suffix?: string;
  onChange: (n: number) => void;
}) {
  return (
    <div>
      <label className="block text-gray-500 dark:text-gray-400 mb-0.5">
        {label}: {value}
        {suffix ?? ''}
      </label>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="w-full accent-pink-500"
      />
    </div>
  );
}

/** A collapsible effect section with an enable toggle in its header. */
function SfxEffectSection({
  title,
  enabled,
  onToggle,
  children,
}: {
  title: string;
  enabled: boolean;
  onToggle: (next: boolean) => void;
  children: React.ReactNode;
}) {
  return (
    <div className="border border-gray-200 dark:border-gray-700 rounded-md overflow-hidden">
      <label className="flex items-center justify-between gap-2 px-2 py-1.5 bg-white dark:bg-gray-800 cursor-pointer">
        <span className="text-gray-600 dark:text-gray-300 font-medium">{title}</span>
        <input
          type="checkbox"
          checked={enabled}
          onChange={(e) => onToggle(e.target.checked)}
          className="accent-pink-500"
        />
      </label>
      {enabled && <div className="px-2 py-2 space-y-2 bg-gray-50 dark:bg-gray-800/40">{children}</div>}
    </div>
  );
}

/** Inline editor panel for a single SFX item. */
function SfxEditor({
  sfx,
  panels,
  onUpdate,
  onScheduleSave,
}: {
  sfx: SfxItem;
  panels: ComposerPanel[];
  onUpdate: (patch: Partial<Omit<SfxItem, 'id'>>) => void;
  onScheduleSave: () => void;
}) {
  const update = useCallback(
    (patch: Partial<Omit<SfxItem, 'id'>>) => {
      onUpdate(patch);
      onScheduleSave();
    },
    [onUpdate, onScheduleSave]
  );

  const warp = sfx.warp;
  const showFrequency = warp.type === 'wave' || warp.type === 'ripple';

  return (
    <div className="mt-2 p-3 bg-gray-50 dark:bg-gray-800/60 border border-gray-200 dark:border-gray-600 rounded-lg space-y-2 text-xs">
      {/* Text */}
      <div>
        <label className="block text-gray-500 dark:text-gray-400 mb-0.5">Text</label>
        <textarea
          value={sfx.text}
          rows={2}
          onChange={(e) => update({ text: e.target.value })}
          className="w-full px-2 py-1 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded text-sm text-gray-800 dark:text-gray-200 focus:outline-none focus:ring-1 focus:ring-pink-400 resize-none"
        />
      </div>

      {/* Font */}
      <div>
        <label className="block text-gray-500 dark:text-gray-400 mb-0.5">Font</label>
        <select
          value={sfx.fontFamily}
          onChange={(e) => update({ fontFamily: e.target.value })}
          className="w-full px-2 py-1 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded text-sm text-gray-800 dark:text-gray-200 focus:outline-none focus:ring-1 focus:ring-pink-400"
        >
          {SFX_FONTS.map((f) => (
            <option key={f.value} value={f.value}>
              {f.label}
            </option>
          ))}
        </select>
      </div>

      {/* Size */}
      <div>
        <label className="block text-gray-500 dark:text-gray-400 mb-0.5">
          Size: {sfx.fontSize}px
        </label>
        <input
          type="range"
          min={16}
          max={400}
          step={2}
          value={sfx.fontSize}
          onChange={(e) => update({ fontSize: Number(e.target.value) })}
          className="w-full accent-pink-500"
        />
      </div>

      {/* Colors */}
      <div className="flex gap-3">
        <div className="flex-1">
          <label className="block text-gray-500 dark:text-gray-400 mb-0.5">Fill</label>
          <input
            type="color"
            value={sfx.color}
            onChange={(e) => update({ color: e.target.value })}
            className="w-full h-7 rounded cursor-pointer border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700"
          />
        </div>
        <div className="flex-1">
          <label className="block text-gray-500 dark:text-gray-400 mb-0.5">Stroke</label>
          <input
            type="color"
            value={sfx.strokeColor}
            onChange={(e) => update({ strokeColor: e.target.value })}
            className="w-full h-7 rounded cursor-pointer border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700"
          />
        </div>
      </div>

      {/* Stroke width */}
      <div>
        <label className="block text-gray-500 dark:text-gray-400 mb-0.5">
          Stroke width: {sfx.strokeWidth}px
        </label>
        <input
          type="range"
          min={0}
          max={12}
          step={1}
          value={sfx.strokeWidth}
          onChange={(e) => update({ strokeWidth: Number(e.target.value) })}
          className="w-full accent-pink-500"
        />
      </div>

      {/* Rotation */}
      <div>
        <label className="block text-gray-500 dark:text-gray-400 mb-0.5">
          Rotation: {sfx.rotation}°
        </label>
        <input
          type="range"
          min={-45}
          max={45}
          step={1}
          value={sfx.rotation}
          onChange={(e) => update({ rotation: Number(e.target.value) })}
          className="w-full accent-pink-500"
        />
      </div>

      {/* SkewX */}
      <div>
        <label className="block text-gray-500 dark:text-gray-400 mb-0.5">
          Skew X: {sfx.skewX}°
        </label>
        <input
          type="range"
          min={-45}
          max={45}
          step={1}
          value={sfx.skewX}
          onChange={(e) => update({ skewX: Number(e.target.value) })}
          className="w-full accent-pink-500"
        />
      </div>

      {/* ── Effects ──────────────────────────────────────────────────── */}
      <div className="pt-1 space-y-2">
        <p className="text-[10px] uppercase tracking-wide text-gray-400 dark:text-gray-500">Effects</p>

        {/* Gradient */}
        <SfxEffectSection
          title="Gradient"
          enabled={sfx.gradient.enabled}
          onToggle={(enabled) => update({ gradient: { ...sfx.gradient, enabled } })}
        >
          <div className="flex gap-3">
            <div className="flex-1">
              <label className="block text-gray-500 dark:text-gray-400 mb-0.5">From</label>
              <input
                type="color"
                value={sfx.gradient.from}
                onChange={(e) => update({ gradient: { ...sfx.gradient, from: e.target.value } })}
                className="w-full h-7 rounded cursor-pointer border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700"
              />
            </div>
            <div className="flex-1">
              <label className="block text-gray-500 dark:text-gray-400 mb-0.5">To</label>
              <input
                type="color"
                value={sfx.gradient.to}
                onChange={(e) => update({ gradient: { ...sfx.gradient, to: e.target.value } })}
                className="w-full h-7 rounded cursor-pointer border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700"
              />
            </div>
          </div>
          <SfxSlider
            label="Angle"
            suffix="°"
            value={sfx.gradient.angle}
            min={0}
            max={360}
            step={1}
            onChange={(angle) => update({ gradient: { ...sfx.gradient, angle } })}
          />
        </SfxEffectSection>

        {/* Outer glow */}
        <SfxEffectSection
          title="Outer glow"
          enabled={sfx.outerGlow.enabled}
          onToggle={(enabled) => update({ outerGlow: { ...sfx.outerGlow, enabled } })}
        >
          <div>
            <label className="block text-gray-500 dark:text-gray-400 mb-0.5">Color</label>
            <input
              type="color"
              value={sfx.outerGlow.color}
              onChange={(e) => update({ outerGlow: { ...sfx.outerGlow, color: e.target.value } })}
              className="w-full h-7 rounded cursor-pointer border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700"
            />
          </div>
          <SfxSlider
            label="Blur"
            value={sfx.outerGlow.blur}
            min={0}
            max={40}
            step={1}
            onChange={(blur) => update({ outerGlow: { ...sfx.outerGlow, blur } })}
          />
          <SfxSlider
            label="Opacity"
            value={sfx.outerGlow.opacity}
            min={0}
            max={1}
            step={0.05}
            onChange={(opacity) => update({ outerGlow: { ...sfx.outerGlow, opacity } })}
          />
        </SfxEffectSection>

        {/* Motion blur */}
        <SfxEffectSection
          title="Motion blur"
          enabled={sfx.motionBlur.enabled}
          onToggle={(enabled) => update({ motionBlur: { ...sfx.motionBlur, enabled } })}
        >
          <SfxSlider
            label="Angle"
            suffix="°"
            value={sfx.motionBlur.angle}
            min={0}
            max={360}
            step={1}
            onChange={(angle) => update({ motionBlur: { ...sfx.motionBlur, angle } })}
          />
          <SfxSlider
            label="Distance"
            value={sfx.motionBlur.distance}
            min={0}
            max={40}
            step={1}
            onChange={(distance) => update({ motionBlur: { ...sfx.motionBlur, distance } })}
          />
          <SfxSlider
            label="Opacity"
            value={sfx.motionBlur.opacity}
            min={0}
            max={1}
            step={0.05}
            onChange={(opacity) => update({ motionBlur: { ...sfx.motionBlur, opacity } })}
          />
        </SfxEffectSection>

        {/* Extrude */}
        <SfxEffectSection
          title="Extrude (3D)"
          enabled={!!sfx.extrude?.enabled}
          onToggle={(enabled) =>
            update({
              extrude: {
                color: sfx.extrude?.color ?? '#000000',
                depth: sfx.extrude?.depth ?? 6,
                angle: sfx.extrude?.angle ?? 45,
                enabled,
              },
            })
          }
        >
          <div>
            <label className="block text-gray-500 dark:text-gray-400 mb-0.5">Color</label>
            <input
              type="color"
              value={sfx.extrude?.color ?? '#000000'}
              onChange={(e) =>
                update({
                  extrude: {
                    color: e.target.value,
                    depth: sfx.extrude?.depth ?? 6,
                    angle: sfx.extrude?.angle ?? 45,
                    enabled: true,
                  },
                })
              }
              className="w-full h-7 rounded cursor-pointer border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700"
            />
          </div>
          <SfxSlider
            label="Depth"
            value={sfx.extrude?.depth ?? 6}
            min={0}
            max={30}
            step={1}
            onChange={(depth) =>
              update({
                extrude: {
                  color: sfx.extrude?.color ?? '#000000',
                  angle: sfx.extrude?.angle ?? 45,
                  depth,
                  enabled: true,
                },
              })
            }
          />
          <SfxSlider
            label="Angle"
            suffix="°"
            value={sfx.extrude?.angle ?? 45}
            min={0}
            max={360}
            step={1}
            onChange={(angle) =>
              update({
                extrude: {
                  color: sfx.extrude?.color ?? '#000000',
                  depth: sfx.extrude?.depth ?? 6,
                  angle,
                  enabled: true,
                },
              })
            }
          />
        </SfxEffectSection>
      </div>

      {/* ── Warp ─────────────────────────────────────────────────────── */}
      <div className="pt-1 space-y-2">
        <p className="text-[10px] uppercase tracking-wide text-gray-400 dark:text-gray-500">Warp</p>
        <div>
          <label className="block text-gray-500 dark:text-gray-400 mb-0.5">Type</label>
          <select
            value={warp.type}
            onChange={(e) => {
              const type = e.target.value as SfxWarp['type'];
              update({ warp: { ...warp, type } });
            }}
            className="w-full px-2 py-1 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded text-sm text-gray-800 dark:text-gray-200 focus:outline-none focus:ring-1 focus:ring-pink-400"
          >
            <option value="none">None</option>
            <option value="arc">Arc</option>
            <option value="bulge">Bulge</option>
            <option value="wave">Wave</option>
            <option value="ripple">Ripple</option>
          </select>
        </div>
        {warp.type !== 'none' && (
          <>
            <SfxSlider
              label="Amount"
              value={warp.amount}
              min={0}
              max={1}
              step={0.01}
              onChange={(amount) => update({ warp: { ...warp, amount } })}
            />
            {showFrequency && (
              <SfxSlider
                label="Frequency"
                value={warp.frequency ?? 1}
                min={0.5}
                max={8}
                step={0.5}
                onChange={(frequency) => update({ warp: { ...warp, frequency } })}
              />
            )}
          </>
        )}
      </div>

      {/* Owner panel */}
      <div>
        <label className="block text-gray-500 dark:text-gray-400 mb-0.5">Anchored to panel</label>
        <select
          value={sfx.ownerPanelIndex}
          onChange={(e) => update({ ownerPanelIndex: Number(e.target.value) })}
          className="w-full px-2 py-1 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded text-sm text-gray-800 dark:text-gray-200 focus:outline-none focus:ring-1 focus:ring-pink-400"
        >
          {panels.map((p) => (
            <option key={p.panelIndex} value={p.panelIndex}>
              Panel {p.panelIndex + 1} (page {p.pageIndex + 1})
            </option>
          ))}
        </select>
      </div>
    </div>
  );
}

/**
 * SFX / onomatopoeia authoring rail. Docks directly beside the preview (its own
 * scroll pane) so editing controls and the live result stay on screen together.
 * SFX flow as compact chips up top; the selected one's editor renders below.
 */
function SfxSection({
  sfxItems,
  hiddenBubbleIds,
  selectedSfxId,
  setSelectedSfxId,
  panels,
  onClose,
  onAdd,
  onToggleHidden,
  onDelete,
  onUpdate,
  onScheduleSave,
}: {
  sfxItems: SfxItem[];
  hiddenBubbleIds: string[];
  selectedSfxId: string | null;
  setSelectedSfxId: (id: string | null) => void;
  panels: ComposerPanel[];
  onClose: () => void;
  onAdd: () => void;
  onToggleHidden: (id: string) => void;
  onDelete: (id: string) => void;
  onUpdate: (id: string, patch: Partial<Omit<SfxItem, 'id'>>) => void;
  onScheduleSave: () => void;
}) {
  const selected = sfxItems.find((s) => s.id === selectedSfxId) ?? null;
  const selectedHidden = selected ? hiddenBubbleIds.includes(selected.id) : false;

  return (
    <div className="lg:overflow-y-auto lg:pr-1">
      <div className="flex items-center justify-between mb-2">
        <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-300">
          SFX
          <span className="ml-2 text-[11px] font-normal text-gray-400">
            edits show live in the preview →
          </span>
        </h3>
        <button
          onClick={onClose}
          title="Close the SFX editor"
          className="text-[11px] px-2 py-0.5 text-gray-600 dark:text-gray-300 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded hover:bg-gray-50 dark:hover:bg-gray-600"
        >
          Close
        </button>
      </div>

      {/* Chip row: add + selectable SFX. */}
      <div className="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          onClick={onAdd}
          className="px-2 py-1 text-[11px] font-medium text-pink-700 dark:text-pink-300 bg-pink-50 dark:bg-pink-900/20 border border-pink-200 dark:border-pink-700 rounded-md hover:bg-pink-100 dark:hover:bg-pink-900/40"
        >
          + Add
        </button>
        {sfxItems.map((sfx) => {
          const isHidden = hiddenBubbleIds.includes(sfx.id);
          const isSelected = selectedSfxId === sfx.id;
          return (
            <button
              key={sfx.id}
              type="button"
              onClick={() => setSelectedSfxId(isSelected ? null : sfx.id)}
              title={sfx.text}
              className={`max-w-[120px] truncate px-2 py-1 text-[11px] rounded-md border ${
                isSelected
                  ? 'bg-pink-500 text-white border-pink-500'
                  : 'bg-white dark:bg-gray-800 text-gray-700 dark:text-gray-300 border-gray-200 dark:border-gray-700 hover:border-pink-300 dark:hover:border-pink-700'
              } ${isHidden ? 'opacity-50 line-through' : ''}`}
            >
              {sfx.text || '(empty)'}
            </button>
          );
        })}
      </div>

      {sfxItems.length === 0 && (
        <p className="text-[11px] text-gray-400 text-center py-3">
          No SFX yet. Click &quot;+ Add&quot; to add onomatopoeia text.
        </p>
      )}

      {/* Editor for the selected SFX. */}
      {selected && (
        <div className="mt-3 border border-pink-200 dark:border-pink-800/60 rounded-lg overflow-hidden">
          <div className="flex items-center gap-2 px-2 py-1.5 bg-pink-50 dark:bg-pink-900/20">
            <span className="flex-1 truncate text-xs font-semibold text-pink-700 dark:text-pink-300">
              {selected.text || '(empty)'}
            </span>
            <button
              type="button"
              title={selectedHidden ? 'Show in preview' : 'Hide from preview'}
              onClick={() => onToggleHidden(selected.id)}
              className={`text-[10px] px-1.5 py-0.5 rounded border ${
                selectedHidden
                  ? 'border-gray-300 dark:border-gray-600 text-gray-400 dark:text-gray-500'
                  : 'border-pink-300 dark:border-pink-700 text-pink-600 dark:text-pink-400'
              } hover:opacity-80`}
            >
              {selectedHidden ? 'show' : 'hide'}
            </button>
            <button
              type="button"
              title="Delete SFX"
              onClick={() => {
                onDelete(selected.id);
                onScheduleSave();
                setSelectedSfxId(null);
              }}
              className="text-[10px] px-1.5 py-0.5 rounded border border-red-300 dark:border-red-700 text-red-500 dark:text-red-400 hover:opacity-80"
            >
              delete
            </button>
          </div>
          <SfxEditor
            sfx={selected}
            panels={panels}
            onUpdate={(patch) => onUpdate(selected.id, patch)}
            onScheduleSave={onScheduleSave}
          />
        </div>
      )}
    </div>
  );
}

/**
 * A controlled numeric setting input that lets the user type freely.
 *
 * The naive `value={n} onChange={Math.max(min, Number(...))}` pattern clamps to
 * the minimum on every keystroke and writes it straight back into a controlled
 * value, so clearing the field (`Number('')===0`) or typing any partial value
 * below `min` snaps back instantly — the user can't type, only use the spinners.
 *
 * Instead we keep a local draft string while editing and only clamp + commit on
 * blur / Enter. The draft re-syncs whenever the external value changes (spinner
 * steps, resets), so the field still reflects programmatic updates.
 */
function NumberInput({
  value,
  min,
  max,
  step,
  onCommit,
  className,
}: {
  value: number;
  min: number;
  max: number;
  step?: number;
  onCommit: (n: number) => void;
  className?: string;
}) {
  const [draft, setDraft] = useState(String(value));

  useEffect(() => {
    setDraft(String(value));
  }, [value]);

  const commit = useCallback(() => {
    const n = Number(draft);
    if (draft.trim() === '' || Number.isNaN(n)) {
      setDraft(String(value)); // revert invalid/empty input
      return;
    }
    const clamped = Math.min(max, Math.max(min, n));
    onCommit(clamped);
    setDraft(String(clamped));
  }, [draft, value, min, max, onCommit]);

  return (
    <input
      type="number"
      min={min}
      max={max}
      step={step}
      value={draft}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === 'Enter') (e.target as HTMLInputElement).blur();
      }}
      className={className}
    />
  );
}

export default function WebtoonComposer() {
  const { currentProjectId } = useMithril();
  const projectId = currentProjectId || '';

  const {
    state,
    dispatch,
    orderedPanels,
    originalPages,
    previewDataUrl,
    exportPreviewDataUrl,
    setExportPreviewActive,
    previewScale,
    sliceBoundaries,
    previewFresh,
    currentPage,
    pageCount,
    goToPage,
    setPreviewContainerWidth,
    bubbleOverlays,
    panelOverlays,
    reloadAndStitch,
    sliceAndExport,
    downloadZip,
    reorderPanels,
    moveBubbleFromPreview,
    resizeBubble,
    commitPanelTransform,
    renderPanelDragPreview,
    setPanelBorder,
    resetPanelOverrides,
    hasPanelOverrides,
    canvasSectionColors,
    setCanvasSectionColor,
    resetCanvasSectionColors,
    hasCanvasSectionColors,
    scheduleOverrideSave,
    resetBubbleOverrides,
    clearHiddenBubbles,
    toggleBubbleHidden,
    hasOverrides,
    hasResults,
    sfxItems,
    addSfx,
    updateSfx,
    deleteSfx,
    scheduleSfxSave,
    recropBubble,
    restoredScrollTop,
    clearRestoredScrollTop,
    savePreviewScrollTop,
    savePreviewCache,
    isSavingPreview,
  } = useWebtoonComposer({ projectId });

  const {
    gutterPx,
    backgroundColor,
    perPanelPadding,
    webtoonWidth,
    panelsPerPage,
    isLoading,
    isStitching,
    isExporting,
    statusMessage,
    slices,
    hiddenBubbleIds,
  } = state;

  const [dragIndex, setDragIndex] = useState<number | null>(null);
  // Multi-select for panels in the Preview: shift/ctrl/cmd-click adds/removes
  // a panel from the selection; dragging any selected panel moves the whole
  // selection together, dragging an unselected panel moves it alone (and
  // collapses the selection to just that panel).
  const [selectedPanelIndices, setSelectedPanelIndices] = useState<number[]>([]);
  const selectedPanelIndicesRef = useRef<number[]>([]);
  useEffect(() => {
    selectedPanelIndicesRef.current = selectedPanelIndices;
  }, [selectedPanelIndices]);
  // Live broadcast of an in-progress group drag's offset, so every selected
  // panel (not just the one under the pointer) renders the same ghost delta.
  const [groupMove, setGroupMove] = useState<{ indices: number[]; dx: number; dy: number } | null>(
    null
  );

  const clearSelection = useCallback(() => setSelectedPanelIndices([]), []);

  const selectPanel = useCallback((panelIndex: number, additive: boolean) => {
    setSelectedPanelIndices((prev) => {
      if (!additive) return [panelIndex];
      return prev.includes(panelIndex)
        ? prev.filter((i) => i !== panelIndex)
        : [...prev, panelIndex];
    });
  }, []);

  // Decides single vs group drag when a panel-drag crosses the move threshold.
  // Collapses the selection to just panelIndex when it isn't part of an
  // existing multi-panel selection. Returns the indices that will move together.
  const beginPanelDrag = useCallback((panelIndex: number): number[] => {
    const current = selectedPanelIndicesRef.current;
    if (current.includes(panelIndex) && current.length > 1) return current;
    setSelectedPanelIndices([panelIndex]);
    return [panelIndex];
  }, []);

  const handlePanelGroupDragEnd = useCallback(
    (indices: number[], dxPreview: number, dyPreview: number) => {
      const ps = previewScale || 1;
      const dxStrip = dxPreview / ps;
      const dyStrip = dyPreview / ps;
      for (const panelIndex of indices) {
        const existing = state.panelOverrides[panelIndex];
        const offsetX = (existing?.offsetX ?? 0) + dxStrip;
        const offsetY = (existing?.offsetY ?? 0) + dyStrip;
        commitPanelTransform(panelIndex, { offsetX, offsetY });
      }
      setGroupMove(null);
    },
    [previewScale, state.panelOverrides, commitPanelTransform]
  );

  const [selectedSfxId, setSelectedSfxId] = useState<string | null>(null);
  const [sfxOpen, setSfxOpen] = useState(false);
  // Show/hide the read-only original-page reference column beside the preview.
  const [showOriginal, setShowOriginal] = useState(true);
  // Popup showing the baked "export preview" — the current slice exactly as
  // Slice & Export writes it (bubbles + SFX baked in) — with zoom controls.
  const [showExportModal, setShowExportModal] = useState(false);
  // Zoom factor for the export popup: image width = webtoonWidth × exportZoom.
  const [exportZoom, setExportZoom] = useState(0.5);

  // Close the export popup on Escape (and stop its render loop).
  useEffect(() => {
    if (!showExportModal) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setShowExportModal(false);
        setExportPreviewActive(false);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [showExportModal, setExportPreviewActive]);
  const [editingState, setEditingState] = useState<{ bubbleId: string; pageIndex: number } | null>(null);
  const [jumpDraft, setJumpDraft] = useState('');

  // The preview viewport, measured so the hook can fit the current page to its
  // width (downscale-only). A ResizeObserver keeps the display scale current as
  // the layout/window changes.
  const previewBoxRef = useRef<HTMLDivElement>(null);
  const previewScrollRef = useRef<HTMLDivElement>(null);
  // The preview box only mounts once panels exist; gate the observer on that so
  // it (re)attaches when the box appears, not just on first mount.
  const previewBoxMounted = !isLoading && orderedPanels.length > 0;
  useEffect(() => {
    const el = previewBoxRef.current;
    if (!el) return;
    // clientWidth includes the box's p-3 (12px) horizontal padding; subtract it
    // so the fitted page never overflows the padded content area.
    const report = () => setPreviewContainerWidth(Math.max(1, el.clientWidth - 24));
    report();
    const ro = new ResizeObserver(report);
    ro.observe(el);
    return () => ro.disconnect();
  }, [setPreviewContainerWidth, previewBoxMounted]);

  useEffect(() => {
    previewScrollRef.current?.scrollTo({ top: 0, behavior: 'instant' });
  }, [currentPage]);

  // Clear panel selection whenever the visible page changes — a selection
  // spanning panels no longer on screen would be confusing to drag.
  useEffect(() => {
    clearSelection();
  }, [currentPage, clearSelection]);

  // Clear panel selection on Escape (mirrors the export-modal Escape handler).
  useEffect(() => {
    if (selectedPanelIndices.length === 0) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') clearSelection();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [selectedPanelIndices.length, clearSelection]);

  // Restore the last scroll position when the preview is rehydrated from cache.
  useEffect(() => {
    if (!restoredScrollTop) return;
    const el = previewScrollRef.current;
    if (!el) return;
    el.scrollTo({ top: restoredScrollTop, behavior: 'instant' });
    clearRestoredScrollTop();
  }, [restoredScrollTop, clearRestoredScrollTop]);

  // Persist scroll position to the render cache while the user scrolls.
  const scrollSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const handlePreviewScroll = useCallback(() => {
    const top = previewScrollRef.current?.scrollTop ?? 0;
    if (scrollSaveTimerRef.current) clearTimeout(scrollSaveTimerRef.current);
    scrollSaveTimerRef.current = setTimeout(() => savePreviewScrollTop(top), 150);
  }, [savePreviewScrollTop]);

  const handleDrop = useCallback(
    (toIndex: number) => {
      if (dragIndex !== null && dragIndex !== toIndex) {
        reorderPanels(dragIndex, toIndex);
      }
      setDragIndex(null);
    },
    [dragIndex, reorderPanels]
  );

  const handleAddSfx = useCallback(() => {
    const id = crypto.randomUUID();
    addSfx(createDefaultSfxItem({ id, ownerPanelIndex: orderedPanels[0]?.panelIndex ?? 0 }));
    setSelectedSfxId(id);
    setSfxOpen(true);
  }, [addSfx, orderedPanels]);

  const busy = isStitching || isExporting;

  // Build a lookup from sfx.id → SfxItem for the DraggableBubble render.
  const sfxById = new Map<string, SfxItem>(sfxItems.map((s) => [s.id, s]));

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="text-center">
        <h2 className="text-2xl font-bold text-gray-800 dark:text-gray-200">
          Webtoon Composer
        </h2>
        <p className="text-gray-500 dark:text-gray-400 text-sm mt-1">
          Stitch reframed panels and bubbles into a sliced, upload-ready webtoon
        </p>
      </div>

      {/* Config bar */}
      <div className="p-4 bg-gray-50 dark:bg-gray-800/50 border border-gray-200 dark:border-gray-700 rounded-lg">
        <div className="flex items-end gap-3">
          <div className="flex-1 min-w-0">
            <label className="block text-xs font-medium text-gray-600 dark:text-gray-400 mb-1">
              Width (px)
            </label>
            <NumberInput
              min={200}
              max={2000}
              step={20}
              value={webtoonWidth}
              onCommit={(webtoonWidth) =>
                dispatch({ type: 'SET_CONFIG', webtoonWidth })
              }
              className="w-full px-2 py-1 text-xs bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md text-gray-800 dark:text-gray-200 focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div className="flex-1 min-w-0">
            <label className="block text-xs font-medium text-gray-600 dark:text-gray-400 mb-1">
              Gutter (px)
            </label>
            <NumberInput
              min={0}
              max={500}
              step={1}
              value={gutterPx}
              onCommit={(gutterPx) =>
                dispatch({ type: 'SET_CONFIG', gutterPx })
              }
              className="w-full px-2 py-1 text-xs bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md text-gray-800 dark:text-gray-200 focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div className="flex-1 min-w-0">
            <label className="block text-xs font-medium text-gray-600 dark:text-gray-400 mb-1">
              Padding (px)
            </label>
            <NumberInput
              min={0}
              max={500}
              step={1}
              value={perPanelPadding}
              onCommit={(perPanelPadding) =>
                dispatch({ type: 'SET_CONFIG', perPanelPadding })
              }
              className="w-full px-2 py-1 text-xs bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md text-gray-800 dark:text-gray-200 focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div className="flex-1 min-w-0">
            <label className="block text-xs font-medium text-gray-600 dark:text-gray-400 mb-1">
              Panels/Page
            </label>
            <NumberInput
              min={1}
              max={50}
              step={1}
              value={panelsPerPage}
              onCommit={(panelsPerPage) =>
                dispatch({ type: 'SET_CONFIG', panelsPerPage })
              }
              className="w-full px-2 py-1 text-xs bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md text-gray-800 dark:text-gray-200 focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div className="flex-none w-16">
            <label className="block text-xs font-medium text-gray-600 dark:text-gray-400 mb-1">
              BG Color
            </label>
            <input
              type="color"
              value={backgroundColor}
              onChange={(e) =>
                dispatch({ type: 'SET_CONFIG', backgroundColor: e.target.value })
              }
              className="w-full h-[26px] px-1 py-0.5 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md cursor-pointer"
            />
          </div>
        </div>
      </div>

      {/* Action bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 p-3 bg-gray-50 dark:bg-gray-800/50 border border-gray-200 dark:border-gray-700 rounded-lg">
        <div className="flex items-center gap-3 flex-wrap">
          <span className="text-sm text-gray-600 dark:text-gray-400">
            {orderedPanels.length} panels
          </span>
          {sliceBoundaries.length > 0 && (
            <span className="text-xs text-gray-500 dark:text-gray-500">
              {sliceBoundaries.length} slice(s) computed
            </span>
          )}
          {slices.length > 0 && (
            <span className="text-xs bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-400 px-2 py-0.5 rounded-full">
              {slices.length} exported
            </span>
          )}
          {statusMessage && (
            <span className="text-xs text-gray-500 dark:text-gray-400">
              {statusMessage}
            </span>
          )}
          {!previewFresh && orderedPanels.length > 0 && !busy && (
            <span className="text-xs text-amber-600 dark:text-amber-400">
              Re-stitch needed
            </span>
          )}
          {orderedPanels.length > 0 &&
            (orderedPanels.length < 70 || orderedPanels.length > 80) && (
              <span className="text-xs text-amber-600 dark:text-amber-400">
                Episode has {orderedPanels.length} panels (target 70-80)
              </span>
            )}
          {sliceBoundaries.length > 0 &&
            (() => {
              const capped = sliceBoundaries.filter((b) => b.heightCapped).length;
              return capped > 0 ? (
                <span className="text-xs text-amber-600 dark:text-amber-400">
                  {capped} page(s) cut early — panels too tall for max height limit
                </span>
              ) : null;
            })()}
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setSfxOpen((v) => !v)}
            aria-expanded={sfxOpen}
            className={`px-3 py-1.5 text-xs font-medium rounded-md border flex items-center gap-1.5 ${
              sfxOpen
                ? 'text-pink-700 dark:text-pink-300 bg-pink-100 dark:bg-pink-900/40 border-pink-300 dark:border-pink-700'
                : 'text-pink-700 dark:text-pink-300 bg-pink-50 dark:bg-pink-900/20 border-pink-200 dark:border-pink-700 hover:bg-pink-100 dark:hover:bg-pink-900/40'
            }`}
          >
            SFX / Onomatopoeia ({sfxItems.length})
            <span className="text-[9px]">{sfxOpen ? '▲' : '▼'}</span>
          </button>
          {hasResults && (
            <button
              onClick={downloadZip}
              disabled={busy}
              className="px-3 py-1.5 text-xs font-medium text-gray-700 dark:text-gray-300 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md hover:bg-gray-50 dark:hover:bg-gray-600 disabled:opacity-50"
            >
              Download ZIP
            </button>
          )}
          <button
            onClick={reloadAndStitch}
            disabled={busy || isLoading}
            title="Re-pull the latest panels from WebtoonReframe (picks up reframe edits made since this was opened), then compose the strip"
            className="px-3 py-1.5 text-xs font-medium text-purple-700 dark:text-purple-300 bg-purple-50 dark:bg-purple-900/20 border border-purple-200 dark:border-purple-700 rounded-md hover:bg-purple-100 dark:hover:bg-purple-900/40 disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-1.5"
          >
            {(isLoading || isStitching) && (
              <span className="w-3 h-3 border border-purple-500 border-t-transparent rounded-full animate-spin inline-block" />
            )}
            Reload &amp; Stitch
          </button>
          <button
            onClick={sliceAndExport}
            disabled={busy || orderedPanels.length === 0 || !previewFresh}
            title={!previewFresh ? 'Reload & Stitch first to refresh the slice plan' : undefined}
            className="px-4 py-1.5 text-xs font-medium text-white bg-blue-500 hover:bg-blue-600 rounded-md disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-1.5"
          >
            {isExporting && (
              <span className="w-3 h-3 border border-white border-t-transparent rounded-full animate-spin inline-block" />
            )}
            Slice &amp; Export
          </button>
        </div>
      </div>

      {/* Empty / content */}
      {isLoading ? (
        <div className="flex flex-col items-center justify-center py-16 text-gray-500 dark:text-gray-400">
          <div className="w-8 h-8 border-2 border-blue-500 border-t-transparent rounded-full animate-spin" />
          <p className="text-sm mt-3">Loading reframed panels…</p>
        </div>
      ) : orderedPanels.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-16 text-gray-500 dark:text-gray-400">
          <p className="text-lg">No reframed panels found.</p>
          <p className="text-sm mt-1">
            Complete the Webtoon Reframe step first.
          </p>
        </div>
      ) : (
        <div
          className={`grid grid-cols-1 gap-6 lg:h-[80vh] ${
            sfxOpen
              ? 'lg:grid-cols-[170px_minmax(300px,1.6fr)_minmax(0,3fr)]'
              : showOriginal
                ? 'lg:grid-cols-[170px_minmax(0,2fr)_minmax(0,3fr)]'
                : 'lg:grid-cols-[170px_minmax(0,3fr)]'
          }`}
        >
          {/* Panel list (drag to reorder) */}
          <div className="lg:overflow-y-auto lg:pr-1">
            <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-300 mb-1">
              Reading Order
              <span className="ml-2 text-[11px] font-normal text-gray-400">
                drag to reorder
              </span>
            </h3>
            <div className="flex items-center justify-between mb-2">
              <span className="text-[10px] text-gray-400 dark:text-gray-500">
                ▦ swatch = canvas section colour (stays fixed)
              </span>
              {hasCanvasSectionColors && (
                <button
                  onClick={resetCanvasSectionColors}
                  title="Clear all canvas section colours"
                  className="text-[10px] px-1.5 py-0.5 text-gray-600 dark:text-gray-300 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded hover:bg-gray-50 dark:hover:bg-gray-600"
                >
                  Reset section colours
                </button>
              )}
            </div>
            <div className="space-y-2">
              {orderedPanels.map((panel, position) => {
                // The swatch controls the fixed canvas SECTION at this position,
                // not the panel — colours are keyed by section index, so they
                // stay in place when panels are reordered/moved.
                const override = canvasSectionColors[position];
                return (
                  <PanelRow
                    key={panel.panelIndex}
                    panel={panel}
                    position={position}
                    isDragging={dragIndex === position}
                    bgColor={override ?? backgroundColor}
                    bgIsDefault={!override}
                    defaultBgColor={backgroundColor}
                    onBgChange={(color) => setCanvasSectionColor(position, color)}
                    borderWidth={state.panelOverrides[panel.panelIndex]?.borderWidth ?? 0}
                    borderColor={state.panelOverrides[panel.panelIndex]?.borderColor ?? '#000000'}
                    borderSides={state.panelOverrides[panel.panelIndex]?.borderSides ?? 'top-bottom'}
                    borderTarget={state.panelOverrides[panel.panelIndex]?.borderTarget ?? 'art'}
                    onBorderChange={(w, c, s, t) => setPanelBorder(panel.panelIndex, w, c, s, t)}
                    onDragStart={() => setDragIndex(position)}
                    onDragOver={(e) => e.preventDefault()}
                    onDrop={() => handleDrop(position)}
                    onDragEnd={() => setDragIndex(null)}
                  />
                );
              })}
            </div>
          </div>

          {/* SFX authoring rail — docks beside the preview so edits show live. */}
          {sfxOpen && (
            <SfxSection
              sfxItems={sfxItems}
              hiddenBubbleIds={hiddenBubbleIds}
              selectedSfxId={selectedSfxId}
              setSelectedSfxId={setSelectedSfxId}
              panels={orderedPanels}
              onClose={() => setSfxOpen(false)}
              onAdd={handleAddSfx}
              onToggleHidden={toggleBubbleHidden}
              onDelete={deleteSfx}
              onUpdate={updateSfx}
              onScheduleSave={scheduleSfxSave}
            />
          )}

          {/* Original-page reference (read-only placement guide) */}
          {showOriginal && !sfxOpen && (
            <div className="lg:overflow-y-auto lg:pr-1">
              <div className="flex items-center justify-between mb-2">
                <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-300">
                  Original
                </h3>
                <button
                  onClick={() => setShowOriginal(false)}
                  title="Hide the original-page reference"
                  className="text-[11px] px-2 py-0.5 text-gray-600 dark:text-gray-300 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded hover:bg-gray-50 dark:hover:bg-gray-600"
                >
                  Hide
                </button>
              </div>
              <OriginalPageColumn
                pages={originalPages}
                onEditBubble={(bubbleId, pageIndex) => setEditingState({ bubbleId, pageIndex })}
              />
            </div>
          )}

          {/* Live preview + draggable bubble overlay + slice boundaries */}
          <div ref={previewScrollRef} onScroll={handlePreviewScroll} className="lg:overflow-y-auto lg:scrollbar-hide">
            <div className="flex items-center justify-between mb-2">
              <div className="flex items-center gap-3">
                <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-300">
                  Preview
                  {pageCount > 0 && (
                    <span className="ml-2 text-[11px] font-normal text-gray-400">
                      page {currentPage + 1} / {pageCount} (original size)
                    </span>
                  )}
                </h3>
                {pageCount > 0 && (
                  <button
                    type="button"
                    onClick={() => {
                      setShowExportModal(true);
                      setExportPreviewActive(true);
                    }}
                    title="Open a zoomable popup showing the current slice exactly as Slice & Export writes it"
                    className="text-[11px] px-2 py-0.5 rounded border text-emerald-700 dark:text-emerald-300 bg-emerald-50 dark:bg-emerald-900/20 border-emerald-200 dark:border-emerald-700 hover:bg-emerald-100 dark:hover:bg-emerald-900/40 flex items-center gap-1"
                  >
                    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" fill="currentColor" className="w-3 h-3">
                      <path d="M6.5 1a5.5 5.5 0 0 1 4.383 8.823l3.896 3.897a.75.75 0 0 1-1.06 1.06l-3.897-3.896A5.5 5.5 0 1 1 6.5 1Zm0 1.5a4 4 0 1 0 0 8 4 4 0 0 0 0-8ZM6.5 4a.75.75 0 0 1 .75.75v1h1a.75.75 0 0 1 0 1.5h-1v1a.75.75 0 0 1-1.5 0v-1h-1a.75.75 0 0 1 0-1.5h1v-1A.75.75 0 0 1 6.5 4Z" />
                    </svg>
                    Export view
                  </button>
                )}
                {pageCount > 1 && (
                  <div className="flex items-center gap-1.5">
                    <label className="text-[10px] text-gray-400 whitespace-nowrap">Go to page</label>
                    <input
                      type="number"
                      min={1}
                      max={pageCount}
                      value={jumpDraft}
                      placeholder={`1–${pageCount}`}
                      onChange={(e) => setJumpDraft(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          const n = Number(jumpDraft);
                          if (!Number.isNaN(n) && n >= 1) goToPage(Math.min(pageCount - 1, n - 1));
                          setJumpDraft('');
                          (e.target as HTMLInputElement).blur();
                        }
                      }}
                      onBlur={() => {
                        const n = Number(jumpDraft);
                        if (jumpDraft.trim() && !Number.isNaN(n) && n >= 1) {
                          goToPage(Math.min(pageCount - 1, n - 1));
                        }
                        setJumpDraft('');
                      }}
                      className="w-16 px-1.5 py-0.5 text-xs bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded text-gray-700 dark:text-gray-300 focus:outline-none focus:ring-1 focus:ring-blue-500 [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none"
                    />
                  </div>
                )}
              </div>
              {!showOriginal && !sfxOpen && (
                <button
                  onClick={() => setShowOriginal(true)}
                  title="Show the original-page reference"
                  className="text-[11px] px-2 py-0.5 text-gray-600 dark:text-gray-300 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded hover:bg-gray-50 dark:hover:bg-gray-600"
                >
                  Show original
                </button>
              )}
              {hasOverrides && (
                <button
                  onClick={resetBubbleOverrides}
                  className="text-[11px] px-2 py-0.5 text-gray-600 dark:text-gray-300 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded hover:bg-gray-50 dark:hover:bg-gray-600"
                >
                  Reset bubble positions &amp; sizes
                </button>
              )}
              {hasPanelOverrides && (
                <button
                  onClick={resetPanelOverrides}
                  className="text-[11px] px-2 py-0.5 text-gray-600 dark:text-gray-300 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded hover:bg-gray-50 dark:hover:bg-gray-600"
                >
                  Reset panel sizes &amp; positions
                </button>
              )}
              {hiddenBubbleIds.length > 0 && (
                <button
                  onClick={clearHiddenBubbles}
                  className="text-[11px] px-2 py-0.5 text-gray-600 dark:text-gray-300 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded hover:bg-gray-50 dark:hover:bg-gray-600"
                >
                  Restore hidden bubbles ({hiddenBubbleIds.length})
                </button>
              )}
            </div>
            {bubbleOverlays.length > 0 && (
              <>
                <div className="flex items-center gap-3 mb-2 text-[11px] text-gray-400">
                  <span className="flex items-center gap-1">
                    <span
                      className="inline-block w-3 h-2 rounded-sm"
                      style={{ outline: '1px solid rgba(59,130,246,0.7)' }}
                    />
                    speech
                  </span>
                  <span className="flex items-center gap-1">
                    <span
                      className="inline-block w-3 h-2 rounded-sm"
                      style={{ outline: '1px solid rgba(139,92,246,0.75)' }}
                    />
                    thought
                  </span>
                  <span className="flex items-center gap-1">
                    <span
                      className="inline-block w-3 h-2 rounded-sm"
                      style={{ outline: '1px solid rgba(245,158,11,0.85)' }}
                    />
                    narration
                  </span>
                  <span className="flex items-center gap-1">
                    <span
                      className="inline-block w-3 h-2 rounded-sm"
                      style={{ outline: '1px solid rgba(236,72,153,0.85)' }}
                    />
                    sfx
                  </span>
                  <span className="flex items-center gap-1">
                    <span
                      className="inline-block w-3 h-2 rounded-sm"
                      style={{ outline: '1px solid rgba(16,185,129,0.8)' }}
                    />
                    panel (drag ✥ grip to move, corner to resize)
                  </span>
                  <span className="flex items-center gap-1">
                    <span
                      className="inline-block w-3 h-2 rounded-sm"
                      style={{ outline: '2px solid rgba(59,130,246,0.95)' }}
                    />
                    selected (shift/ctrl/cmd-click to multi-select, drag to move together, Esc to clear)
                  </span>
                </div>
              </>
            )}
            <div
              ref={previewBoxRef}
              className="border border-gray-200 dark:border-gray-700 rounded-lg bg-gray-100 dark:bg-gray-900 p-3 flex justify-center"
            >
              {previewDataUrl ? (
                <div
                  className="relative overflow-hidden"
                  onClick={(e) => {
                    // Native `click` bubbles from panel/bubble children even
                    // though their pointerdown handlers stopPropagation (that
                    // only stops the pointerdown dispatch, not the separate
                    // click dispatch that follows pointerup). Only clear the
                    // selection when the click lands on genuinely empty space
                    // (this container or the baked preview `<img>` itself),
                    // not when it bubbled up from a child overlay.
                    if (e.target === e.currentTarget || (e.target as Element).tagName === 'IMG') {
                      clearSelection();
                    }
                  }}
                  style={{
                    width: Math.round(webtoonWidth * previewScale),
                  }}
                >
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={previewDataUrl}
                    alt="Composed webtoon preview (panel art)"
                    draggable={false}
                    className="block w-full select-none"
                  />
                  {panelOverlays.map((overlay) => (
                    <DraggablePanel
                      key={`panel-${overlay.panelIndex}`}
                      overlay={overlay}
                      previewScale={previewScale}
                      containerWidth={Math.round(webtoonWidth * previewScale)}
                      containerHeight={Math.round(
                        (sliceBoundaries[currentPage]?.height ?? 0) * previewScale
                      )}
                      onDragStart={renderPanelDragPreview}
                      onCommit={commitPanelTransform}
                      isSelected={selectedPanelIndices.includes(overlay.panelIndex)}
                      onSelect={selectPanel}
                      onBeginDrag={beginPanelDrag}
                      onGroupDragMove={(dx, dy, indices) => setGroupMove({ indices, dx, dy })}
                      onGroupDragEnd={handlePanelGroupDragEnd}
                      groupMove={groupMove}
                    />
                  ))}
                  {bubbleOverlays.map((overlay) => (
                    <DraggableBubble
                      key={overlay.bubbleId}
                      overlay={overlay}
                      sfxItem={sfxById.get(overlay.bubbleId)}
                      previewScale={previewScale}
                      onMove={moveBubbleFromPreview}
                      onMoveEnd={
                        overlay.kind === 'sfx'
                          ? () => { scheduleOverrideSave(); scheduleSfxSave(); }
                          : scheduleOverrideSave
                      }
                      onHide={toggleBubbleHidden}
                      onTransform={updateSfx}
                      onTransformEnd={scheduleSfxSave}
                      onBubbleResize={resizeBubble}
                    />
                  ))}
                </div>
              ) : (
                <div className="py-16 text-center text-sm text-gray-400">
                  Click &quot;Reload &amp; Stitch&quot; to compose the strip.
                </div>
              )}
            </div>

            {/* Floating page pager — sticks to the bottom of the preview
                viewport so pages stay reachable without scrolling back to the
                top. Pages are WYSIWYG export slices. The wrapper ignores
                pointer events so it never blocks dragging panels/bubbles behind
                it; only the pill itself is interactive. */}
            {previewDataUrl && pageCount > 1 && (
              <div className="sticky bottom-3 z-30 flex justify-center pointer-events-none">
                <div className="pointer-events-auto inline-flex items-center gap-1 rounded-full bg-white/90 dark:bg-gray-800/90 backdrop-blur border border-gray-300 dark:border-gray-600 shadow-lg px-1.5 py-1">
                  <button
                    type="button"
                    onClick={() => goToPage(currentPage - 1)}
                    disabled={currentPage <= 0}
                    title="Previous page"
                    aria-label="Previous page"
                    className="px-2 py-0.5 text-sm font-medium text-gray-700 dark:text-gray-200 rounded-full hover:bg-gray-100 dark:hover:bg-gray-700 disabled:opacity-30 disabled:cursor-not-allowed"
                  >
                    ‹
                  </button>
                  <span className="px-1 text-xs text-gray-600 dark:text-gray-300 tabular-nums select-none">
                    {currentPage + 1} / {pageCount}
                  </span>
                  <button
                    type="button"
                    onClick={() => goToPage(currentPage + 1)}
                    disabled={currentPage >= pageCount - 1}
                    title="Next page"
                    aria-label="Next page"
                    className="px-2 py-0.5 text-sm font-medium text-gray-700 dark:text-gray-200 rounded-full hover:bg-gray-100 dark:hover:bg-gray-700 disabled:opacity-30 disabled:cursor-not-allowed"
                  >
                    ›
                  </button>
                </div>
              </div>
            )}

            {/* Floating save button — same sticky pattern as the page pager above */}
            {previewDataUrl && (
              <div className="sticky bottom-3 z-30 flex justify-end pr-3 pointer-events-none">
                <button
                  type="button"
                  onClick={savePreviewCache}
                  disabled={busy || isSavingPreview || !previewFresh}
                  title={!previewFresh ? 'Stitch first to enable save' : 'Persist this preview to S3 so it survives a page refresh'}
                  className="pointer-events-auto inline-flex items-center gap-1.5 rounded-full bg-white/90 dark:bg-gray-800/90 backdrop-blur border border-emerald-300 dark:border-emerald-700 shadow-lg px-3 py-1 text-xs font-medium text-emerald-700 dark:text-emerald-300 hover:bg-emerald-50 dark:hover:bg-emerald-900/40 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                  {isSavingPreview ? (
                    <span className="w-3 h-3 border border-emerald-500 border-t-transparent rounded-full animate-spin" />
                  ) : (
                    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" fill="currentColor" className="w-3 h-3">
                      <path d="M2.5 1A1.5 1.5 0 0 0 1 2.5v11A1.5 1.5 0 0 0 2.5 15h11a1.5 1.5 0 0 0 1.5-1.5V5.621a1.5 1.5 0 0 0-.44-1.06l-3.12-3.122A1.5 1.5 0 0 0 10.378 1H2.5Zm3 7.5a2.5 2.5 0 1 1 5 0 2.5 2.5 0 0 1-5 0ZM11 3a1 1 0 0 1 1 1v1.5a.5.5 0 0 1-.5.5h-7A.5.5 0 0 1 4 5.5V4a1 1 0 0 1 1-1h6Z" />
                    </svg>
                  )}
                  {isSavingPreview ? 'Saving…' : 'Save'}
                </button>
              </div>
            )}

            {/* Slice manifest list */}
            {/* {sliceBoundaries.length > 0 && (
              <div className="mt-3 space-y-1">
                {sliceBoundaries.map((b) => (
                  <div
                    key={b.index}
                    className="flex items-center justify-between text-[11px] text-gray-500 dark:text-gray-400 px-2 py-1 bg-gray-50 dark:bg-gray-800/60 rounded"
                  >
                    <span>Slice {b.index + 1}</span>
                    <span>
                      panels {b.startPanel + 1}–{b.endPanel + 1} · {b.height}px tall
                    </span>
                  </div>
                ))}
              </div>
            )} */}
          </div>
        </div>
      )}

      {/* Export preview popup — the current slice exactly as Slice & Export
          writes it (bubbles + SFX baked in), with zoom controls. */}
      {showExportModal && (() => {
        const close = () => {
          setShowExportModal(false);
          setExportPreviewActive(false);
        };
        const clampZoom = (z: number) => Math.min(4, Math.max(0.1, Number(z.toFixed(2))));
        return (
          <div
            className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4"
            role="dialog"
            aria-modal="true"
            aria-label="Export preview"
            onClick={close}
          >
           <div
             className="flex flex-col w-[min(90vw,640px)] h-[min(85vh,900px)] bg-white dark:bg-gray-800 rounded-xl shadow-2xl overflow-hidden"
             onClick={(e) => e.stopPropagation()}
           >
            {/* Toolbar */}
            <div
              className="flex items-center justify-between gap-3 px-4 py-2.5 bg-white dark:bg-gray-800 border-b border-gray-200 dark:border-gray-700 shadow-sm"
            >
              <div className="flex items-center gap-2 min-w-0">
                <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-100 truncate">
                  Export preview
                </h3>
              </div>
              <div className="flex items-center gap-1.5">
                {pageCount > 1 && (
                  <div className="flex items-center gap-1 mr-2">
                    <button
                      type="button"
                      onClick={() => goToPage(currentPage - 1)}
                      disabled={currentPage <= 0}
                      title="Previous slice"
                      className="px-2 py-1 text-sm text-gray-700 dark:text-gray-200 rounded hover:bg-gray-100 dark:hover:bg-gray-700 disabled:opacity-30 disabled:cursor-not-allowed"
                    >
                      ‹
                    </button>
                    <span className="text-xs tabular-nums text-gray-600 dark:text-gray-300 select-none">
                      {currentPage + 1} / {pageCount}
                    </span>
                    <button
                      type="button"
                      onClick={() => goToPage(currentPage + 1)}
                      disabled={currentPage >= pageCount - 1}
                      title="Next slice"
                      className="px-2 py-1 text-sm text-gray-700 dark:text-gray-200 rounded hover:bg-gray-100 dark:hover:bg-gray-700 disabled:opacity-30 disabled:cursor-not-allowed"
                    >
                      ›
                    </button>
                  </div>
                )}
                <button
                  type="button"
                  onClick={() => setExportZoom((z) => clampZoom(z - 0.25))}
                  title="Zoom out"
                  className="px-2.5 py-1 text-sm font-medium text-gray-700 dark:text-gray-200 bg-gray-100 dark:bg-gray-700 rounded hover:bg-gray-200 dark:hover:bg-gray-600"
                >
                  −
                </button>
                <span className="text-xs tabular-nums text-gray-600 dark:text-gray-300 w-12 text-center select-none">
                  {Math.round(exportZoom * 100)}%
                </span>
                <button
                  type="button"
                  onClick={() => setExportZoom((z) => clampZoom(z + 0.25))}
                  title="Zoom in"
                  className="px-2.5 py-1 text-sm font-medium text-gray-700 dark:text-gray-200 bg-gray-100 dark:bg-gray-700 rounded hover:bg-gray-200 dark:hover:bg-gray-600"
                >
                  +
                </button>
                <button
                  type="button"
                  onClick={() => setExportZoom(0.5)}
                  title="Reset zoom"
                  className="ml-1 px-2 py-1 text-[11px] font-medium text-gray-700 dark:text-gray-200 bg-gray-100 dark:bg-gray-700 rounded hover:bg-gray-200 dark:hover:bg-gray-600"
                >
                  Reset
                </button>
                <button
                  type="button"
                  onClick={close}
                  title="Close (Esc)"
                  className="ml-2 px-2.5 py-1 text-sm font-medium text-white bg-red-600 hover:bg-gray-700 rounded"
                >
                  ✕
                </button>
              </div>
            </div>

            {/* Scrollable canvas area */}
            <div className="flex-1 overflow-auto p-6 flex justify-center items-start bg-gray-100 dark:bg-gray-900">
              {exportPreviewDataUrl ? (
                <div className="shadow-2xl" style={{ width: Math.round(webtoonWidth * exportZoom) }}>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={exportPreviewDataUrl}
                    alt={`Export preview of slice ${currentPage + 1}`}
                    draggable={false}
                    className="block w-full select-none"
                  />
                </div>
              ) : (
                <div className="mt-24 flex flex-col items-center gap-3 text-gray-500 dark:text-gray-400">
                  <span className="w-8 h-8 border-2 border-current border-t-transparent rounded-full animate-spin" />
                  <span className="text-sm">Rendering export preview…</span>
                </div>
              )}
            </div>
           </div>
          </div>
        );
      })()}

      {editingState && (() => {
        const page = originalPages.find((p) => p.pageIndex === editingState.pageIndex);
        const bubble = page?.bubbles.find((b) => b.id === editingState.bubbleId) as OriginalPageBubble | undefined;
        if (!page || !bubble) return null;
        return (
          <BubbleMaskEditor
            pageSrc={page.src}
            bubble={bubble}
            onSave={async (blob, bboxNatural) => {
              await recropBubble(editingState.bubbleId, editingState.pageIndex, blob, bboxNatural);
              setEditingState(null);
            }}
            onCancel={() => setEditingState(null)}
          />
        );
      })()}
    </div>
  );
}
