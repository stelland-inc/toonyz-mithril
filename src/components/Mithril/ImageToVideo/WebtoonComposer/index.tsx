"use client";

import { useState, useCallback, useRef, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { createDefaultSfxItem } from './types';
import type { OriginalPageBubble, SfxItem } from './types';
import { useWebtoonComposer } from './useWebtoonComposer';
import { useMithril } from '../../MithrilContext';
import BubbleMaskEditor from './BubbleMaskEditor';
import { DraggableBubble } from './DraggableBubble';
import { DraggablePanel } from './DraggablePanel';
import { PanelRow } from './PanelRow';
import { OriginalPageColumn } from './OriginalPageColumn';
import { SfxSection } from './SfxSection';
import { NumberInput } from './NumberInput';

// Manual per-seam page-break controls (#466). Hidden for now — users found the
// mix of manual breaks + Auto-split confusing, so pagination is driven solely by
// the "Panels/Page" Auto-split action. Flip to `true` to restore manual editing.
const SHOW_MANUAL_PAGE_BREAKS = false;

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
    exportLayers,
    downloadZip,
    reorderPanels,
    moveBubbleFromPreview,
    resizeBubble,
    commitPanelTransform,
    beginGesture,
    commitGesture,
    undo,
    redo,
    canUndo,
    canRedo,
    renderPanelDragPreview,
    setPanelBorder,
    resetPanelOverrides,
    hasPanelOverrides,
    canvasSectionColors,
    setCanvasSectionColor,
    resetCanvasSectionColors,
    applyAutoSplit,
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
    pageBreaks,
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

  // Page-break UI derived values
  const pageBreakSet = new Set(pageBreaks);
  const pageStartPos = currentPage === 0 ? 0 : (pageBreaks[currentPage - 1] ?? 0);
  const pageEndPos = currentPage < pageBreaks.length ? pageBreaks[currentPage] : state.panelOrder.length;
  const addableBreakPositions: number[] = [];
  for (let pos = pageStartPos + 1; pos < pageEndPos; pos++) {
    if (!pageBreakSet.has(pos)) addableBreakPositions.push(pos);
  }
  const currentPageBreakPos: number | null = currentPage > 0 ? (pageBreaks[currentPage - 1] ?? null) : null;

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
      beginGesture();
      for (const panelIndex of indices) {
        const existing = state.panelOverrides[panelIndex];
        const offsetX = (existing?.offsetX ?? 0) + dxStrip;
        const offsetY = (existing?.offsetY ?? 0) + dyStrip;
        commitPanelTransform(panelIndex, { offsetX, offsetY });
      }
      commitGesture();
      setGroupMove(null);
    },
    [previewScale, state.panelOverrides, commitPanelTransform, beginGesture, commitGesture]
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
  // Layer-export page picker: which pages (0-based) go into the ZIP. The menu is
  // portalled to <body> and positioned under the button (so no ancestor overflow
  // or stacking context can clip it).
  const [showPagePicker, setShowPagePicker] = useState(false);
  const [selectedExportPages, setSelectedExportPages] = useState<Set<number>>(new Set());
  const exportBtnRef = useRef<HTMLButtonElement>(null);
  const [pickerPos, setPickerPos] = useState<{ top: number; right: number }>({ top: 0, right: 0 });

  const openPagePicker = useCallback(() => {
    const rect = exportBtnRef.current?.getBoundingClientRect();
    if (rect) {
      setPickerPos({ top: rect.bottom + 4, right: window.innerWidth - rect.right });
    }
    setShowPagePicker((v) => !v);
  }, []);

  // Default the selection to "all pages" whenever the page count changes, and
  // drop any indices that no longer exist.
  useEffect(() => {
    setSelectedExportPages(new Set(Array.from({ length: pageCount }, (_, i) => i)));
  }, [pageCount]);

  // Close the page picker on Escape.
  useEffect(() => {
    if (!showPagePicker) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setShowPagePicker(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [showPagePicker]);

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
  // Undo/redo keyboard shortcuts: Ctrl/Cmd+Z to undo, Ctrl/Cmd+Shift+Z or
  // Ctrl+Y (Windows convention) to redo. Ignored while typing in an
  // input/textarea/contentEditable so it doesn't clobber native text undo.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const isTypingTarget =
        target instanceof HTMLInputElement ||
        target instanceof HTMLTextAreaElement ||
        target?.isContentEditable;
      if (isTypingTarget) return;

      const key = e.key.toLowerCase();
      const isUndo = (e.ctrlKey || e.metaKey) && !e.shiftKey && key === 'z';
      const isRedo =
        ((e.ctrlKey || e.metaKey) && e.shiftKey && key === 'z') ||
        (e.ctrlKey && !e.shiftKey && key === 'y');

      if (isUndo) {
        if (canUndo) {
          e.preventDefault();
          undo();
        }
        return;
      }
      if (isRedo) {
        if (canRedo) {
          e.preventDefault();
          redo();
        }
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [undo, redo, canUndo, canRedo]);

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
            {/* One-shot auto-split: the number is just the target N; nothing
                happens until "Auto-split" seeds the durable page breaks. Manual
                per-seam break editing exists (#466) but is hidden for now — see
                SHOW_MANUAL_PAGE_BREAKS. */}
            <div className="flex gap-1">
              <NumberInput
                min={1}
                max={50}
                step={1}
                value={panelsPerPage}
                onCommit={(panelsPerPage) =>
                  dispatch({ type: 'SET_CONFIG', panelsPerPage })
                }
                className="min-w-0 flex-1 px-2 py-1 text-xs bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md text-gray-800 dark:text-gray-200 focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
              <button
                type="button"
                onClick={() => {
                  if (
                    pageBreaks.length === 0 ||
                    window.confirm(
                      'This will replace your current page numbers. You can undo this. Continue?'
                    )
                  ) {
                    applyAutoSplit();
                  }
                }}
                title="Split the strip into pages of ~N panels (replaces current page breaks; undoable)"
                className="flex-none px-2 py-1 text-xs rounded-md bg-blue-600 hover:bg-blue-700 text-white transition-colors"
              >
                Apply
              </button>
            </div>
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
          <button
            ref={exportBtnRef}
            onClick={openPagePicker}
            disabled={busy || orderedPanels.length === 0}
            title="Export separated PNG layers (clean panels + each speech bubble) + manifest.json per page, bundled in a ZIP, for an external editor"
            className="px-3 py-1.5 text-xs font-medium text-indigo-700 dark:text-indigo-300 bg-indigo-50 dark:bg-indigo-900/20 border border-indigo-200 dark:border-indigo-700 rounded-md hover:bg-indigo-100 dark:hover:bg-indigo-900/40 disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-1.5"
          >
            {isExporting && (
              <span className="w-3 h-3 border border-indigo-500 border-t-transparent rounded-full animate-spin inline-block" />
            )}
            Export Layers
            <span className="text-[9px]">{showPagePicker ? '▲' : '▼'}</span>
          </button>

          {showPagePicker &&
            createPortal(
              <>
                {/* Click-away backdrop */}
                <div
                  className="fixed inset-0 z-[999]"
                  onClick={() => setShowPagePicker(false)}
                />
                <div
                  className="fixed z-[1000] w-56 rounded-md border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 shadow-xl p-2"
                  style={{ top: pickerPos.top, right: pickerPos.right }}
                >
                  <div className="flex items-center justify-between px-1 pb-1.5 mb-1 border-b border-gray-100 dark:border-gray-700">
                    <span className="text-[11px] font-semibold text-gray-600 dark:text-gray-300">
                      Pages to export
                    </span>
                    <div className="flex items-center gap-1.5">
                      <button
                        onClick={() =>
                          setSelectedExportPages(
                            new Set(Array.from({ length: pageCount }, (_, i) => i))
                          )
                        }
                        className="text-[10px] text-indigo-600 dark:text-indigo-400 hover:underline"
                      >
                        All
                      </button>
                      <button
                        onClick={() => setSelectedExportPages(new Set())}
                        className="text-[10px] text-gray-500 dark:text-gray-400 hover:underline"
                      >
                        None
                      </button>
                      <button
                        onClick={() => setSelectedExportPages(new Set([currentPage]))}
                        className="text-[10px] text-gray-500 dark:text-gray-400 hover:underline"
                      >
                        Current
                      </button>
                    </div>
                  </div>
                  <div className="max-h-52 overflow-y-auto pr-0.5">
                    {pageCount === 0 ? (
                      <p className="text-[11px] text-gray-400 px-1 py-2">
                        Stitch first to list pages.
                      </p>
                    ) : (
                      Array.from({ length: pageCount }, (_, i) => (
                        <label
                          key={i}
                          className="flex items-center gap-2 px-1 py-1 rounded hover:bg-gray-50 dark:hover:bg-gray-700/50 cursor-pointer"
                        >
                          <input
                            type="checkbox"
                            checked={selectedExportPages.has(i)}
                            onChange={(e) =>
                              setSelectedExportPages((prev) => {
                                const next = new Set(prev);
                                if (e.target.checked) next.add(i);
                                else next.delete(i);
                                return next;
                              })
                            }
                            className="accent-indigo-500"
                          />
                          <span className="text-[11px] text-gray-700 dark:text-gray-300">
                            Page {i + 1}
                            {i === currentPage && (
                              <span className="ml-1 text-[9px] text-indigo-500">(current)</span>
                            )}
                          </span>
                        </label>
                      ))
                    )}
                  </div>
                  <button
                    onClick={() => {
                      setShowPagePicker(false);
                      const sel = Array.from(selectedExportPages).sort((a, b) => a - b);
                      // All selected → pass undefined so the hook exports everything.
                      exportLayers(sel.length === pageCount ? undefined : sel);
                    }}
                    disabled={busy || selectedExportPages.size === 0}
                    className="w-full mt-1.5 px-2 py-1.5 text-[11px] font-medium text-white bg-indigo-500 hover:bg-indigo-600 rounded disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    Export {selectedExportPages.size} page
                    {selectedExportPages.size === 1 ? '' : 's'}
                  </button>
                </div>
              </>,
              document.body
            )}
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
                  {SHOW_MANUAL_PAGE_BREAKS && currentPageBreakPos !== null && (
                    <div
                      className="absolute top-0 left-0 right-0 z-20 flex justify-center pointer-events-none"
                      style={{ height: 0 }}
                    >
                      <button
                        type="button"
                        onClick={() => dispatch({ type: 'REMOVE_PAGE_BREAK', position: currentPageBreakPos })}
                        title={`Merge page ${currentPage + 1} with page ${currentPage}`}
                        aria-label="Remove page break"
                        className="pointer-events-auto -translate-y-1/2 inline-flex items-center gap-1 rounded-full bg-white/90 dark:bg-gray-800/90 backdrop-blur border border-red-300 dark:border-red-700 shadow px-2 py-0.5 text-xs font-medium text-red-700 dark:text-red-300 hover:bg-red-50 dark:hover:bg-red-900/40 transition-colors"
                      >
                        ✕ merge pages
                      </button>
                    </div>
                  )}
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
                  {SHOW_MANUAL_PAGE_BREAKS && addableBreakPositions.map((breakPos) => {
                    const upperPanelId = state.panelOrder[breakPos - 1];
                    const overlay = panelOverlays.find((o) => o.panelIndex === upperPanelId);
                    if (!overlay) return null;
                    const gapY = overlay.top + overlay.height;
                    return (
                      <div
                        key={breakPos}
                        className="absolute left-0 right-0 z-20 flex justify-center pointer-events-none"
                        style={{ top: gapY, height: 0 }}
                      >
                        <button
                          type="button"
                          onClick={() => dispatch({ type: 'ADD_PAGE_BREAK', position: breakPos })}
                          title="Split page here"
                          aria-label={`Add page break before panel ${breakPos + 1}`}
                          className="pointer-events-auto -translate-y-1/2 inline-flex items-center gap-1 rounded-full bg-white/90 dark:bg-gray-800/90 backdrop-blur border border-blue-300 dark:border-blue-700 shadow px-2 py-0.5 text-xs font-medium text-blue-700 dark:text-blue-300 hover:bg-blue-50 dark:hover:bg-blue-900/40 transition-colors"
                        >
                          + page break
                        </button>
                      </div>
                    );
                  })}
                  {bubbleOverlays.map((overlay) => (
                    <DraggableBubble
                      key={overlay.bubbleId}
                      overlay={overlay}
                      sfxItem={sfxById.get(overlay.bubbleId)}
                      previewScale={previewScale}
                      onMove={moveBubbleFromPreview}
                      onMoveEnd={
                        overlay.kind === 'sfx' ? scheduleSfxSave : scheduleOverrideSave
                      }
                      onHide={toggleBubbleHidden}
                      onTransform={updateSfx}
                      onTransformEnd={scheduleSfxSave}
                      onBubbleResize={resizeBubble}
                      onGestureStart={beginGesture}
                      onGestureEnd={commitGesture}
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

            {/* Floating undo/redo group — same sticky pattern as the page pager,
                placed opposite the Save button so they don't collide. */}
            {previewDataUrl && (
              <div className="sticky bottom-3 z-30 flex justify-start pl-3 pointer-events-none">
                <div className="pointer-events-auto inline-flex items-center gap-1 rounded-full bg-white/90 dark:bg-gray-800/90 backdrop-blur border border-gray-300 dark:border-gray-600 shadow-lg px-1.5 py-1">
                  <button
                    type="button"
                    onClick={undo}
                    disabled={!canUndo}
                    title="Undo (Ctrl+Z / Cmd+Z)"
                    aria-label="Undo"
                    className="px-2 py-0.5 text-sm font-medium text-gray-700 dark:text-gray-200 rounded-full hover:bg-gray-100 dark:hover:bg-gray-700 disabled:opacity-30 disabled:cursor-not-allowed"
                  >
                    ↶
                  </button>
                  <button
                    type="button"
                    onClick={redo}
                    disabled={!canRedo}
                    title="Redo (Ctrl+Shift+Z / Cmd+Shift+Z / Ctrl+Y)"
                    aria-label="Redo"
                    className="px-2 py-0.5 text-sm font-medium text-gray-700 dark:text-gray-200 rounded-full hover:bg-gray-100 dark:hover:bg-gray-700 disabled:opacity-30 disabled:cursor-not-allowed"
                  >
                    ↷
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
