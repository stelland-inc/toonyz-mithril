"use client";

import React, { useState, useCallback, useRef } from 'react';
import { useWebtoonComposer } from './useWebtoonComposer';
import { useMithril } from '../../MithrilContext';
import { resolveS3Url } from '../../services/s3/images';
import type { BubbleOverlay, ComposerPanel } from './types';

function panelThumbSrc(ref: string): string {
  const absolute = resolveS3Url(ref);
  return absolute.startsWith('http')
    ? `/api/mithril/s3/proxy?url=${encodeURIComponent(absolute)}`
    : absolute;
}

/** A single draggable bubble rendered over the preview background. */
function DraggableBubble({
  overlay,
  onMove,
  onMoveEnd,
}: {
  overlay: BubbleOverlay;
  /** Report a new top-left in PREVIEW pixels during drag. */
  onMove: (bubbleId: string, previewLeft: number, previewTop: number) => void;
  onMoveEnd: () => void;
}) {
  // Offset between pointer and bubble top-left, captured on drag start.
  const grabRef = useRef<{ dx: number; dy: number } | null>(null);
  const [active, setActive] = useState(false);

  const handlePointerDown = useCallback(
    (e: React.PointerEvent<HTMLImageElement>) => {
      e.preventDefault();
      e.stopPropagation();
      (e.target as HTMLImageElement).setPointerCapture(e.pointerId);
      const parent = (e.currentTarget.parentElement as HTMLElement).getBoundingClientRect();
      grabRef.current = {
        dx: e.clientX - parent.left - overlay.left,
        dy: e.clientY - parent.top - overlay.top,
      };
      setActive(true);
    },
    [overlay.left, overlay.top]
  );

  const handlePointerMove = useCallback(
    (e: React.PointerEvent<HTMLImageElement>) => {
      if (!grabRef.current) return;
      const parent = (e.currentTarget.parentElement as HTMLElement).getBoundingClientRect();
      const left = e.clientX - parent.left - grabRef.current.dx;
      const top = e.clientY - parent.top - grabRef.current.dy;
      onMove(overlay.bubbleId, left, top);
    },
    [onMove, overlay.bubbleId]
  );

  const handlePointerUp = useCallback(
    (e: React.PointerEvent<HTMLImageElement>) => {
      if (!grabRef.current) return;
      grabRef.current = null;
      setActive(false);
      try {
        (e.target as HTMLImageElement).releasePointerCapture(e.pointerId);
      } catch {
        /* ignore */
      }
      onMoveEnd();
    },
    [onMoveEnd]
  );

  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={overlay.src}
      alt="bubble"
      draggable={false}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      style={{
        position: 'absolute',
        left: overlay.left,
        top: overlay.top,
        width: overlay.width,
        height: overlay.height,
        cursor: active ? 'grabbing' : 'grab',
        touchAction: 'none',
        outline: overlay.hasOverride
          ? '1px solid rgba(59,130,246,0.7)'
          : '1px dashed rgba(148,163,184,0.6)',
      }}
    />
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
          {panel.bubbles.length > 0 && ` · ${panel.bubbles.length} bubble(s)`}
        </p>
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
    hasOverrides,
    hasResults,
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
  } = state;

  const [dragIndex, setDragIndex] = useState<number | null>(null);

  const handleDrop = useCallback(
    (toIndex: number) => {
      if (dragIndex !== null && dragIndex !== toIndex) {
        reorderPanels(dragIndex, toIndex);
      }
      setDragIndex(null);
    },
    [dragIndex, reorderPanels]
  );

  const busy = isStitching || isExporting;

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
              <p className="text-[11px] text-gray-400 mb-2">
                Drag a bubble to reposition it. Positions are saved and used on
                export.
              </p>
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
                      onMove={moveBubbleFromPreview}
                      onMoveEnd={scheduleOverrideSave}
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
