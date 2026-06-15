"use client";

import React, { useState, useCallback, useRef, useEffect, useMemo } from 'react';
import type { CSSProperties } from 'react';
import { useWebtoonComposer } from './useWebtoonComposer';
import { useMithril } from '../../MithrilContext';
import { resolveS3Url } from '../../services/s3/images';
import type { BubbleOverlay, ComposerPanel, SfxItem, SfxWarp } from './types';
import { SFX_FONTS, createDefaultSfxItem } from './types';
import { buildSfxPreviewStyle, getSfxRaster, sfxRasterHash } from './sfxRenderer';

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
  editing,
  onMove,
  onMoveEnd,
  onHide,
  onStartEdit,
  onCommitText,
  onTransform,
  onTransformEnd,
}: {
  overlay: BubbleOverlay;
  sfxItem?: SfxItem;
  previewScale: number;
  /** Whether this SFX overlay is in inline text-edit mode. */
  editing: boolean;
  /** Report a new top-left in PREVIEW pixels during drag. */
  onMove: (bubbleId: string, previewLeft: number, previewTop: number) => void;
  onMoveEnd: () => void;
  /** Drop this bubble from the composed/exported strip. */
  onHide: (bubbleId: string) => void;
  /** Enter inline text-edit mode for an SFX overlay (double-click). */
  onStartEdit: (sfxId: string) => void;
  /** Commit the edited SFX text and leave edit mode (blur / Enter / Escape). */
  onCommitText: (sfxId: string, text: string) => void;
  /** Live-update an SFX transform field (rotation / fontSize) during a handle drag. */
  onTransform: (sfxId: string, patch: Partial<Pick<SfxItem, 'rotation' | 'fontSize' | 'width' | 'height'>>) => void;
  /** Persist after a rotate / resize handle drag ends. */
  onTransformEnd: () => void;
}) {
  // Offset between pointer and bubble top-left, captured on drag start.
  const grabRef = useRef<{ dx: number; dy: number } | null>(null);
  const [active, setActive] = useState(false);
  // Reveal rotate/resize handles on hover (SFX only).
  const [hovered, setHovered] = useState(false);
  // The contentEditable span used for inline SFX text editing.
  const editRef = useRef<HTMLSpanElement>(null);
  // The overlay box, used to read its center for rotate/resize math.
  const boxRef = useRef<HTMLDivElement>(null);
  // Resize drag state: pointer distance from center + font size at drag start.
  const resizeRef = useRef<{ startDist: number; startFont: number; startW: number; startH: number } | null>(null);

  // Focus the editable span and select all its text when entering edit mode.
  useEffect(() => {
    if (!editing || !editRef.current) return;
    const el = editRef.current;
    el.focus();
    const range = document.createRange();
    range.selectNodeContents(el);
    const sel = window.getSelection();
    sel?.removeAllRanges();
    sel?.addRange(range);
  }, [editing]);

  // Read the current DOM text and commit it (no-op if sfxItem is missing).
  const commitEdit = useCallback(() => {
    if (!sfxItem) return;
    onCommitText(sfxItem.id, editRef.current?.textContent ?? '');
  }, [onCommitText, sfxItem]);

  const startDrag = useCallback(
    (e: React.PointerEvent<Element>) => {
      if (editing) return; // editing takes over pointer events for text selection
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

  // ── Resize handle: font size scales with pointer distance from center ────
  const startResize = useCallback(
    (e: React.PointerEvent<Element>) => {
      if (!sfxItem) return;
      e.preventDefault();
      e.stopPropagation();
      (e.target as Element).setPointerCapture(e.pointerId);
      const { cx, cy } = boxCenter();
      const startDist = Math.hypot(e.clientX - cx, e.clientY - cy) || 1;
      resizeRef.current = {
        startDist,
        startFont: sfxItem.fontSize,
        startW: sfxItem.width ?? (sfxItem.height ?? sfxItem.fontSize * 1.5) * 2,
        startH: sfxItem.height ?? sfxItem.fontSize * 1.5,
      };
    },
    [sfxItem, boxCenter]
  );

  const resizeMove = useCallback(
    (e: React.PointerEvent<Element>) => {
      if (!sfxItem || !resizeRef.current) return;
      const { cx, cy } = boxCenter();
      const dist = Math.hypot(e.clientX - cx, e.clientY - cy);
      const { startDist, startFont, startW, startH } = resizeRef.current;
      const factor = dist / startDist;
      if (sfxItem.renderMode === 'warped') {
        const clamp = (n: number) => Math.min(2000, Math.max(24, Math.round(n)));
        onTransform(sfxItem.id, { width: clamp(startW * factor), height: clamp(startH * factor) });
      } else {
        const next = Math.round(startFont * factor);
        onTransform(sfxItem.id, { fontSize: Math.min(400, Math.max(16, next)) });
      }
    },
    [sfxItem, boxCenter, onTransform]
  );

  const endTransform = useCallback(
    (e: React.PointerEvent<Element>) => {
      resizeRef.current = null;
      try {
        (e.target as Element).releasePointerCapture(e.pointerId);
      } catch {
        /* ignore */
      }
      onTransformEnd();
    },
    [onTransformEnd]
  );

  const outlineColor = KIND_OUTLINE[overlay.kind];
  // Show transform handles for SFX overlays when hovered and not text-editing.
  const showHandles = overlay.kind === 'sfx' && hovered && !editing;

  const isWarped = sfxItem?.renderMode === 'warped';
  // Rasterize a warped SFX so the overlay PREVIEWS the same pixels the export
  // composites (preview = panel-art-only background, so SFX render only here).
  // Keyed on the pixel-hash (not object identity) so dragging/rotating/resizing
  // — which don't change pixels — never re-encode the PNG via toDataURL.
  const rasterHash = sfxItem && isWarped ? sfxRasterHash(sfxItem) : null;
  const warpedRasterUrl = useMemo<string | null>(() => {
    if (!sfxItem || !isWarped) return null;
    try {
      return getSfxRaster(sfxItem).toDataURL('image/png');
    } catch {
      return null;
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rasterHash, isWarped]);

  return (
    <div
      ref={boxRef}
      onPointerEnter={overlay.kind === 'sfx' ? () => setHovered(true) : undefined}
      onPointerLeave={overlay.kind === 'sfx' ? () => setHovered(false) : undefined}
      style={{
        position: 'absolute',
        left: overlay.left,
        top: overlay.top,
        width: overlay.width,
        height: overlay.height,
        touchAction: 'none',
        outline: `${overlay.hasOverride ? '1px solid' : '1px dashed'} ${outlineColor}`,
      }}
    >
      {overlay.kind === 'sfx' && sfxItem && isWarped ? (
        /* Warped SFX: render the same raster the export composites (no inline
           text caret — text is edited via the SFX card text field, per spec). */
        warpedRasterUrl ? (
          /* eslint-disable-next-line @next/next/no-img-element */
          <img
            src={warpedRasterUrl}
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
      ) : overlay.kind === 'sfx' && sfxItem ? (
        <span
          ref={editRef}
          contentEditable={editing}
          suppressContentEditableWarning
          title={editing ? undefined : 'Double-click to edit text'}
          style={{
            ...(buildSfxPreviewStyle(sfxItem, previewScale) as CSSProperties),
            display: 'flex',
            width: '100%',
            height: '100%',
            cursor: editing ? 'text' : active ? 'grabbing' : 'grab',
            touchAction: 'none',
            userSelect: editing ? 'text' : 'none',
            outline: 'none',
            textAlign: 'center',
            alignItems: 'center',
            justifyContent: 'center',
          }}
          onPointerDown={editing ? undefined : startDrag}
          onPointerMove={editing ? undefined : moveDrag}
          onPointerUp={editing ? undefined : endDrag}
          onDoubleClick={
            editing
              ? undefined
              : (e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  onStartEdit(sfxItem.id);
                }
          }
          onKeyDown={
            editing
              ? (e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    editRef.current?.blur();
                  } else if (e.key === 'Escape') {
                    e.preventDefault();
                    // Restore original text, then blur → commit is a no-op (cancel).
                    if (editRef.current) editRef.current.textContent = sfxItem.text;
                    editRef.current?.blur();
                  }
                }
              : undefined
          }
          onBlur={editing ? commitEdit : undefined}
        >
          {sfxItem.text}
        </span>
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

      {showHandles && (
        <>
          {/* Rotation handle — a tall invisible hit-area bridges the gap down to
              the box top edge, so moving onto it never fires the box's
              pointerleave (which would hide the handle before it can be grabbed). */}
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
          {/* Resize handle — drag away from center to grow the font. */}
          <div
            title="Drag to resize"
            onPointerDown={startResize}
            onPointerMove={resizeMove}
            onPointerUp={endTransform}
            className="absolute -bottom-1.5 -right-1.5 w-3 h-3 rounded-sm bg-pink-500 border border-white shadow cursor-nwse-resize"
            style={{ touchAction: 'none' }}
          />
        </>
      )}
    </div>
  );
}

function PanelRow({
  panel,
  position,
  isDragging,
  onDragStart,
  onDragOver,
  onDrop,
  onDragEnd,
}: {
  panel: ComposerPanel;
  position: number;
  isDragging: boolean;
  onDragStart: () => void;
  onDragOver: (e: React.DragEvent) => void;
  onDrop: () => void;
  onDragEnd: () => void;
}) {
  const narrationCount = panel.bubbles.filter((b) => b.kind === 'narration').length;
  const bubbleCount = panel.bubbles.length - narrationCount;
  return (
    <div
      draggable
      onDragStart={onDragStart}
      onDragOver={onDragOver}
      onDrop={onDrop}
      onDragEnd={onDragEnd}
      className={`flex items-center gap-3 px-3 py-2 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg cursor-move select-none ${
        isDragging ? 'opacity-40 ring-2 ring-blue-500' : ''
      }`}
    >
      <span className="text-gray-400 text-sm" aria-hidden>
        ⠿
      </span>
      <span className="text-xs font-mono text-gray-500 dark:text-gray-400 w-8">
        {position + 1}
      </span>
      <div className="w-16 h-12 bg-gray-100 dark:bg-gray-900 rounded overflow-hidden flex items-center justify-center shrink-0">
        <img
          src={panelThumbSrc(panel.imageRef)}
          alt={`Panel ${panel.panelIndex + 1}`}
          className="max-w-full max-h-full object-contain"
        />
      </div>
      <div className="flex-1 min-w-0">
        <p className="text-sm font-medium text-gray-700 dark:text-gray-300">
          Panel {panel.panelIndex + 1}
        </p>
        <p className="text-[11px] text-gray-400">
          page {panel.pageIndex + 1}
          {bubbleCount > 0 && ` · ${bubbleCount} bubble(s)`}
          {narrationCount > 0 && ` · ${narrationCount} narration`}
        </p>
      </div>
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

  // CSS only approximates the canvas effects (and motion-blur has no CSS
  // equivalent at all). When any such effect is on, hint that the exported PNG
  // — not the live text preview — is the source of truth.
  const previewApproximate =
    sfx.renderMode === 'text' &&
    (sfx.gradient.enabled ||
      sfx.outerGlow.enabled ||
      sfx.motionBlur.enabled ||
      !!sfx.extrude?.enabled);

  const warp = sfx.warp;
  const showFrequency = warp.type === 'wave' || warp.type === 'ripple';

  return (
    <div className="mt-2 p-3 bg-gray-50 dark:bg-gray-800/60 border border-gray-200 dark:border-gray-600 rounded-lg space-y-2 text-xs">
      {previewApproximate && (
        <div
          title="The live preview uses CSS approximations; the exported PNG is the source of truth."
          className="flex items-center gap-1 text-[10px] text-amber-600 dark:text-amber-400"
        >
          <span className="inline-block w-1.5 h-1.5 rounded-full bg-amber-500" />
          Preview approximate
        </div>
      )}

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
              // renderMode is COUPLED to warp.type: any warp flips to raster
              // ('warped'); 'none' returns to live editable text. Set both in
              // the SAME patch so the renderer never sees a stale renderMode.
              update({
                warp: { ...warp, type },
                renderMode: type === 'none' ? 'text' : 'warped',
              });
            }}
            className="w-full px-2 py-1 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded text-sm text-gray-800 dark:text-gray-200 focus:outline-none focus:ring-1 focus:ring-pink-400"
          >
            <option value="none">None (live text)</option>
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

export default function WebtoonComposer() {
  const { currentProjectId } = useMithril();
  const projectId = currentProjectId || '';

  const {
    state,
    dispatch,
    orderedPanels,
    previewDataUrl,
    previewScale,
    sliceBoundaries,
    previewFresh,
    bubbleOverlays,
    stitchPreview,
    sliceAndExport,
    downloadZip,
    reorderPanels,
    moveBubbleFromPreview,
    scheduleOverrideSave,
    resetBubbleOverrides,
    toggleBubbleHidden,
    hasOverrides,
    hasResults,
    sfxItems,
    addSfx,
    updateSfx,
    deleteSfx,
    scheduleSfxSave,
  } = useWebtoonComposer({ projectId });

  const {
    gutterPx,
    backgroundColor,
    perPanelPadding,
    webtoonWidth,
    maxSliceHeight,
    isLoading,
    isStitching,
    isExporting,
    statusMessage,
    slices,
    hiddenBubbleIds,
  } = state;

  const [dragIndex, setDragIndex] = useState<number | null>(null);
  // Track which SFX id is currently selected for editing.
  const [selectedSfxId, setSelectedSfxId] = useState<string | null>(null);
  // Track which SFX overlay is in inline (on-canvas) text-edit mode.
  const [editingSfxId, setEditingSfxId] = useState<string | null>(null);
  // Collapsible SFX section.
  const [sfxOpen, setSfxOpen] = useState(false);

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
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-4">
          <div>
            <label className="block text-xs font-medium text-gray-600 dark:text-gray-400 mb-1.5">
              Webtoon Width (px)
            </label>
            <input
              type="number"
              min={200}
              max={2000}
              step={20}
              value={webtoonWidth}
              onChange={(e) =>
                dispatch({
                  type: 'SET_CONFIG',
                  webtoonWidth: Math.max(200, Number(e.target.value)),
                })
              }
              className="w-full px-3 py-1.5 text-sm bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md text-gray-800 dark:text-gray-200 focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-600 dark:text-gray-400 mb-1.5">
              Max Slice Height (px)
            </label>
            <input
              type="number"
              min={400}
              max={16000}
              step={20}
              value={maxSliceHeight}
              onChange={(e) =>
                dispatch({
                  type: 'SET_CONFIG',
                  maxSliceHeight: Math.max(400, Number(e.target.value)),
                })
              }
              className="w-full px-3 py-1.5 text-sm bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md text-gray-800 dark:text-gray-200 focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-600 dark:text-gray-400 mb-1.5">
              Gutter (px)
            </label>
            <input
              type="number"
              min={0}
              max={500}
              step={1}
              value={gutterPx}
              onChange={(e) =>
                dispatch({
                  type: 'SET_CONFIG',
                  gutterPx: Math.max(0, Number(e.target.value)),
                })
              }
              className="w-full px-3 py-1.5 text-sm bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md text-gray-800 dark:text-gray-200 focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-600 dark:text-gray-400 mb-1.5">
              Panel Padding (px)
            </label>
            <input
              type="number"
              min={0}
              max={500}
              step={1}
              value={perPanelPadding}
              onChange={(e) =>
                dispatch({
                  type: 'SET_CONFIG',
                  perPanelPadding: Math.max(0, Number(e.target.value)),
                })
              }
              className="w-full px-3 py-1.5 text-sm bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md text-gray-800 dark:text-gray-200 focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-600 dark:text-gray-400 mb-1.5">
              Background
            </label>
            <input
              type="color"
              value={backgroundColor}
              onChange={(e) =>
                dispatch({ type: 'SET_CONFIG', backgroundColor: e.target.value })
              }
              className="w-full h-[34px] px-1 py-0.5 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md cursor-pointer"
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
        </div>

        <div className="flex items-center gap-2">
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
            onClick={stitchPreview}
            disabled={busy || orderedPanels.length === 0}
            className="px-3 py-1.5 text-xs font-medium text-purple-700 dark:text-purple-300 bg-purple-50 dark:bg-purple-900/20 border border-purple-200 dark:border-purple-700 rounded-md hover:bg-purple-100 dark:hover:bg-purple-900/40 disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-1.5"
          >
            {isStitching && (
              <span className="w-3 h-3 border border-purple-500 border-t-transparent rounded-full animate-spin inline-block" />
            )}
            Stitch / Preview
          </button>
          <button
            onClick={sliceAndExport}
            disabled={busy || orderedPanels.length === 0 || !previewFresh}
            title={!previewFresh ? 'Stitch / Preview first to refresh the slice plan' : undefined}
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
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {/* Panel list (drag to reorder) */}
          <div>
            <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-300 mb-2">
              Reading Order
              <span className="ml-2 text-[11px] font-normal text-gray-400">
                drag to reorder
              </span>
            </h3>
            <div className="space-y-2">
              {orderedPanels.map((panel, position) => (
                <PanelRow
                  key={panel.panelIndex}
                  panel={panel}
                  position={position}
                  isDragging={dragIndex === position}
                  onDragStart={() => setDragIndex(position)}
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={() => handleDrop(position)}
                  onDragEnd={() => setDragIndex(null)}
                />
              ))}
            </div>

            {/* SFX authoring section */}
            <div className="mt-4 border border-pink-200 dark:border-pink-800/50 rounded-lg overflow-hidden">
              <button
                type="button"
                onClick={() => setSfxOpen((v) => !v)}
                className="w-full flex items-center justify-between px-3 py-2 bg-pink-50 dark:bg-pink-900/20 text-pink-700 dark:text-pink-300 text-xs font-semibold hover:bg-pink-100 dark:hover:bg-pink-900/30"
              >
                <span>SFX / Onomatopoeia ({sfxItems.length})</span>
                <span>{sfxOpen ? '▲' : '▼'}</span>
              </button>

              {sfxOpen && (
                <div className="p-3 space-y-2">
                  <button
                    type="button"
                    onClick={handleAddSfx}
                    className="w-full px-3 py-1.5 text-xs font-medium text-pink-700 dark:text-pink-300 bg-pink-50 dark:bg-pink-900/20 border border-pink-200 dark:border-pink-700 rounded-md hover:bg-pink-100 dark:hover:bg-pink-900/40"
                  >
                    + Add SFX
                  </button>

                  {sfxItems.length === 0 && (
                    <p className="text-[11px] text-gray-400 text-center py-2">
                      No SFX yet. Click &quot;+ Add SFX&quot; to add onomatopoeia text.
                    </p>
                  )}

                  {sfxItems.map((sfx) => {
                    const isHidden = hiddenBubbleIds.includes(sfx.id);
                    const isSelected = selectedSfxId === sfx.id;
                    return (
                      <div key={sfx.id} className="border border-gray-200 dark:border-gray-700 rounded-lg overflow-hidden">
                        <div className="flex items-center gap-2 px-2 py-1.5 bg-white dark:bg-gray-800">
                          <span
                            className="flex-1 truncate text-xs font-medium text-gray-700 dark:text-gray-300 cursor-pointer"
                            onClick={() => setSelectedSfxId(isSelected ? null : sfx.id)}
                          >
                            {sfx.text}
                          </span>
                          <button
                            type="button"
                            title={isHidden ? 'Show' : 'Hide'}
                            onClick={() => toggleBubbleHidden(sfx.id)}
                            className={`text-[10px] px-1.5 py-0.5 rounded border ${
                              isHidden
                                ? 'border-gray-300 dark:border-gray-600 text-gray-400 dark:text-gray-500'
                                : 'border-pink-300 dark:border-pink-700 text-pink-600 dark:text-pink-400'
                            } hover:opacity-80`}
                          >
                            {isHidden ? 'show' : 'hide'}
                          </button>
                          <button
                            type="button"
                            title="Edit"
                            onClick={() => setSelectedSfxId(isSelected ? null : sfx.id)}
                            className="text-[10px] px-1.5 py-0.5 rounded border border-gray-300 dark:border-gray-600 text-gray-500 dark:text-gray-400 hover:opacity-80"
                          >
                            {isSelected ? 'close' : 'edit'}
                          </button>
                          <button
                            type="button"
                            title="Delete SFX"
                            onClick={() => {
                              deleteSfx(sfx.id);
                              scheduleSfxSave();
                              if (selectedSfxId === sfx.id) setSelectedSfxId(null);
                            }}
                            className="text-[10px] px-1.5 py-0.5 rounded border border-red-300 dark:border-red-700 text-red-500 dark:text-red-400 hover:opacity-80"
                          >
                            ×
                          </button>
                        </div>
                        {isSelected && (
                          <SfxEditor
                            sfx={sfx}
                            panels={orderedPanels}
                            onUpdate={(patch) => updateSfx(sfx.id, patch)}
                            onScheduleSave={scheduleSfxSave}
                          />
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>

          {/* Live preview + draggable bubble overlay + slice boundaries */}
          <div>
            <div className="flex items-center justify-between mb-2">
              <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-300">
                Preview
                {sliceBoundaries.length > 0 && (
                  <span className="ml-2 text-[11px] font-normal text-gray-400">
                    {sliceBoundaries.length} slice boundaries shown
                  </span>
                )}
              </h3>
              {hasOverrides && (
                <button
                  onClick={resetBubbleOverrides}
                  className="text-[11px] px-2 py-0.5 text-gray-600 dark:text-gray-300 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded hover:bg-gray-50 dark:hover:bg-gray-600"
                >
                  Reset bubble positions
                </button>
              )}
            </div>
            {bubbleOverlays.length > 0 && (
              <>
                <p className="text-[11px] text-gray-400 mb-2">
                  Drag a bubble or SFX to reposition it, or click × to hide it.
                  Double-click an SFX to edit its text inline (Enter to save, Esc to
                  cancel); hover an SFX to reveal handles for rotating (top) and
                  resizing (corner). Positions are saved and used on export.
                </p>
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
                </div>
              </>
            )}
            <div className="border border-gray-200 dark:border-gray-700 rounded-lg bg-gray-100 dark:bg-gray-900 p-3 max-h-[70vh] overflow-auto flex justify-center">
              {previewDataUrl ? (
                <div
                  className="relative"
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
                  {bubbleOverlays.map((overlay) => (
                    <DraggableBubble
                      key={overlay.bubbleId}
                      overlay={overlay}
                      sfxItem={sfxById.get(overlay.bubbleId)}
                      previewScale={previewScale}
                      editing={editingSfxId === overlay.bubbleId}
                      onMove={moveBubbleFromPreview}
                      onMoveEnd={
                        overlay.kind === 'sfx'
                          ? () => { scheduleOverrideSave(); scheduleSfxSave(); }
                          : scheduleOverrideSave
                      }
                      onHide={toggleBubbleHidden}
                      onStartEdit={setEditingSfxId}
                      onCommitText={(id, text) => {
                        updateSfx(id, { text });
                        scheduleSfxSave();
                        setEditingSfxId(null);
                      }}
                      onTransform={updateSfx}
                      onTransformEnd={scheduleSfxSave}
                    />
                  ))}
                </div>
              ) : (
                <div className="py-16 text-center text-sm text-gray-400">
                  Click &quot;Stitch / Preview&quot; to compose the strip.
                </div>
              )}
            </div>

            {/* Slice manifest list */}
            {sliceBoundaries.length > 0 && (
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
            )}
          </div>
        </div>
      )}
    </div>
  );
}
