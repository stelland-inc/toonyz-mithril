"use client";

import React, { useState, useCallback, useRef } from 'react';
import type { PanelOverlay } from './types';

/**
 * A panel overlay rendered over the baked preview. The panel itself is drawn
 * into the preview canvas, so during a drag we show a live ghost (CSS transform
 * on this box) and only commit on release — the parent then re-stitches so the
 * baked art moves and panels below re-stack. The large box is pointer-events
 * transparent (so bubbles stay clickable); only the move/resize grips capture.
 */
export function DraggablePanel({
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

